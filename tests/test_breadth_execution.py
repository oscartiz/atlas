"""Checks on the execution evidence without a public feed or held-out data."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

import breadth as b
import breadth_depth
import breadth_execution as ex
import breadth_score as study
from history import BAR, HOUR, digest


def trade(name, usd, t, *, entry=True):
    return dict(kind='fill',t=t,coin=name,qty=-10. if entry else 10.,ref=usd/10,
                reason='Weekly allocation' if entry else 'Weekly reduction')


def levels(t):
    return dict(t=t,decimals=0,mark=1.,oracle=1.,oi=200.,volume=4e7,funding=.00001,
                bids=[[.9999,10000.]],asks=[[1.0001,10000.]])


def pair():
    return {k:dict(received=t+100,books={c:levels(t) for c in ('TRX','SEI')})
            for k,t in [('first',100000),('next',103000)]}


class Execution(TestCase):
    def setUp(self):
        self.probe=breadth_depth.monitor().probe

    def test_size_and_depth_must_work_together_per_snapshot(self):
        trace=[trade('TRX',35,1),trade('SEI',75,1),trade('TRX',20,2,entry=False),trade('SEI',120,3)]
        snaps=[pair(),pair()]
        snaps[1]['next']['books']['SEI']['bids'][0][1]=60.
        snaps[0]['first']['books']['TRX']['asks'][0][1]=5.
        r=ex.capacity(trace,snaps,self.probe)
        self.assertEqual((r['weeks'],r['baskets'],r['whole'],r['never']),(2,4,1,1))
        self.assertEqual((r['attempts'],r['passed']),(6,3))
        self.assertEqual(r['reasons']['insufficient depth'],3)
        self.assertEqual(r['history'][1]['amounts'],dict(SEI=120.))

    def test_direction_delay_and_allowance_are_binding(self):
        item=pair()
        after=item['next']['books']['TRX']
        after.update(mark=1.002,bids=[[1.0019,300.]],asks=[[1.0021,300.]])
        result=ex.capacity([trade('TRX',150,1)],[item],self.probe)
        self.assertEqual(result['reasons'],{'over 10 bp':1})
        self.assertEqual(result['whole'],0)
        after['t']=50000
        self.assertEqual(ex.capacity([trade('TRX',150,1)],[item],self.probe)['reasons'],
                         {'stale or divergent':1})

    def test_unknown_or_unexpected_increases_are_rejected(self):
        x=trade('TRX',30,1)
        for trace in ([x,x],[dict(x,qty=10.)],[dict(x,coin='BTC')]):
            with self.assertRaises(ValueError):
                ex.capacity(trace,[pair()],self.probe)

    def test_payout_sign_and_prior_bar_assignment(self):
        data={'BTC':[dict(t=0)],'TRX':[dict(t=0,c=100.,l=95.,h=110.),dict(t=BAR,c=150.,l=130.,h=200.)]}
        first=dict(kind='funding',coin='TRX',t=BAR,qty=-2.,proxy=100.,rate=.001,usd=.2)
        second=dict(first,t=BAR+HOUR,rate=-.001,proxy=150.,usd=-.3)
        trace=[trade('TRX',100,0),first,second]
        row=dict(net=.0002,funding=-.1,audit=dict(settlements=2))
        r=ex.price_sensitivity(data,trace,row)
        self.assertAlmostEqual(r['adverse_net'],2+.1+.19-.4)
        self.assertAlmostEqual(r['favorable_net'],2+.1+.22-.26)
        self.assertAlmostEqual(r['additional_cost_to_zero_bp'],200.)
        first['proxy']=150.
        with self.assertRaisesRegex(ValueError,'proxy'):
            ex.price_sensitivity(data,trace,row)

    def test_no_hidden_order_if_every_week_is_flat(self):
        r=ex.capacity([trade('SEI',120,100,entry=False)],[pair()],self.probe)
        self.assertEqual((r['baskets'],r['attempts'],r['weeks']),(0,0,0))

    def test_forecast_counts_are_independent_of_pass_criteria(self):
        raw,coverage = {},dict(assets={},complete=True,valid=True,payload='sample',plan='fixed',conflicts=[])
        counts=dict(weeks=1,liquid=1)
        verdict=dict(checks={'data':True,'inference':False},passes_screen=False)
        rows={'Base':{b.NAME:{}}}
        with patch.object(study,'markets',return_value={}),\
             patch.object(study,'run_paths',return_value=({0:{}},counts,rows,{})),\
             patch.object(study,'omissions',return_value={}),\
             patch.object(study,'assess',return_value=deepcopy(verdict)),\
             patch.object(study,'timing',return_value=[]):
            payload,trace=study.evaluate(raw,coverage)
        self.assertEqual(payload['forecast_audit'],counts)
        self.assertEqual(payload['checks'],verdict['checks'])
        self.assertEqual(payload['decisions'],digest(trace))
        self.assertFalse(payload['passes_screen'])

