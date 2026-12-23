"""Stops must survive failed connections and failures during an authorized poll."""
from decimal import Decimal as D
from unittest.mock import patch
import unittest

from tests.test_account_clock import history
from tests.test_margin_hold import account
from tests import test_settlement
from tests.test_gateway import NOW


class HoldRecovery(unittest.TestCase):
    def test_first_hold_cannot_reuse_a_quote_older_than_opening(self):
        with account() as f:
            f.tick()
            f.advance(250)
            current = f.sdk.l2_snapshot
            stale = dict(current('BTC'),time=NOW-1)
            with patch.object(f.sdk,'l2_snapshot',side_effect=[stale,current('BTC')]):
                self.assertEqual(f.tick()['state'],'filled')
            self.assertEqual(f.tick()['halt'],'holding book clock regressed')
            self.assertEqual([o['reduceOnly'] for o in f.sdk.orders],[False,True])

    def test_rollback_to_previously_valid_paper_observation(self):
        import rehearsal
        with account() as f:
            f.tick()
            old = rehearsal._approved_signal(f.source,f.permit)
            f.advance(2000)
            f.new_signal(t=NOW+2000)
            self.assertEqual(f.tick()['state'],'holding')
            f.advance(3000)
            with patch.object(rehearsal,'_approved_signal',return_value=old):
                self.assertEqual(f.tick()['state'],'filled')
            self.assertEqual(f.tick()['halt'],'paper veto')
            self.assertEqual([o['reduceOnly'] for o in f.sdk.orders],[False,True])

    def test_recheck_at_first_funding_boundary_even_before_normal_poll(self):
        f=test_settlement.Settlement()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.stop_after_entry=False
        report=f.start_session()
        self.assertEqual(f.api.orders[1]['timestamp'],NOW+20)
        self.assertEqual(report['state'],'reconciled')

    def test_late_funding_after_reduction_still_requires_review(self):
        f=test_settlement.Settlement()
        self.addCleanup(f.doCleanups)
        f.setUp()
        original=f.api.user_funding_history

        def delayed(*args):
            return [dict(x,time=NOW+50) for x in original(*args)]

        with patch.object(f.api,'user_funding_history',side_effect=delayed):
            report=f.start_session()
        self.assertEqual(report['state'],'review_required')
        self.assertEqual(report['reason'],'funding and fills overlap')
        self.assertEqual(D(f.api.position),0)

    def test_disconnected_stop_survives_removal(self):
        for phase in ('before', 'connect', 'book'):
            for marker, reason in (('STOP_TESTNET','operator stop'),
                                   ('operator-stop','paper emergency stop')):
                with self.subTest(phase=phase, marker=marker), account() as f:
                    f.tick()
                    path=f.target.parent/marker
                    if phase=='before':
                        path.touch()

                    def offline(*_):
                        if phase!='before':
                            path.touch()
                        raise TimeoutError()

                    blocked=(patch.object(f.sdk,'l2_snapshot',side_effect=offline)
                             if phase=='book' else patch('gateway._connect',side_effect=offline))
                    with blocked, self.assertRaises(TimeoutError):
                        f.tick()
                    path.unlink()
                    self.assertEqual(history(f,'stop'),[dict(reason=reason)])
                    self.assertEqual(f.tick()['state'],'filled')
                    self.assertEqual(f.tick()['halt'],reason)
                    self.assertEqual(D(f.sdk.position),0)
                    self.assertEqual([o['reduceOnly'] for o in f.sdk.orders],[False,True])
