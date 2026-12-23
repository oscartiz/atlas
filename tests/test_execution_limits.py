"""Use disposable supervised journals and a simulated order service throughout."""
from contextlib import closing
from dataclasses import replace
import sqlite3
import unittest
from unittest.mock import patch

import execution_audit
import execution_guard
import gateway as gw
import rehearsal
import supervisor
from tests import test_rehearsal, test_supervisor


class Limits(unittest.TestCase):
    def setUp(self):
        f=self.f=test_rehearsal.Rehearsal()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.index=execution_guard.Witness(f.permit,f.source,f.target).index
        self.assertTrue(self.index.is_relative_to(f.target.parent))

    def next_journal(self):
        f=self.f
        f.target=f.sdk.db=f.target.with_suffix('.second')
        f.permit=replace(f.permit,valid_until_ms=f.permit.valid_until_ms+1)

    def test_account_cut_crossed_only_at_settlement(self):
        f=self.f
        original=f.sdk.user_state
        def state(account):
            value=original(account)
            if f.sdk.position!='0':
                value['marginSummary']['accountValue']='498.90'
            return value
        with patch.object(f.sdk,'user_state',side_effect=state):
            self.assertEqual(f.tick()['state'],'filled')
        # The observed low vanishes, but the stop must survive a full restart.
        self.assertEqual(f.sdk.equity,'500')
        first=execution_audit.replay(f.target,check_guard=True)
        self.assertEqual(first['halt'],'testnet loss limit')
        self.assertEqual(f.tick()['state'],'filled')
        self.assertEqual(f.tick()['state'],'flat')
        self.assertEqual([o['reduceOnly'] for o in f.sdk.orders],[False,True])
        self.assertEqual(execution_audit.replay(f.target)['halt'],'testnet loss limit')

    def test_peak_sampled_at_fill_can_trigger_later_drawdown(self):
        f=self.f
        original=f.sdk.user_state
        def state(account):
            value=original(account)
            if f.sdk.orders:
                value['marginSummary']['accountValue']='501.50'
            return value
        with patch.object(f.sdk,'user_state',side_effect=state):
            f.tick()
        self.assertIsNone(execution_audit.replay(f.target)['halt'])
        self.assertEqual(f.tick()['state'],'filled')
        self.assertEqual(f.tick()['halt'],'testnet loss limit')

    def test_owner_budget_and_intent_commit_or_abort_together(self):
        f=self.f
        with rehearsal._session(f.permit,f.source,f.target,consent=rehearsal.CONSENT,
                                gateway_consent=gw.CONSENT) as s:
            s.db.execute("""CREATE TRIGGER witness.cut BEFORE UPDATE ON sessions
                            WHEN NEW.busy=1 BEGIN SELECT RAISE(ABORT,'simulated rollback'); END""")
            with self.assertRaises(sqlite3.IntegrityError):
                s.cycle(False)
            self.assertFalse(s.pending())
            self.assertFalse(f.sdk.orders)
            self.assertEqual(s.db.execute('SELECT COUNT(*) FROM witness.opening_budget').fetchone()[0],0)
            self.assertEqual(s.db.execute("SELECT COUNT(*) FROM events WHERE kind='owner_budget'").fetchone()[0],0)
            s.db.execute('DROP TRIGGER witness.cut')
        f.tick()
        report=execution_audit.replay(f.target,check_guard=True)
        self.assertEqual(report['owner_entry_number'],1)
        self.assertEqual(report['prior_openings_in_window'],0)

    def test_lost_owner_row_blocks_new_entry_and_audit_but_allows_reduction(self):
        f=self.f
        self.assertEqual(f.tick()['state'],'filled')
        with closing(sqlite3.connect(self.index)) as db,db:
            db.execute('DELETE FROM opening_budget')
        with self.assertRaisesRegex(gw.GuardError,'budget history'):
            execution_audit.replay(f.target,check_guard=True)
        self.assertEqual(f.tick(flatten=True)['state'],'filled')
        self.assertEqual(f.tick()['state'],'flat')
        self.next_journal()
        with self.assertRaisesRegex(gw.GuardError,'budget history'):
            f.tick()
        self.assertEqual([o['reduceOnly'] for o in f.sdk.orders],[False,True])

    def test_missing_budget_schema_is_not_reset(self):
        f=self.f
        f.sdk.status='rejected'
        self.assertEqual(f.tick()['state'],'rejected')
        self.assertEqual(f.tick()['state'],'flat')
        with closing(sqlite3.connect(self.index)) as db,db:
            db.execute('DROP TABLE opening_budget')
        self.next_journal()
        with self.assertRaisesRegex(gw.GuardError,'budget history'):
            f.tick()
        self.assertEqual(len(f.sdk.orders),1)

    def test_corrupt_earlier_equity_cannot_grant_new_slot(self):
        f=self.f
        f.sdk.status='rejected'
        f.tick()
        f.tick()
        with closing(sqlite3.connect(self.index)) as db,db:
            db.execute("UPDATE opening_budget SET proof=json_set(proof,'$.item.equity','405')")
        self.next_journal()
        with self.assertRaisesRegex(gw.GuardError,'budget history'):
            f.tick()
        self.assertEqual(len(f.sdk.orders),1)

    def test_changed_order_poll_and_missing_equity_fail_offline_audit(self):
        f=self.f
        f.tick()
        with closing(sqlite3.connect(f.target)) as db:
            oid,detail=db.execute("SELECT id,detail FROM events WHERE kind='order_seen'").fetchone()
            with db:
                db.execute("UPDATE events SET detail=json_set(detail,'$.oid',927) WHERE id=?",(oid,))
            with self.assertRaises(gw.GuardError):
                execution_audit.replay(f.target)
            with db:
                db.execute("UPDATE events SET detail=? WHERE id=?",(detail,oid))
                db.execute("DELETE FROM events WHERE kind='equity' AND id>?",(oid,))
            with self.assertRaisesRegex(gw.GuardError,'settlement equity'):
                execution_audit.replay(f.target)


