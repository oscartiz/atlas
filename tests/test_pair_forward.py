import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from history import HOUR,DAY,BAR
import pair_forward as f
import pair_depth as depth

T = 21000*DAY+BAR+60000
POINT=dict(asof=T//DAY*DAY,edge=.02,liquidity=1e8,rate1=.0005,trailing7=.001,
           vol=.03,basis=0.,missing=0,id='a')


def books(t, price=100.,late=None):
    def make(coin,mid,ts):
        return dict(asset=coin,t=ts,bids=[[mid*.9999,100]],asks=[[mid*1.0001,100]])
    return dict(initial=make(f.PERP,price,t-3500),spot=make(f.SPOT,price,t-2800),
                later=make(f.PERP,late or price,t-100))


class Hedge(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db=f.connect(self.root)
        self.addCleanup(self.db.close)

    def tick(self,t=T,quotes=None,rates=None,stop=None):
        with self.db:
            s,h=f.last(self.db)
            payload=f.cycle(s,POINT,quotes or books(t),rates or {},t,stop)
            f.append(self.db,h,s,payload)
        return s['books'][f.strategy.MODEL]

    def test_open_and_restart(self):
        a=self.tick()
        self.assertEqual(a['fills'],2)
        self.assertEqual(a['long'],a['short'])
        self.assertLess(a['equity'],10000)
        self.db.close()
        self.db=f.connect(self.root)
        self.addCleanup(self.db.close)
        self.assertEqual(self.tick(T+60000)['fills'],2)
        self.assertEqual(f.replay(self.db)['records'],2)

    def test_second_leg_failure_carries_real_exposure_until_unwind(self):
        a=self.tick(quotes=books(T,late=98.))
        self.assertEqual(a['fills'],1)
        self.assertEqual(a['short'],0)
        self.assertGreater(a['unhedged'],0)
        self.assertTrue(a['halt'])
        self.assertEqual(a['orphan_since'],T)
        a=self.tick(T+60000,books(T+60000,price=96.))
        self.assertEqual(a['unhedged'],0)
        self.assertEqual(a['long'],0)
        self.assertLess(a['equity'],9940.)
        self.assertEqual(self.tick(T+120000)['fills'],2)
        f.replay(self.db)

    def test_missing_rates_save_inventory_and_exit(self):
        a=self.tick()
        self.assertEqual(self.tick(T+HOUR)['long'],0)
        rates={T//HOUR*HOUR+HOUR:.001}
        after=self.tick(T+HOUR+60000,rates=rates)
        self.assertAlmostEqual(after['funding'],a['short']/100*100*.001)
        self.assertEqual(self.tick(T+HOUR+120000,rates=rates)['funding'],after['funding'])
        f.replay(self.db)

    def test_stop_while_held(self):
        self.tick()
        a=self.tick(T+60000,stop='Primary halt')
        self.assertEqual(a['fills'],4)
        self.assertEqual(a['long']+a['short'],0)
        self.assertEqual(self.tick(T+120000)['long'],0)
        f.replay(self.db)

    def test_buffer_reduces_before_limit(self):
        a=self.tick()
        b=self.tick(T+60000,books(T+60000,price=120.))
        self.assertLess(b['long'],a['long'])
        self.assertEqual(b['long'],b['short'])
        self.assertLess(b['gross'],4000)
        f.replay(self.db)

    def test_low_depth_no_first_leg(self):
        q=books(T)
        q['initial']['bids'][0][1]=.01
        self.assertEqual(self.tick(quotes=q)['fills'],0)
        self.assertEqual(self.tick(T+60000)['fills'],2)

    def test_expired_model_must_not_trade(self):
        p=self.tick(T+DAY)
        self.assertEqual(p['fills'],0)
        self.assertTrue(p['halt'])

    def test_corruption_blocks_restart(self):
        self.tick()
        with self.db:
            self.db.execute("UPDATE history SET state='{}'")
        with self.assertRaises(ValueError):
            f.last(self.db)
        with self.assertRaises(ValueError):
            f.replay(self.db)

    def test_public_orderbook_cost_math(self):
        row=depth.measure(books(T))
        self.assertTrue(row['usable'])
        self.assertAlmostEqual(row['immediate_bps'],27)
        self.assertFalse(depth.measure(books(T,late=98.))['usable'])

    def test_main_state_unavailable_vetoes_entries(self):
        with patch.object(f,'MAIN',self.root/'absent'):
            self.assertEqual(f.primary_veto(T),'Primary unavailable')

    def test_display_isolated_and_fails_closed(self):
        import hedge_view
        self.tick()
        path=self.root/'lab.sqlite3'
        out=hedge_view.read(path,T+5000)
        self.assertIsNone(out['error'])
        self.assertEqual(len(out['rows']),3)
        self.assertTrue(all(x['spot']==-x['perp'] for x in out['rows']))
        self.assertTrue(hedge_view.read(path,T+200000)['error'])
        with self.db:
            self.db.execute("UPDATE history SET state='{}'")
        self.assertFalse(hedge_view.read(path,T+5000)['rows'])
