"""A primary marker can arrive after the hedge worker last checked paper SQL."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import continuity as c
import journal
import pair_forward as f
import pair_recovery as r
import paper
from tests.test_pair_forward import POINT,T,books
from tests.test_paper import book,proposal


class PrimaryStop(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(c,APP=root,RECOVERY=root/'recovery'))
        self.p,_=c.paths('primary')
        self.h,self.mirror=c.paths('hedge')
        self.enterContext(patch.multiple(f,APP=root,ROOT=root/'hedge-worker',MAIN=self.p))
        self.enterContext(patch.object(paper.market,'_info',side_effect=AssertionError('network')))
        for kind in ('primary','hedge'):
            c.paths(kind)[0].parent.mkdir()
            c.provision(kind)
        with closing(c.existing(self.p,write=True)) as db:
            paper.apply(db,T,proposal(T),book(T),{},None,T)
            self.assertTrue(c.after_commit(db,'primary'))
            self.assertFalse(journal.read(db)['a']['halt'])
        self.db=self.enterContext(closing(c.existing(self.h,write=True)))
        self.assertTrue(c.managed(self.db,'hedge'))
        self.veto=f.primary_veto(T)
        self.assertIsNone(self.veto)

    def prepare(self,t=T):
        q=books(t)
        return r.commit(self.db,'prepare',point=POINT,perp=q['initial'],spot=q['spot'],
                        rates=[],t=t-2300,veto=self.veto)

    def complete(self,t=T):
        return r.commit(self.db,'complete',perp=books(t)['later'],t=t,veto=self.veto)

    def assert_stop(self,phase):
        row=self.db.execute('SELECT payload FROM history ORDER BY id DESC LIMIT 1').fetchone()
        event=json.loads(row[0])
        self.assertEqual((event['phase'],event['veto']),(phase,'Primary stop marker'))
        self.assertFalse(c.stopped('hedge'))

    def assert_flat_replay(self,fills):
        with closing(c.existing(self.h)) as db:
            state,head=f.last(db)
            self.assertEqual(set(state['books']),set(f.NAMES))
            for a in state['books'].values():
                self.assertEqual((a['long'],a['short'],a['fills']),(0,0,fills))
                self.assertEqual(a['halt'],'Primary stop marker')
            self.assertEqual(f.replay(db)['head'],head)
        self.assertEqual(c.check(self.h,self.mirror,'hedge')['hash'],head)
        with closing(c.existing(self.mirror)) as db:
            self.assertEqual(f.replay(db)['head'],head)

    def test_stop_after_healthy_read_blocks_first_leg_and_survives_clear(self):
        c.set_stop('primary')
        self.prepare()
        self.assert_stop('prepare')
        c.set_stop('primary',False)
        self.complete()
        self.prepare(T+60000)
        self.complete(T+60000)
        self.assert_flat_replay(0)

    def test_stop_between_legs_prevents_short_and_allows_spot_rescue(self):
        self.prepare()
        c.set_stop('primary')
        state=self.complete()
        self.assert_stop('complete')
        for a in state['books'].values():
            self.assertEqual((a['long'],a['short'],a['fills']),(1700,0,1))
        with patch.object(r,'now',return_value=T+60000), \
             patch.object(r,'read',return_value=books(T+60000)['spot']) as fetch:
            r.recover(self.db)
            fetch.assert_called_once_with(f.SPOT)
        self.assert_flat_replay(2)

    def test_clear_permits_entry_then_stop_closes_existing_pair(self):
        c.set_stop('primary',False)
        self.prepare()
        for a in self.complete()['books'].values():
            self.assertEqual((a['long'],a['short'],a['fills']),(1700,1700,2))
        c.set_stop('primary')
        self.prepare(T+60000)
        self.assert_stop('prepare')
        self.complete(T+60000)
        self.assert_flat_replay(4)

    def test_malformed_marker_cannot_authorize_entry(self):
        (self.p.parent/'operator-stop').write_bytes(b'clear\n')
        self.prepare()
        self.assert_stop('prepare')
        self.complete()
        self.assert_flat_replay(0)
