"""Prove journal identity and order safety on the isolated testnet transport."""
from contextlib import closing
from dataclasses import replace
import sqlite3
from unittest import TestCase
from unittest.mock import patch

import execution_guard as guard
import continuity
import execution_audit as audit
import gateway as gw
import rehearsal as r
from tests import test_rehearsal


class ProtectedJournal(TestCase):
    def setUp(self):
        f=self.f=test_rehearsal.Rehearsal()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.path=f.target
        self.index=guard.Witness(f.permit,f.source,self.path).index
        self.assertTrue(self.index.is_relative_to(self.path.parent))

    def rejected(self):
        self.f.sdk.status='rejected'
        self.assertEqual(self.f.tick()['state'],'rejected')
        self.f.connect.reset_mock()

    def deny(self,permit=None):
        with self.assertRaises(gw.GuardError):
            self.f.tick(permit)
        self.f.connect.assert_not_called()
        self.assertEqual(len(self.f.sdk.orders),1)

    def test_missing_and_empty_journal_cannot_reissue(self):
        self.rejected()
        saved=self.path.with_suffix('.saved')
        self.path.rename(saved)
        self.deny()
        self.assertFalse(self.path.exists())
        self.path.touch()
        self.deny()
        self.assertEqual(self.path.stat().st_size,0)
        saved.replace(self.path)
        self.assertEqual(self.f.tick()['state'],'flat')
        self.assertEqual(len(self.f.sdk.orders),1)

    def test_same_permit_cannot_move_to_another_folder(self):
        self.rejected()
        self.f.target=self.path.parent/'other'/'new.db'
        self.f.target.parent.mkdir()
        self.deny()
        self.assertFalse(self.f.target.exists())

    def test_earlier_copy_with_same_namespace_is_detected(self):
        f=self.f
        old=self.path.with_suffix('.preorder')
        with r._session(f.permit,f.source,self.path,consent=r.CONSENT,gateway_consent=gw.CONSENT) as session:
            with closing(sqlite3.connect(old)) as db:
                session.db.backup(db)
        self.rejected()
        self.assertTrue(audit.replay(self.path,check_guard=True)['host_guard']['matched'])
        old.replace(self.path)
        self.deny()
        with self.assertRaises(guard.Conflict):
            audit.replay(self.path,check_guard=True)

    def test_managed_signal_requires_current_independent_recovery_evidence(self):
        f=self.f
        copy=f.source.with_suffix('.mirror')
        with patch.object(continuity,'paths',return_value=(f.source,copy)):
            with self.assertRaisesRegex(gw.GuardError,'recovery evidence'):
                f.tick()
            f.connect.assert_not_called()
            continuity.seed(f.source,copy,'primary')
            continuity.publish('primary')
            self.assertEqual(f.tick()['state'],'filled')
            copy.rename(copy.with_suffix('.offline'))
            self.assertEqual(f.tick()['state'],'filled')
            self.assertEqual(f.tick()['halt'],'paper veto')
        self.assertEqual([o['reduceOnly'] for o in f.sdk.orders],[False,True])

    def test_lost_index_does_not_reenroll_existing_journal(self):
        self.rejected()
        self.index.rename(self.index.with_suffix('.saved'))
        self.deny()
        self.assertFalse(self.index.exists())
        self.f.target=self.path.with_suffix('.replacement')
        self.deny()
        self.assertFalse(self.f.target.exists())

    def test_replaced_owner_index_blocks_registration(self):
        self.rejected()
        old=self.index.with_suffix('.old')
        self.index.rename(old)
        self.index.write_bytes(old.read_bytes())
        self.deny()

    def test_direct_dispatch_refuses_another_journal_at_the_same_path(self):
        f=self.f
        with gw.Gateway(f.permit.owner,self.path,consent=gw.CONSENT) as g:
            check=g._check_endpoint
            def swap():
                check()
                if g.pending():
                    self.path.rename(self.path.with_suffix('.previous'))
                    self.path.write_bytes(b'new-file')
            g._check_endpoint=swap
            with self.assertRaisesRegex(gw.GuardError,'replaced'):
                g.submit('one','BTC','.0003',valid_until_ms=f.permit.valid_until_ms,reduce_only=False)
        self.assertFalse(f.sdk.orders)
        self.assertEqual(self.path.read_bytes(),b'new-file')

    def test_implicit_rollback_of_just_intents_cannot_reissue(self):
        self.rejected()
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute('DELETE FROM intents')
        self.deny()

    def test_protected_journal_rejects_raw_gateway(self):
        self.rejected()
        with self.assertRaisesRegex(gw.GuardError,'bound controller'):
            with gw.Gateway(self.f.permit.owner,self.path,consent=gw.CONSENT):
                self.fail('Bypassed controller')
        self.f.connect.assert_not_called()

    def test_raw_gateway_cannot_initialize_inside_paper_database(self):
        with self.assertRaisesRegex(gw.GuardError,'dedicated'):
            with gw.Gateway(self.f.permit.owner,self.f.source,consent=gw.CONSENT):
                self.fail('Paper database opened as order journal')
        self.assertIsNone(self.f.paper.execute("SELECT 1 FROM sqlite_master WHERE name='intents'").fetchone())
        self.f.connect.assert_not_called()

    def test_active_account_cannot_be_reserved_again_until_flat(self):
        f=self.f
        self.assertEqual(f.tick()['state'],'filled')
        f.connect.reset_mock()
        f.target=self.path.with_suffix('.other')
        second=replace(f.permit,valid_until_ms=f.permit.valid_until_ms+1)
        self.deny(second)
        f.target=self.path
        self.assertEqual(f.tick(flatten=True)['state'],'filled')
        self.assertEqual(f.tick()['state'],'flat')
        f.target=f.sdk.db=self.path.with_suffix('.other')
        f.sdk.status='rejected'
        self.assertEqual(f.tick(second)['state'],'rejected')
        self.assertEqual([x['reduceOnly'] for x in f.sdk.orders],[False,True,False])

    def test_interrupted_index_write_rolls_back_local_intent(self):
        f=self.f
        with r._session(f.permit,f.source,self.path,consent=r.CONSENT,gateway_consent=gw.CONSENT) as session:
            session.db.execute("""CREATE TRIGGER witness.reject_update BEFORE UPDATE ON sessions
                WHEN NEW.busy=1 BEGIN SELECT RAISE(ABORT,'simulated interruption'); END""")
            with self.assertRaisesRegex(sqlite3.IntegrityError,'simulated interruption'):
                session.cycle(False)
            self.assertFalse(session.pending())
            self.assertFalse(session.witness.busy(session.db))
            self.assertFalse(session.db.execute("SELECT 1 FROM events WHERE kind='intent'").fetchall())
        self.assertFalse(f.sdk.orders)

    def test_rollback_journals_required(self):
        self.rejected()
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('PRAGMA journal_mode=WAL').fetchone()[0],'wal')
        self.deny()

    def test_stop_written_after_intent_in_paper_database_blocks_order(self):
        import journal
        check=r._Session._dispatch_guard
        def veto(session,opening):
            if opening:
                journal.stop(self.f.paper)
            check(session,opening)
        with patch.object(r._Session,'_dispatch_guard',veto):
            self.assertEqual(self.f.tick()['state'],'rejected')
        self.assertFalse(self.f.sdk.orders)
        self.assertEqual(self.f.tick()['halt'],'paper veto')

    def test_replay_detects_removed_loss_latch_after_rebound(self):
        self.assertEqual(self.f.tick()['state'],'filled')
        self.f.sdk.equity='499'
        self.assertEqual(self.f.tick()['state'],'filled')
        self.f.sdk.equity='500'
        self.assertEqual(self.f.tick()['state'],'flat')
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("DELETE FROM events WHERE kind='stop'")
            db.execute('UPDATE rehearsal SET halt=NULL')
        with self.assertRaisesRegex(gw.GuardError,'loss observation'):
            audit.replay(self.path)

    def test_lock_receipt_detects_missing_direct_gateway_journal(self):
        with gw.Gateway(self.f.permit.owner,self.path,consent=gw.CONSENT):
            pass
        self.path.rename(self.path.with_suffix('.saved'))
        self.f.connect.reset_mock()
        with self.assertRaisesRegex(gw.GuardError,'missing'):
            with gw.Gateway(self.f.permit.owner,self.path,consent=gw.CONSENT):
                self.fail('Recreated journal')
        self.f.connect.assert_not_called()
        self.assertFalse(self.path.exists())