class LastExit(unittest.TestCase):
    def setUp(self):
        f=self.f=test_supervisor.Supervision()
        self.addCleanup(f.doCleanups)
        f.setUp()
        def advance():
            (f.target.parent/'STOP_TESTNET').touch()
            if len(f.sdk.orders)<=supervisor.EXIT_REQUESTS:
                f.sdk.status='open' if len(f.sdk.orders)==supervisor.EXIT_REQUESTS else 'rejected'
        f.on_tick=advance

    def test_cancel_at_final_slot_with_residual_stays_unconfirmed(self):
        f=self.f
        result=f.run_session()
        self.assertFalse(result['flat_confirmed'])
        self.assertEqual(len(f.sdk.orders),1+supervisor.EXIT_REQUESTS)
        self.assertEqual(f.sdk.cancelled,[('BTC',f.sdk.orders[-1]['cloid'])])
        self.assertTrue(gw.D(f.sdk.position))
        report=execution_audit.replay(f.target,check_guard=True)
        self.assertEqual(report['orders'][-1]['state'],'canceled')
        self.assertTrue(report['host_guard']['awaiting_flat_observation'])
        self.assertFalse(f.run_session()['flat_confirmed'])
        self.assertEqual(len(f.sdk.cancelled),1)
        self.assertEqual(len(f.sdk.orders),1+supervisor.EXIT_REQUESTS)

    def test_cancellation_race_can_flatten_with_delayed_fills(self):
        f=self.f
        api=f.sdk
        fills=[]
        real=f.on_tick
        def advance():
            real()
            if fills:
                api.fills.extend(fills)
                fills.clear()
        def race(coin,cid):
            api.cancelled.append((coin,cid))
            order=api.orders[-1]
            order['sz']='0'
            api.status='filled'
            fills.append(dict(coin=coin,oid=order['oid'],side='A',sz=order['origSz'],
                              px=order['limitPx'],fee='0.01',time=order['timestamp'],tid=890,
                              feeToken='USDC',closedPnl='0',startPosition=api.position))
            api.position='0'
            raise TimeoutError()
        f.on_tick=advance
        api.cancel_by_cloid=race
        self.assertTrue(f.run_session()['flat_confirmed'])
        self.assertEqual(len(api.cancelled),1)
        self.assertEqual(len(api.orders),1+supervisor.EXIT_REQUESTS)
        self.assertTrue(f.run_session()['flat_confirmed'])
        self.assertEqual(len(api.orders),1+supervisor.EXIT_REQUESTS)



