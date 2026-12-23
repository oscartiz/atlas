"""Exercise supervised position limits across isolated, offline controller restarts."""
from contextlib import contextmanager
from decimal import Decimal as D
import unittest
from unittest.mock import patch

from tests import test_rehearsal
from tests.test_gateway import NOW


@contextmanager
def account(equity='500'):
    f = test_rehearsal.Rehearsal()
    try:
        f.setUp()
        f.sdk.equity = equity
        yield f
    finally:
        f.doCleanups()


def changed(f, alter):
    """Only change evidence for an open position. Keep the fill and size intact."""
    original = f.sdk.user_state

    def state(owner):
        reply = original(owner)
        if reply['assetPositions']:
            alter(reply['assetPositions'][0]['position'], reply['marginSummary'])
        return reply

    return patch.object(f.sdk, 'user_state', side_effect=state)


def marked(f, value):
    def revalue(position, summary):
        position['positionValue'] = summary['totalNtlPos'] = value
    return changed(f, revalue)


class MarginHold(unittest.TestCase):
    def assert_reduced(self, f):
        opened = D(f.sdk.position)
        self.assertNotEqual(opened, 0)
        result = f.tick()
        self.assertEqual(result['state'], 'filled')
        self.assertEqual(D(result['qty']), -opened)
        flat = f.tick()
        self.assertEqual(flat['state'], 'flat')
        self.assertTrue(flat['halt'])
        self.assertEqual(D(f.sdk.position), 0)
        self.assertEqual([o['reduceOnly'] for o in f.sdk.orders], [False, True])

    def test_leverage_drift_or_missing_evidence_forces_exit(self):
        for leverage in ({'type': 'cross', 'value': 2}, {'type': 'isolated', 'value': 1},
                         {'type': 'cross', 'value': True}, {'type': 'cross', 'value': '1'},
                         {}, None):
            with self.subTest(leverage=leverage), account() as f:
                self.assertEqual(f.tick()['state'], 'filled')

                def drift(position, summary):
                    if leverage is None:
                        position.pop('leverage')
                    else:
                        position['leverage'] = leverage

                with changed(f, drift):
                    self.assert_reduced(f)

    def test_unreliable_position_value_cannot_authorize_holding(self):
        # Even two individually affordable values must agree in a one-position account.
        for field, value in (('positionValue', '17.10'), ('totalNtlPos', '17.10'),
                             ('positionValue', 'NaN'), ('totalNtlPos', None)):
            with self.subTest(field=field, value=value), account() as f:
                self.assertEqual(f.tick()['state'], 'filled')

                def corrupt(position, summary):
                    target = position if field == 'positionValue' else summary
                    if value is None:
                        target.pop(field)
                    else:
                        target[field] = value

                with changed(f, corrupt):
                    self.assert_reduced(f)

    def test_marked_value_at_and_above_each_cap_with_book_under_cap(self):
        for equity, ask, cap, breach in (('500', '57000', '20', '20.30'),
                                         ('360', '51000', '18', '18.0001')):
            with self.subTest(equity=equity), account(equity) as f:
                qty = D(f.tick()['qty'])
                f.sdk.bid, f.sdk.ask = str(int(ask) - 1), ask
                self.assertLess(abs(qty) * D(ask), D(cap))
                self.assertEqual(min(D(20), D(equity) * D('.05')), D(cap))
                with marked(f, cap):
                    self.assertEqual(f.tick()['state'], 'holding')
                with marked(f, breach):
                    self.assert_reduced(f)

    def test_book_alone_can_force_exit_under_a_valid_mark(self):
        with account() as f:
            qty = D(f.tick()['qty'])
            f.sdk.bid, f.sdk.ask = '57499', '57500'
            self.assertGreater(abs(qty) * D(f.sdk.ask), 20)
            with marked(f, '19.95'):
                self.assert_reduced(f)

    def test_settlement_only_breach_survives_recovery_before_next_poll(self):
        for condition in ('leverage', 'notional'):
            with self.subTest(condition=condition), account() as f:
                def leverage(position, summary):
                    position['leverage']['value'] = 2

                sample = changed(f, leverage) if condition == 'leverage' else marked(f, '20.30')
                with sample:
                    self.assertEqual(f.tick()['state'], 'filled')
                # Every subsequent request uses the normal account response again.
                self.assertEqual(len(f.sdk.orders), 1)
                self.assert_reduced(f)

    def test_partial_short_exit_retries_only_residual_after_mark_recovers(self):
        with account() as f:
            f.new_signal(-.15, t=NOW+1000)
            f.new_signal(-.15, t=NOW+2000)
            f.advance(2000)
            opened = D(f.tick()['qty'])
            self.assertLess(opened, 0)
            f.sdk.size = '0.00010'
            with marked(f, '20.30'):
                self.assertEqual(f.tick()['state'], 'partial')
            remaining = opened + D(f.sdk.size)
            self.assertEqual(D(f.sdk.position), remaining)
            f.sdk.size = None
            self.assertEqual(D(f.tick()['qty']), -remaining)
            self.assertEqual(f.tick()['state'], 'flat')
            self.assertEqual([o['reduceOnly'] for o in f.sdk.orders], [False, True, True])
