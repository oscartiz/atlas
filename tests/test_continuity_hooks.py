"""Integration of startup guards and independent stops in temporary installations."""
from contextlib import closing,redirect_stderr,redirect_stdout
import io
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import atlas
import continuity as c
import journal
import pair_forward as f
import pair_recovery as r
import paper
import paper_audit
import safety
from tests.test_pair_forward import books,POINT,T as HP
from tests.test_paper import book,proposal,T


class Hooks(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch.multiple(c,APP=self.root,RECOVERY=self.root/'recovery'))
        self.enterContext(patch.multiple(f,APP=self.root,ROOT=self.root/'hedge-worker'))
        self.p,self.pm=c.paths('primary')
        self.h,self.hm=c.paths('hedge')
        for kind in ('primary','hedge'):
            c.paths(kind)[0].parent.mkdir()
            c.provision(kind)
        self.db=self.enterContext(closing(atlas.connect(self.p.parent)))
        self.hedge=self.enterContext(closing(c.existing(self.h,write=True)))
        self.enterContext(patch.object(paper.liquidations,'fetch',return_value=None))
        self.enterContext(patch.object(paper.market,'_info',side_effect=AssertionError('network')))

    def primary(self):
        paper.apply(self.db,T,proposal(T),book(T),{},None,0)
        self.assertTrue(c.after_commit(self.db,'primary'))

    def prepare(self):
        q=books(HP)
        r.commit(self.hedge,'prepare',point=POINT,perp=q['initial'],spot=q['spot'],
                 t=HP-2300,rates=[],veto=None)

    def test_primary_disconnected_mirror_keeps_verified_exit(self):
        self.primary()
        self.pm.rename(self.root/'offline')
        with patch.object(paper,'now',return_value=T+60000), \
             patch.object(paper.market,'snapshots',return_value=book(T+60000)):
            engine=atlas.before_step(self.db,object())
            self.assertIsInstance(engine,atlas.ProtectiveFeed)
            self.assertEqual(engine.step(self.db)['gross'],0.)
        state=journal.read(self.db)
        self.assertIn('Recovery copy unavailable',state['error'])
        self.assertEqual(state['covered'],0)
        self.assertFalse(self.pm.exists())
        (self.root/'offline').rename(self.pm)
        feed=object()
        self.assertIs(atlas.before_step(self.db,feed),feed)
        self.assertEqual(c.drill(self.pm,'primary')['fills'],4)

    def test_hedge_missing_mirror_does_not_strand_first_leg(self):
        self.prepare()
        self.assertTrue(c.drill(self.hm,'hedge')['pending_stage'])
        self.hm.rename(self.root/'offline')
        with self.assertRaisesRegex(RuntimeError,'saved locally'):
            f.run(self.h.parent,'halt')
        self.assertTrue(c.stopped('hedge'))
        def only_spot(symbol):
            if symbol==f.PERP:
                raise TimeoutError
            return books(HP+60000)['spot']
        with patch.object(r,'now',return_value=HP+60000),patch.object(r,'read',side_effect=only_spot):
            with self.assertRaises(TimeoutError):
                f.run(self.h.parent,'observe')
        self.assertTrue(all(x['long']==x['short']==0 for x in f.last(self.hedge)[0]['books'].values()))
        self.assertFalse(self.hm.exists())
        (self.root/'offline').rename(self.hm)
        self.assertIsNone(c.before_cycle(self.hedge,'hedge'))
        self.assertFalse(c.drill(self.hm,'hedge')['pending_stage'])
        self.assertEqual(f.replay(self.hedge)['head'],c.check(self.h,self.hm,'hedge')['hash'])

    def test_primary_stop_survives_failed_copy_and_pre_stop_restore(self):
        self.primary()
        with patch.object(c,'_copy_primary',side_effect=sqlite3.OperationalError('disk full')):
            with self.assertRaisesRegex(RuntimeError,'saved locally'):
                atlas.control(self.p.parent,False)
        self.assertTrue(c.stopped('primary'))
        # Replace the TEMPORARY primary state with the last pre-stop prefix.
        with closing(c.existing(self.pm)) as db:
            db.backup(self.db)
        self.assertFalse(journal.read(self.db)['a']['halt'])
        atlas.before_step(self.db,object())
        self.assertEqual(journal.read(self.db)['a']['halt'],'operator halt')
        self.assertEqual(c.check(self.p,self.pm,'primary')['pending'],0)

    def test_hedge_stop_survives_failed_copy_and_pre_stop_restore(self):
        self.prepare()
        with patch.object(c,'_copy_hedge',side_effect=sqlite3.OperationalError('disk full')):
            with self.assertRaisesRegex(RuntimeError,'saved locally'):
                f.run(self.h.parent,'halt')
        with closing(c.existing(self.hm)) as db:
            db.backup(self.hedge)
        self.assertFalse(f.last(self.hedge)[0].get('operator'))
        with patch.object(f,'tick') as tick:
            f.run(self.h.parent,'observe')
            tick.assert_called_once()
        self.assertTrue(f.last(self.hedge)[0]['operator'])

    def test_clear_requires_flat_then_mirrored_release(self):
        self.enterContext(patch.object(atlas,'now',return_value=T+120000))
        self.primary()
        atlas.control(self.p.parent,False)
        with self.assertRaises(ValueError):
            atlas.control(self.p.parent,True)
        self.assertTrue(c.stopped('primary'))
        paper.apply(self.db,T+60000,proposal(T),book(T+60000),{},None,0)
        c.publish('primary')
        with patch.object(c,'_copy_primary',side_effect=sqlite3.OperationalError('outage')):
            with self.assertRaisesRegex(RuntimeError,'Resume canceled'):
                atlas.control(self.p.parent,True)
        self.assertTrue(c.stopped('primary'))
        self.assertTrue(journal.read(self.db)['a']['halt'])
        with self.assertRaises(ValueError):
            atlas.control(self.p.parent,True)
        paper.apply(self.db,T+120000,proposal(T),book(T+120000),{},None,0)
        atlas.control(self.p.parent,True)
        self.assertFalse(c.stopped('primary'))
        with closing(c.existing(self.pm)) as db:
            self.assertFalse(journal.read(db)['a']['halt'])
            paper_audit.audit(db)

    def test_resume_does_not_reset_a_missing_copy(self):
        self.primary()
        atlas.control(self.p.parent,False)
        self.pm.rename(self.root/'missing')
        with self.assertRaises(OSError):
            atlas.control(self.p.parent,True)
        self.assertTrue(c.stopped('primary'))
        self.assertFalse(self.pm.exists())

    def test_missing_active_databases_not_recreated(self):
        for db,path in ((self.db,self.p),(self.hedge,self.h)):
            db.close()
            path.rename(path.with_suffix('.away'))
        with self.assertRaises(ValueError):
            atlas.connect(self.p.parent)
        with self.assertRaises(ValueError):
            f.run(self.h.parent,'observe')
        with self.assertRaises(ValueError):
            atlas.control(self.p.parent,False)
        with self.assertRaises(ValueError):
            f.run(self.h.parent,'halt')
        self.assertTrue(c.stopped('primary') and c.stopped('hedge'))
        self.assertFalse(self.p.exists() or self.h.exists())

    def test_independent_marker_failure_still_records_halt_in_ledgers(self):
        self.primary()
        with patch.object(c,'set_stop',side_effect=OSError('fault')):
            with self.assertRaisesRegex(RuntimeError,'marker failed'):
                atlas.control(self.p.parent,False)
        self.assertEqual(journal.read(self.db)['a']['halt'],'operator halt')
        self.assertEqual(c.check(self.p,self.pm,'primary')['pending'],0)

    def test_retire_first_setup_ticket_on_crash_after_link(self):
        paper.apply(self.db,T,proposal(T),book(T),{},None,0)
        ticket=self.p.parent/'initial-ledger.json'
        c.seed(self.p,self.pm,'primary')
        self.assertNotEqual(ticket.read_bytes(),b'null')
        c.publish('primary')
        self.assertEqual(ticket.read_bytes(),b'null')
        self.pm.rename(self.root/'missing')
        with self.assertRaises(OSError):
            c.publish('primary')
        self.assertFalse(self.pm.exists())

    def test_local_anchor_rejects_rollback_even_with_mirror_missing(self):
        self.primary()
        earlier=self.root/'earlier'
        c._snapshot(self.p,earlier)
        paper.apply(self.db,T+60000,proposal(T),book(T+60000),{},None,0)
        c.publish('primary')
        self.pm.rename(self.root/'offline')
        with closing(c.existing(earlier)) as db:
            db.backup(self.db)
        with self.assertRaisesRegex(ValueError,'behind'):
            atlas.before_step(self.db,object())

    def test_marker_after_fills_aborts_exposure_and_all_event_writes(self):
        safety.guard_writer(self.db)
        fc=proposal(T,0)
        fc['Other']=dict(proposal(T,-.1)['Example'],name='Other')
        with self.assertRaisesRegex(sqlite3.IntegrityError,'forbids new paper exposure'):
            paper.apply(self.db,T,fc,book(T),{},None,0,fault=lambda:c.set_stop('primary'))
        self.assertEqual(journal.verify(self.db)['records'],0)
        self.assertTrue(c.stopped('primary'))
        self.assertFalse(self.db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger'").fetchone())

    def test_marker_allows_reduction_in_flight(self):
        safety.guard_writer(self.db)
        self.primary()
        snap=book(T+60000)
        for q in snap.values():
            q['funding']=.002
        paper.apply(self.db,T+60000,proposal(T),snap,{},None,0,fault=lambda:c.set_stop('primary'))
        self.assertTrue(safety.flat(journal.read(self.db)))
        atlas.before_step(self.db,object())
        self.assertTrue(journal.read(self.db)['a']['halt'])
        self.assertEqual(paper_audit.audit(self.db)['fills'],4)

    def test_marker_during_first_quote_blocks_hedge_entry(self):
        c.set_stop('hedge')
        self.prepare()
        s,h=f.last(self.hedge)
        self.assertTrue(all(not (a['long'] or a['short']) for a in s['books'].values()))
        self.assertEqual(f.replay(self.hedge)['head'],h)

    def test_marker_between_hedge_legs_prevents_short_and_allows_rescue(self):
        self.prepare()
        c.set_stop('hedge')
        state=r.commit(self.hedge,'complete',perp=books(HP)['later'],t=HP,veto=None)
        self.assertTrue(all(a['long']>0 and not a['short'] for a in state['books'].values()))
        with patch.object(r,'now',return_value=HP+60000), \
             patch.object(r,'read',return_value=books(HP+60000)['spot']):
            r.recover(self.hedge)
        s,h=f.last(self.hedge)
        self.assertTrue(all(a['long']==a['short']==0 for a in s['books'].values()))
        self.assertEqual(f.replay(self.hedge)['head'],h)

    def test_marker_clear_failure_rehalts_source_and_replica(self):
        self.primary()
        atlas.control(self.p.parent,False)
        paper.apply(self.db,T+60000,proposal(T),book(T+60000),{},None,0)
        with patch.object(atlas,'now',return_value=T+60000), \
                patch.object(c,'set_stop',side_effect=OSError('unwritable')):
            with self.assertRaisesRegex(RuntimeError,'Resume canceled'):
                atlas.control(self.p.parent,True)
        self.assertTrue(c.stopped('primary'))
        with closing(c.existing(self.pm)) as other:
            for db in (self.db,other):
                self.assertEqual(journal.read(db)['a']['halt'],'operator halt')
                paper_audit.audit(db)

    def test_alias_directory_uses_installed_checks(self):
        alias=self.root/'alias'
        alias.symlink_to(self.p.parent,target_is_directory=True)
        with closing(atlas.connect(alias)) as db:
            self.assertTrue(c.managed(db,'primary'))
        self.db.close()
        self.p.rename(self.root/'missing')
        with self.assertRaises(ValueError):
            atlas.connect(alias)
        self.assertFalse(self.p.exists())
