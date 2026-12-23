"""Prospective windows use entirely synthetic data. No production database handles."""
import json
import sqlite3
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cohort
import journal
from history import DAY, HOUR, canonical, digest
from model import BENCH

T = 21000*DAY


class Matched(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = journal.connect(self.root)
        self.lock = patch('cohort.LOCK',self.root/'plan.json')
        self.lock.start()
        with patch('cohort.now',return_value=T-3600000):
            cohort.lock()
        self.p = cohort.protocol()

    def tearDown(self):
        self.db.close()
        self.lock.stop()
        self.tmp.cleanup()

    def put(self,t,kind,x,c=''):
        self.db.execute('INSERT INTO ledger(t,kind,coin,message,body,prev,hash) VALUES(?,?,?,?,?,?,?)',
            (t,kind,c,'fixture',canonical(x),'x',digest([t,kind,c,x])))

    def make(self,days=90,bad_day=None,missing=None,late=None,halt=None):
        names = self.p['models']+self.p['controls']
        for d in range(days+1):
            net = {name:(.0004*d if name!=self.p['primary'] else .004*d)+(.0001*(d%2))
                   for name in names}
            if missing==d:
                del net[cohort.LONG]
            self.put(T+d*DAY-(240000 if late==d else 60000),'mark',dict(policy=self.p['code'],
                shadow_net=net,covered=d*DAY-(HOUR if bad_day is not None and d>=bad_day else 0),
                halted=[halt] if halt and d==10 else []))
            if d:
                # Twenty or more completed episodes in a fully observed paper path.
                self.put(T+(d-1)*DAY+HOUR,'fill',dict(qty=1,realized=0.,fee=.1,slippage=.1),'BTC')
                self.put(T+(d-1)*DAY+2*HOUR,'fill',dict(qty=-1,realized=4.,fee=.1,slippage=.1),'BTC')
        self.db.commit()

    def test_frozen_definition(self):
        with self.assertRaises(FileExistsError):
            cohort.lock()
        altered = dict(self.p,horizon=1)
        cohort.LOCK.write_text(canonical(altered))
        with self.assertRaises(ValueError):
            cohort.protocol()

    def test_no_score_before_start(self):
        s=cohort.measure(self.db,self.p,T-1)
        self.assertEqual(s['phase'],'scheduled')
        self.assertEqual(s['rows'],[])

    def test_interim_never_qualifies(self):
        self.make(30)
        result=cohort.measure(self.db,self.p,T+30*DAY)
        self.assertEqual(result['days'],30)
        self.assertTrue(all(not r['eligible'] for r in result['rows']))
        self.assertEqual(result['phase'],'observing')

    def test_before_and_after_data_cannot_be_selected(self):
        self.make(31)
        before = cohort.measure(self.db,self.p,T+30*DAY)
        self.put(T+30*DAY+1,'control',{})
        self.assertEqual(before,cohort.measure(self.db,self.p,T+30*DAY))
        self.assertEqual(cohort.measure(self.db,self.p,T+31*DAY)['phase'],'invalid')

    def test_late_member_invalidates_everyone(self):
        self.make(30,missing=10)
        self.assertEqual(cohort.measure(self.db,self.p,T+30*DAY)['phase'],'invalid')

    def test_no_dropping_missing_days(self):
        self.make(30,bad_day=6)
        result=cohort.measure(self.db,self.p,T+30*DAY)
        self.assertEqual(result['phase'],'invalid')
        self.assertEqual(result['days'],29)
        self.assertEqual(result['rows'],[])

    def test_no_stale_closes(self):
        self.make(15,late=14)
        self.assertEqual(cohort.measure(self.db,self.p,T+15*DAY)['phase'],'invalid')

    def test_final_is_review_only_and_charges_costs(self):
        self.make(90)
        result=cohort.measure(self.db,self.p,T+90*DAY)
        self.assertEqual(result['phase'],'complete')
        self.assertEqual(result['days'],90)
        winner=next(x for x in result['rows'] if x['name']==self.p['primary'])
        self.assertTrue(winner['eligible'],winner['failures'])
        self.assertEqual(winner['trades'],90)
        self.assertAlmostEqual(winner['expectancy'],3.8)
        self.assertAlmostEqual(winner['stress'],winner['net']-36/10000)
        self.assertFalse(result['approved_for_trading'])
        self.assertTrue(all(not r['eligible'] for r in result['rows'] if r!=winner))

    def test_boundary_inventory_and_delayed_funding(self):
        def fill(t,qty):
            return (t,1,dict(qty=qty,fee=.1,slippage=.1,realized=5. if qty<0 else 0.))
        events = [fill(T-1,1),fill(T+1,-1),fill(T+3,1),fill(T+6,-1),
                  fill(T+7,1),fill(T+9,-1),(T+5,0,dict(usd=-1.))]
        closed,cost=cohort.episodes(events,T,T+9)
        self.assertEqual(len(closed),1)
        self.assertAlmostEqual(closed[0],3.8)
        self.assertAlmostEqual(cost,.8)

    def test_mismatched_code_blocks_evaluation(self):
        with patch('cohort.fingerprint',return_value='changed'):
            self.assertEqual(cohort.measure(self.db,self.p,T)['phase'],'invalid')

    def test_report_integrity_and_midnight_rollover(self):
        self.make(31)
        self.assertEqual(cohort.display(self.db,T)['phase'],'invalid')
        cohort.cache(self.db,self.root,T+30*DAY)
        frozen = (self.root/'review-30.json').read_bytes()
        self.assertEqual(cohort.display(self.db,T+30*DAY)['days'],30)
        self.assertEqual(cohort.display(self.db,T+31*DAY)['phase'],'invalid')
        cohort.cache(self.db,self.root,T+31*DAY)
        self.assertEqual(frozen,(self.root/'review-30.json').read_bytes())
        file=self.root/'matched.json'
        file.write_text(canonical(dict(json.loads(file.read_text()),days=1000)))
        self.assertEqual(cohort.display(self.db,T+31*DAY)['phase'],'invalid')

    def test_full_midnight_and_one_matched_day(self):
        from tests.test_paper import proposal,book
        from history import COINS
        import paper,atlas
        for i in range(721):
            t=T-60000+i*120000
            fc={}
            for name in [self.p['primary'],*self.p['controls'],*self.p['models']]:
                base=proposal(t,.15)['Example']
                fc[name]=dict(base,name=name)
            hour=t//HOUR*HOUR
            rates={c:{hour:.0000125} for c in COINS}
            paper.apply(self.db,t,fc,book(t),rates,None,0)
        audit=journal.verify(self.db)
        self.assertEqual(audit['accounts_verified'],10)
        with patch('atlas.now',return_value=T+DAY+5000):
            atlas.archive(self.db,paper.evidence(),self.root)
            screen=atlas.status(self.db,paper.evidence())['cohort']
        self.assertEqual(screen['phase'],'observing',screen)
        self.assertEqual(screen['days'],1)
        self.assertEqual(len(screen['rows']),10)
        self.assertTrue(all(row['net']<0 for row in screen['rows']))
        self.assertTrue(all(row['trades']==0 for row in screen['rows']))

    def test_broken_model_and_control_halt(self):
        self.make(90,halt=cohort.LONG)
        denied=cohort.measure(self.db,self.p,T+90*DAY)
        self.assertFalse(any(row['eligible'] for row in denied['rows']))
        self.assertIn('Control interrupted',denied['rows'][0]['failures'])
