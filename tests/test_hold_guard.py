"""Offline holding decisions when authority changes during the last book read."""
from dataclasses import replace
from decimal import Decimal as D
import unittest
from unittest.mock import patch

from history import HOUR
import journal
import rehearsal as r
from tests.test_account_clock import history
from tests.test_gateway import NOW
from tests.test_margin_hold import account


def during_quote(f, change):
    """A valid quote arrives after the change. Reduction preflight gets a fresh read."""
    original = f.sdk.l2_snapshot
    fired = False

    def read(coin):
        nonlocal fired
        if not fired:
            fired = True
            change()
        return original(coin)

    return patch.object(f.sdk, 'l2_snapshot', side_effect=read)


class HoldGuard(unittest.TestCase):
    def assert_exit(self, f, change, reason):
        before = D(f.sdk.position)
        self.assertNotEqual(before, 0)
        with during_quote(f, change):
            result = f.tick()
        self.assertEqual(result['state'], 'filled')
        self.assertEqual(D(result['qty']), -before)
        self.assertEqual(D(f.sdk.position), 0)
        self.assertEqual(history(f, 'stop'), [dict(reason=reason)])
        # Another session may confirm flat but cannot open or close twice.
        flat = f.tick()
        self.assertEqual((flat['state'], flat['halt']), ('flat', reason))
        self.assertEqual([o['reduceOnly'] for o in f.sdk.orders], [False, True])

    def test_operator_stop_while_waiting_for_book(self):
        with account() as f:
            f.tick()
            self.assert_exit(f, (f.target.parent/'STOP_TESTNET').touch, 'operator stop')

    def test_paper_marker_while_holding_short(self):
        with account() as f:
            f.new_signal(-.15, t=NOW+1000)
            f.new_signal(-.15, t=NOW+2000)
            f.advance(2000)
            self.assertLess(D(f.tick()['qty']), 0)
            marker = f.source.parent/'operator-stop'
            self.assert_exit(f, marker.touch, 'paper emergency stop')

    def test_new_paper_veto_without_marker(self):
        with account() as f:
            f.tick()
            self.assert_exit(f, lambda: journal.stop(f.paper), 'paper veto')

    def test_holding_limit_reached_despite_fresh_paper_signal(self):
        with account() as f:
            f.tick()
            f.advance(r.MAX_HOLD-100)
            f.new_signal(t=NOW+r.MAX_HOLD-100)
            self.assert_exit(f, lambda: f.advance(r.MAX_HOLD), 'holding time limit')

    def test_next_funding_hour_requires_updated_signal(self):
        with account() as f:
            f.advance(HOUR-100)
            f.new_signal(t=NOW+HOUR-100)
            f.permit = replace(f.permit, valid_until_ms=NOW+HOUR+20000)
            f.tick()
            self.assert_exit(f, lambda: f.advance(HOUR), 'paper veto')

    def test_signal_expires_while_waiting_for_book(self):
        with account() as f:
            f.tick()
            f.advance(89900)
            self.assert_exit(f, lambda: f.advance(90001), 'paper veto')

    def test_exact_signal_age_limit_still_holds(self):
        with account() as f:
            f.tick()
            f.advance(89900)
            with during_quote(f, lambda: f.advance(90000)):
                self.assertEqual(f.tick()['state'], 'holding')
            self.assertEqual(history(f, 'stop'), [])
            self.assertEqual(len(f.sdk.orders), 1)

    def test_earlier_loss_stop_preserved_when_operator_stop_arrives(self):
        with account() as f:
            f.tick()
            f.sdk.equity = '499'
            self.assert_exit(f, (f.target.parent/'STOP_TESTNET').touch, 'testnet loss limit')
