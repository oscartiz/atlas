"""Exercise the bounded controller with no credentials, HTTP, wall-clock waits or SDK."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import gateway as gw
import journal
import paper
import rehearsal as r
import supervisor as sup
from history import digest
from tests.test_gateway import ACCOUNT, NOW, FakeExchange
from tests.test_paper import book,proposal


class Supervision(unittest.TestCase):
    def setUp(self):
        folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch('execution_guard.ROOT',folder/'guards'))
        self.paper=journal.connect(folder)
        self.addCleanup(self.paper.close)
        self.source=folder/'paper.sqlite3'
        self.target=folder/'orders.db'
        self.sdk=FakeExchange(self.target)
        self.connect=self.enterContext(patch.object(gw,'_connect',return_value=(self.sdk,str)))
        self.clock=self.enterContext(patch.object(gw,'_ms',return_value=NOW))
        self.monotonic=self.enterContext(patch.object(sup.time,'monotonic',return_value=0))
        self.pause=self.enterContext(patch.object(sup.time,'sleep',side_effect=self.advance))
        fc=proposal(NOW)
        m=fc['Example']
        del m['id']
        m['id']=digest(m)[:16]
        paper.apply(self.paper,NOW,fc,book(NOW,50000),{},None,NOW)
        self.permit=r.Approval(ACCOUNT,NOW,m['id'],'BTC','long',NOW+20000)
        self.base=dict(controller_consent=r.CONSENT,gateway_consent=gw.CONSENT,consent=sup.CONSENT)
        self.on_tick=lambda:None

    def advance(self,seconds):
        self.monotonic.return_value+=seconds
        self.clock.return_value=NOW+int(self.monotonic.return_value*1000)
        self.sdk.book_time=self.sdk.account_time=self.clock.return_value
        if self.pause.call_count>55:
            raise SystemExit('unbounded retry')
        self.on_tick()

    def run_session(self,**changes):
        return sup.supervise(self.permit,self.source,self.target,**{**self.base,**changes})

    def test_missing_opt_in_never_connects(self):
        for key in self.base:
            with self.assertRaises(gw.GuardError):
                self.run_session(**{key:''})
        self.connect.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_lost_ack_exit_and_restart(self):
        self.sdk.fail=TimeoutError('secret omitted')
        # The first acknowledgement is lost. The fill appears on the next check.
        def recover():
            self.sdk.fail=None
        self.on_tick=recover
        result=self.run_session()
        self.assertTrue(result['flat_confirmed'])
        self.assertEqual(result['halt'],'unconfirmed order')
        self.assertEqual([o['reduceOnly'] for o in self.sdk.orders],[False,True])
        self.assertTrue(self.run_session()['flat_confirmed'])
        self.assertEqual(len(self.sdk.orders),2)

    def test_open_is_canceled_only_once(self):
        self.sdk.status='open'
        result=self.run_session()
        self.assertTrue(result['flat_confirmed'])
        self.assertEqual(len(self.sdk.orders),1)
        self.assertEqual(len(self.sdk.cancelled),1)

    def test_visibility_loss_latches_and_does_not_enter_again(self):
        original=self.sdk.user_state
        def outage(address):
            if self.pause.call_count==1:
                raise TimeoutError('sensitive')
            return original(address)
        self.sdk.user_state=outage
        result=self.run_session()
        self.assertTrue(result['flat_confirmed'])
        self.assertEqual(result['halt'],'supervisor fault | TimeoutError')
        self.assertEqual(len(self.sdk.orders),2)
        self.assertEqual(self.connect.call_count,2)
        self.assertNotIn('sensitive',str(result))

    def test_unexplained_inventory_never_traded(self):
        self.sdk.position='.002'
        result=self.run_session()
        self.assertFalse(result['flat_confirmed'])
        self.assertFalse(self.sdk.orders)

    def test_unresolved_intent_escalates_without_resend(self):
        self.sdk.fail=TimeoutError()
        self.sdk.query_order_by_cloid=lambda *_:dict(status='unknownOid')
        result=self.run_session()
        self.assertEqual(result['state'],'review_required')
        self.assertFalse(result['flat_confirmed'])
        self.assertEqual(len(self.sdk.orders),1)
        self.assertGreaterEqual(self.monotonic.return_value,sup.RECOVERY_S)

    def test_reduction_budget_survives_restart(self):
        def reject_reductions():
            self.sdk.status='rejected'
            (self.target.parent/'STOP_TESTNET').touch()
        self.on_tick=reject_reductions
        self.assertFalse(self.run_session()['flat_confirmed'])
        self.assertEqual(len(self.sdk.orders),1+sup.EXIT_REQUESTS)
        self.assertTrue(all(x['reduceOnly'] for x in self.sdk.orders[1:]))
        self.assertFalse(self.run_session()['flat_confirmed'])
        self.assertEqual(len(self.sdk.orders),1+sup.EXIT_REQUESTS)

    def test_interrupt_persists_before_resume(self):
        def interrupt():
            raise KeyboardInterrupt()
        self.on_tick=interrupt
        with self.assertRaises(KeyboardInterrupt):
            self.run_session()
        self.on_tick=lambda:None
        result=self.run_session()
        self.assertTrue(result['flat_confirmed'])
        self.assertEqual(result['halt'],'supervisor interrupted')
        self.assertEqual(len(self.sdk.orders),2)

    def test_stale_signal_automatically_exits(self):
        result=self.run_session()
        self.assertTrue(result['flat_confirmed'])
        self.assertEqual(result['halt'],'paper veto')
        self.assertEqual(len(self.sdk.orders),2)

    def test_failed_setup_cannot_infer_flat(self):
        self.connect.side_effect=TimeoutError()
        self.assertFalse(self.run_session()['flat_confirmed'])
        self.assertFalse(self.sdk.orders)

    def test_offline_journal_replay_and_costs(self):
        import execution_audit
        self.assertTrue(self.run_session()['flat_confirmed'])
        self.connect.reset_mock()
        result=execution_audit.replay(self.target)
        self.assertTrue(result['historical_only'])
        self.assertIsNotNone(result['last_confirmed_flat_ms'])
        self.assertEqual(gw.D(result['last_recorded_position']),0)
        self.assertEqual(result['fills'],2)
        self.assertEqual(gw.D(result['fees']),gw.D('.02'))
        self.assertEqual(gw.D(result['realized_after_fees']),gw.D('-.02'))
        self.assertGreater(gw.D(result['midpoint_cost_included_in_prices']),0)
        self.assertNotIn(ACCOUNT,str(result))
        self.connect.assert_not_called()

    def test_audit_rejects_changed_order_result(self):
        import execution_audit
        self.run_session()
        db=sqlite3.connect(self.target)
        with db:
            db.execute("UPDATE intents SET result=json_set(result,'$.fees','0') WHERE opening=1")
        db.close()
        with self.assertRaisesRegex(gw.GuardError,'terminal'):
            execution_audit.replay(self.target)

    def test_audit_does_not_assume_flat_from_unconfirmed_order(self):
        import execution_audit
        self.sdk.fail=TimeoutError()
        self.sdk.query_order_by_cloid=lambda *_:dict(status='unknownOid')
        self.assertFalse(self.run_session()['flat_confirmed'])
        result=execution_audit.replay(self.target)
        self.assertEqual(result['pending'],[r.ENTRY])
        self.assertIsNone(result['last_confirmed_flat_ms'])
        self.assertIsNone(result['other_equity_change'])

    def test_rejected_order_audit(self):
        import execution_audit
        self.sdk.status='rejected'
        self.assertTrue(self.run_session()['flat_confirmed'])
        result=execution_audit.replay(self.target)
        self.assertEqual(result['orders'][0]['state'],'rejected')
        self.assertEqual(result['fills'],0)
        self.assertIsNotNone(result['last_confirmed_flat_ms'])

    def test_canceled_order_audit(self):
        import execution_audit
        self.sdk.status='open'
        self.assertTrue(self.run_session()['flat_confirmed'])
        result=execution_audit.replay(self.target)
        self.assertEqual(result['orders'][0]['state'],'canceled')
        self.assertEqual(result['fills'],0)