class OwnerClearance(unittest.TestCase):
    def setUp(self):
        from tests import test_settlement
        self.f=f=test_settlement.Settlement()
        self.addCleanup(f.doCleanups)
        f.setUp()

    def peer(self):
        f=self.f
        permit=replace(f.permit,valid_until_ms=f.permit.valid_until_ms+1)
        return execution_guard.Witness(permit,f.source,f.path.with_suffix('.next'))

    def blocked(self):
        f=self.f
        self.assertIs(execution_audit.replay(f.path,check_guard=True)['host_guard']['closing_audit_committed'],False)
        next_session=self.peer()
        with self.assertRaisesRegex(gw.GuardError,'requires reconciliation'):
            next_session.precheck()
        self.assertFalse(next_session.target.exists())
        self.assertEqual(len(f.api.orders),2)

    def test_flat_account_waits_until_funding_history_reconciles(self):
        f=self.f
        with patch.object(f.api,'user_funding_history',side_effect=TimeoutError):
            self.assertEqual(f.start_session()['state'],'review_required')
        self.blocked()
        self.assertEqual(f.resume()['state'],'reconciled')
        self.peer().precheck()
        self.assertEqual(len(f.api.orders),2)
        self.assertIs(execution_audit.replay(f.path,check_guard=True)['host_guard']['closing_audit_committed'],True)

    def test_new_failed_attempt_invalidates_earlier_reconciliation(self):
        f=self.f
        self.assertEqual(f.start_session()['state'],'reconciled')
        self.peer().precheck()
        with patch.object(f.api,'historical_orders',side_effect=TimeoutError):
            self.assertEqual(f.resume()['state'],'review_required')
        self.blocked()
        self.assertEqual(f.resume()['state'],'reconciled')
        self.peer().precheck()

    def test_unexplained_cent_and_interrupted_audit_keep_entries_blocked(self):
        f=self.f
        f.api.adjustment=gw.D('0.01')
        self.assertEqual(f.start_session()['state'],'review_required')
        self.blocked()
        with patch.object(supervisor.settlement,'capture',side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                f.resume()
        self.blocked()

    def test_last_accounting_commit_is_required(self):
        f=self.f
        with patch.object(supervisor.owner_budget,'confirm',side_effect=sqlite3.OperationalError):
            self.assertEqual(f.start_session()['state'],'review_required')
        self.blocked()
        self.assertEqual(f.resume()['state'],'reconciled')
        self.peer().precheck()
        self.assertEqual(len(f.api.orders),2)


    def test_superseded_approval_is_read_only_after_next_opening(self):
        from tests import test_gateway, test_settlement
        f=self.f
        self.assertEqual(f.start_session()['state'],'reconciled')
        original_index=execution_guard.ROOT
        original=execution_audit.replay(f.path,check_guard=True)
        old=execution_guard.Witness(f.permit,f.source.resolve(),f.path.resolve())

        def later(offset):
            # A separate paper source, journal and simulated clock, same owner registry.
            at=test_gateway.NOW+offset*3_600_000
            with patch.object(test_settlement,'NOW',at),patch.object(test_gateway,'NOW',at):
                other=test_settlement.Settlement()
                try:
                    other.setUp()
                    with patch.object(execution_guard,'ROOT',original_index):
                        self.assertEqual(other.start_session()['state'],'reconciled')
                        current=execution_audit.replay(other.path,check_guard=True)
                        self.assertEqual(current['prior_openings_in_window'],offset)
                        self.assertTrue(current['host_guard']['closing_audit_committed'])
                finally:
                    other.doCleanups()
        old.precheck()
        later(1)
        f.connect.reset_mock()
        outcome=supervisor.supervise(f.permit,f.source,f.path,consent=supervisor.CONSENT,
                                     controller_consent=rehearsal.CONSENT,gateway_consent=gw.CONSENT)
        self.assertFalse(outcome['flat_confirmed'])
        f.connect.assert_not_called()
        # The stop writer could have checked eligibility before the second approval.
        with self.assertRaisesRegex(execution_guard.Conflict,'newer opening'):
            rehearsal._persist_exit(f.permit,f.source.resolve(),f.path.resolve(),'delayed stop')
        self.assertEqual(execution_audit.replay(f.path,check_guard=True),original)
        later(2)

