import unittest
from math import nan, inf
import risk
from history import DAY


class Guard(unittest.TestCase):
    def setUp(self):
        self.a = risk.account()
        self.m = {'BTC':100., 'ETH':40.}
        self.s = dict(bids=[[99.99, 1],[99.70, 2]], asks=[[100.01, 2],[100.05,3],[101.,6]], mark=100, decimals=4,t=1000)

    def test_realized_fees_funding_flip(self):
        a = self.a
        risk.post_fill(a,'BTC',2,100,100)
        risk.post_fill(a,'BTC',2,110,110)
        self.assertEqual(a['pos']['BTC']['entry'],105)
        risk.settle(a,'BTC',.001,100)
        self.assertAlmostEqual(a['funding'],-.4)
        risk.post_fill(a,'BTC',-1,95,96)
        self.assertEqual(a['realized'],-10)
        risk.post_fill(a,'BTC',-4,108,108)
        self.assertEqual(a['pos']['BTC'],dict(entry=108,qty=-1))
        self.assertEqual(a['realized'],-1)
        self.assertEqual(a['slippage'],1)
        risk.settle(a,'BTC',.001,100)
        self.assertAlmostEqual(risk.portfolio(a,self.m)['equity'],10000+8-1-.3-947*risk.FEE)

    def test_drawdown_sticky_and_daily_reset(self):
        a = self.a
        risk.monitor(a,0,self.m)
        a['cash']=9799
        self.assertEqual(risk.monitor(a,1,self.m),'daily loss limit')
        self.assertFalse(risk.monitor(a,DAY,self.m))
        a['cash']=9000
        self.assertTrue(risk.monitor(a,DAY+1,self.m))
        a['cash']=9999
        self.assertTrue(risk.monitor(a,2*DAY,self.m))
        self.assertEqual(risk.clip(a,self.m,'BTC',2000,5),0)

    def test_risk_caps_and_reductions(self):
        a = self.a
        for c in self.m:
            order = risk.clip(a,self.m,c,1e9,5)
            self.assertLessEqual(order*self.m[c],risk.LIMITS.max_order)
            risk.post_fill(a,c,order,self.m[c],self.m[c])
        self.assertLessEqual(risk.portfolio(a,self.m)['gross'],4600)
        a['halt']='halt'
        q = risk.clip(a,self.m,'BTC',1e9,5)
        self.assertEqual(q,-a['pos']['BTC']['qty'])
        risk.verify_fill(a,self.m,'BTC',(q,100,100),True)
        with self.assertRaises(ValueError):
            risk.verify_fill(a,self.m,'BTC',(.1,100,100),True)

    def test_partial_ioc_and_freshness(self):
        self.assertEqual(risk.sweep(self.s,1500,8)[0],5)
        self.assertEqual(risk.sweep(self.s,1500,-5)[0],-1)
        with self.assertRaises(ValueError):
            risk.sweep(self.s,40000,1)
        for bad in (nan,inf):
            with self.assertRaises(ValueError):
                risk.clip(self.a,self.m,'ETH',bad,3)
            with self.assertRaises(ValueError):
                risk.post_fill(self.a,'ETH',1,bad,100)
