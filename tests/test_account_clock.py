"""Keep simulated testnet decisions on the latest durable account snapshot."""
from contextlib import closing
import json
import sqlite3
import unittest
from unittest.mock import patch

import gateway as gw
from tests import test_supervisor
from tests.test_gateway import NOW
from tests.test_margin_hold import account


def responses(f, *offsets):
    """Vary only the returned account times, independent of the order clock."""
    original = f.sdk.user_state
    stamps = iter(offsets)

    def state(owner):
        return dict(original(owner), time=NOW + next(stamps))

    return patch.object(f.sdk, 'user_state', side_effect=state)


def history(f, kind):
    with closing(sqlite3.connect(f.target)) as db:
        return [json.loads(row[0]) for row in db.execute(
            'SELECT detail FROM events WHERE kind=? ORDER BY id', (kind,))]


class AccountClock(unittest.TestCase):
    def assert_rejected(self, f, offset, stage, reason='account clock regressed'):
        stamps = [x['account_ms'] for x in history(f, 'equity')]
        self.assertEqual(stamps, sorted(stamps))
        self.assertNotIn(NOW + offset, stamps)
        self.assertEqual([x['reason'] for x in history(f, 'stop')], [reason])
        self.assertIn(dict(account_ms=NOW + offset, through=stamps[-1], stage=stage),
                      history(f, 'account_regression'))

    def assert_recovery(self, f, reason='account clock regressed'):
        f.advance(9000)
        self.assertEqual(f.tick()['state'], 'filled')
        self.assertEqual(f.tick()['halt'], reason)
        self.assertEqual([x['reduceOnly'] for x in f.sdk.orders], [False, True])
        self.assertEqual(gw.D(f.sdk.position), 0)

    def test_reopened_poll_newer_than_order_but_older_than_last_equity_sample(self):
        with account() as f:
            order = f.tick()
            f.advance(8000)
            self.assertEqual(f.tick()['state'], 'holding')
            f.sdk.account_time = NOW + 6000
            self.assertGreater(f.sdk.account_time, order['settled_ms'])
            # Every tick opens the original journal in a new controller.
            with self.assertRaisesRegex(gw.GuardError, 'account clock regressed'):
                f.tick()
            self.assert_rejected(f, 6000, 'poll')
            self.assertEqual(len(f.sdk.orders), 1)
            self.assert_recovery(f)

    def test_entry_preflight_never_appends_old_balance_or_reserves_order(self):
        with account() as f:
            f.advance(8000)
            with responses(f, 8000, 6000), self.assertRaises(gw.GuardError):
                f.tick()
            self.assert_rejected(f, 6000, 'preflight')
            self.assertFalse(history(f, 'intent'))
            self.assertEqual(f.tick()['halt'], 'account clock regressed')
            self.assertFalse(f.sdk.orders)

    def test_reduction_preflight_keeps_the_existing_stop_and_waits_for_fresh_state(self):
        with account() as f:
            self.assertEqual(f.tick()['state'], 'filled')
            f.advance(8000)
            with responses(f, 8000, 6000), self.assertRaises(gw.GuardError):
                f.tick(flatten=True)
            self.assert_rejected(f, 6000, 'preflight', 'operator stop')
            self.assertEqual(len(history(f, 'intent')), 1)
            self.assertEqual(len(f.sdk.orders), 1)
            self.assert_recovery(f, 'operator stop')

    def test_regressed_settlement_stays_pending_until_reconciled(self):
        with account() as f:
            # Simulate interruption after the settlement equity committed, before
            # the terminal result. The next session must reconcile the same order.
            with responses(f, 0, 0, 800), patch.object(gw.Gateway, '_record',
                    side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                f.tick()
            self.assertEqual(history(f, 'equity')[-1]['account_ms'], NOW + 800)
            f.advance(1000)
            with responses(f, 400):
                result = f.tick()
            self.assertGreater(NOW + 400, f.sdk.orders[0]['timestamp'])
            self.assertEqual(result['state'], 'uncertain')
            self.assert_rejected(f, 400, 'settlement', 'unconfirmed order')
            self.assertFalse(history(f, 'filled'))
            self.assertEqual(len(f.sdk.orders), 1)
            self.assert_recovery(f, 'unconfirmed order')

    def test_supervisor_never_confirms_flat_from_regressed_poll(self):
        f = test_supervisor.Supervision()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.on_tick = lambda: (f.target.parent / 'STOP_TESTNET').touch()
        original = f.sdk.user_state

        def stale_after_exit(owner):
            state = original(owner)
            if len(f.sdk.orders) == 2:
                # The reduction settled at +5000. Only its first snapshot is current.
                state['time'] = NOW + (5800 if f.pause.call_count == 1 else 5400)
            return state

        with patch.object(f.sdk, 'user_state', side_effect=stale_after_exit):
            self.assertFalse(f.run_session()['flat_confirmed'])
        self.assert_rejected(f, 5400, 'poll', 'operator stop')
        self.assertFalse(history(f, 'confirmed_flat'))
        self.assertTrue(f.run_session()['flat_confirmed'])
        self.assertEqual([x['reduceOnly'] for x in f.sdk.orders], [False, True])

    def test_equal_account_times_are_valid(self):
        with account() as f:
            self.assertEqual(f.tick()['state'], 'filled')
            self.assertEqual(f.tick()['state'], 'holding')
            self.assertFalse(history(f, 'stop'))
            self.assertEqual(f.tick(flatten=True)['state'], 'filled')
            self.assertEqual(f.tick()['state'], 'flat')
            self.assertEqual({x['account_ms'] for x in history(f, 'equity')}, {NOW})
