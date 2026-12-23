"""Concurrent stop verification against disposable active and recovery files."""
from contextlib import closing
import json
import unittest
from unittest.mock import patch

import atlas
import continuity as c
import emergency
import emergency_drill as drill
import journal
import pair_forward as hedge
import pair_recovery as phases
import stop_check


class ConcurrentStop(unittest.TestCase):
    def setUp(self):
        self.clock=self.enterContext(drill.isolated())
        self.assertFalse(emergency.halt())
        self.tick()
        self.prior={kind:emergency.inspect(kind) for kind in emergency.EXPECTED}
        self.assertTrue(all(stop_check.flat(x) for x in self.prior.values()))

    def tick(self):
        self.clock[0]+=60000
        drill.primary_tick(self.clock[0],False)
        drill.hedge_tick(self.clock[0],False)

    def during_replay(self,action):
        # Both immutable copies have been captured when the hedge restore ends.
        # Execute real transitions at this boundary without thread timing races.
        restore=c.drill
        done=[]
        def change(path,kind):
            result=restore(path,kind)
            if kind=='hedge':
                action()
                done.append(True)
            return result
        with patch.object(c,'drill',side_effect=change):
            report=emergency.report(True)
        # The emergency console catches all exceptions, including fixture errors.
        self.assertEqual(done,[True],report)
        return report

    def denied(self,action,kind,reason=None):
        report=self.during_replay(action)
        self.assertFalse(report['verified_stopped_and_flat'],report)
        row=report['groups'][kind]
        self.assertFalse(row['verified'],row)
        if reason:
            self.assertIn(reason,row.get('problem',''),row)
        return row

    def test_fresh_observations_extend_both_replays_beyond_original_expiry(self):
        def append():
            for _ in range(4):
                self.tick()
        result=self.during_replay(append)
        self.assertTrue(result['verified_stopped_and_flat'],result)
        for kind,row in result['groups'].items():
            self.assertEqual(row['replay_record'],self.prior[kind]['record'])
            self.assertEqual(row['additional_observations'],4)
            self.assertEqual(row['head'],emergency.inspect(kind)['head'])
            self.assertEqual(row['observed_ms'],self.clock[0])
            self.assertTrue(row['verified'] and row['mirrored'])

    def test_one_fresh_worker_cannot_extend_a_stale_peer(self):
        def append():
            self.clock[0]+=180001
            drill.primary_tick(self.clock[0],False)
        row=self.denied(append,'hedge')
        self.assertFalse(row['fresh'])

    def test_exact_bound_then_overflow(self):
        # Each stopped observation here adds two ledger rows per group.
        def two():
            self.tick()
            self.tick()
        with patch.object(stop_check,'MAX_ROWS',4):
            first=self.during_replay(two)
            self.assertTrue(first['verified_stopped_and_flat'],first)
        with patch.object(stop_check,'MAX_ROWS',3):
            self.denied(two,'primary','Too many concurrent records')

    def test_primary_tail_must_agree_with_restore(self):
        def damage():
            self.tick()
            with closing(c.existing(c.paths('primary')[1],write=True)) as db,db:
                db.execute("UPDATE ledger SET message='changed' WHERE kind='mark' AND t=?",
                           (self.clock[0],))
        self.denied(damage,'primary','Concurrent records differ')

    def test_same_damage_in_both_hedge_copies_cannot_pass(self):
        def damage():
            self.tick()
            # The final completion is untouched. The earlier preparation must
            # still be checked even when both copies have identical contents.
            for path in c.paths('hedge'):
                with closing(c.existing(path,write=True)) as db,db:
                    db.execute("UPDATE history SET payload='{}' WHERE id=?",
                               (self.prior['hedge']['record']+1,))
        self.denied(damage,'hedge','Invalid appended hedge record')

    def test_both_equity_indexes_must_match_the_new_marks(self):
        def damage():
            self.tick()
            for path in c.paths('primary'):
                with closing(c.existing(path,write=True)) as db,db:
                    db.execute('UPDATE curve SET equity=equity+1 WHERE t=?',(self.clock[0],))
        self.denied(damage,'primary','Changed stopped equity index')

    def test_consistent_commit_cannot_change_a_shadow_account(self):
        def append():
            self.clock[0]+=60000
            t=self.clock[0]
            with closing(c.existing(c.paths('primary')[0],write=True)) as db:
                mark=json.loads(db.execute(
                    "SELECT body FROM ledger WHERE kind='mark' ORDER BY id DESC LIMIT 1"
                ).fetchone()[0])
                with journal.transaction(db,t) as (s,emit):
                    s['last_ok']=t
                    s['shadows']['Capped long']['a']['realized']+=1
                    emit('mark','Paper checkpoint',body=mark)
                    db.execute('INSERT INTO curve VALUES(?,?,?)',
                               (t,mark['stats']['equity'],mark['covered']))
                c.publish('primary')
        self.denied(append,'primary','Primary account changed during stop')

    def test_hedge_waiting_for_second_book_does_not_confirm_flat(self):
        def partial():
            self.clock[0]+=60000
            t=self.clock[0]
            with closing(c.existing(c.paths('hedge')[0],write=True)) as db:
                state,_=hedge.last(db)
                sm,pm=state['reference']
                def book(asset,mid,stamp):
                    return dict(asset=asset,t=stamp,bids=[[mid*.9999,100]],asks=[[mid*1.0001,100]])
                phases.commit(db,'prepare',t=t-2300,point=state['point'],rates=[],veto=None,
                              perp=book(hedge.PERP,pm,t-3500),spot=book(hedge.SPOT,sm,t-2800))
        self.denied(partial,'hedge','outside a verified flat stop')
        self.assertTrue(emergency.inspect('hedge')['pending_instructions'])

    def test_outage_then_recovery_is_not_an_unbroken_flat_tail(self):
        def outage():
            with closing(c.existing(c.paths('primary')[0],write=True)) as db:
                journal.error(db,TimeoutError('test outage'))
            self.tick()
        self.denied(outage,'primary','Stop interrupted by error')
        self.assertIsNone(emergency.inspect('primary')['error'])

    def test_release_and_second_stop_require_a_new_full_replay(self):
        def relatch():
            directory=c.paths('primary')[0].parent
            atlas.control(directory,True)
            atlas.control(directory,False)
            self.tick()
        self.denied(relatch,'primary','Stop interrupted by control')
        self.assertTrue(emergency.report(True)['verified_stopped_and_flat'])

    def test_clearing_marker_blocks_confirmation_even_without_a_new_head(self):
        row=self.denied(lambda:c.set_stop('primary',False),'primary')
        self.assertFalse(row['marker'])
        self.assertEqual(row['head'],self.prior['primary']['head'])
