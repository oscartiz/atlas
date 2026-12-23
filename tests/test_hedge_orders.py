"""Behavioral differences between the two recorded HYPE execution engines."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import pair_forward as core
import pair_recovery as r
from tests.test_pair_forward import T, POINT, books


class HedgeOrders(TestCase):
    def setUp(self):
        folder=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(core.connect(folder)))

    def run_tick(self,t,point,price,engine,*,veto=None,bids=None):
        q=books(t,price)
        if bids is not None:
            q['spot']['bids'][0][1]=bids
        for event in (dict(phase='prepare',t=t-2300,point=point,spot=q['spot'],
                           perp=q['initial'],rates=[],veto=veto),
                      dict(phase='complete',t=t,perp=q['later'],veto=veto)):
            with self.db:
                state,h=core.last(self.db)
                logged=r.process(state,dict(event,engine=engine))
                core.append(self.db,h,state,logged)
        self.assertEqual(core.replay(self.db)['head'],core.last(self.db)[1])
        return state['books']

    def test_hold_is_not_permission_to_add(self):
        initial=self.run_tick(T,POINT,100,r.PREVIOUS)
        name=core.strategy.MODEL
        start=initial[name]['long']
        # A lower price makes a top-up large enough to pass the rebalance band.
        for j,reason in enumerate((dict(edge=.003175),dict(vol=.11),
                                   dict(trailing7=0.),dict(rate1=-.0003)),1):
            new=self.run_tick(T+j*60000,dict(POINT,id=str(j),**reason),70,r.ENGINE)
            self.assertEqual((new[name]['long'],new[name]['short']),(start,start))
            self.assertEqual(new[name]['reason'],'Increase failed entry checks')
            self.assertGreater(new[core.strategy.ALWAYS]['long'],start)
        approved=self.run_tick(T+300000,dict(POINT,id='ok'),70,r.ENGINE)
        self.assertGreater(approved[name]['long'],start)
        self.assertEqual(approved[name]['long'],approved[name]['short'])

    def test_earlier_recorded_increase_replays_exactly(self):
        name=core.strategy.MODEL
        before=self.run_tick(T,POINT,100,r.PREVIOUS)
        after=self.run_tick(T+60000,dict(POINT,id='b',edge=.003175),70,r.PREVIOUS)
        self.assertGreater(after[name]['long'],before[name]['long'])
        self.assertEqual(core.replay(self.db)['records'],4)

    def test_no_credit_for_exit_smaller_than_spot_minimum(self):
        self.run_tick(T,POINT,100,r.PREVIOUS)
        delayed=self.run_tick(T+60000,POINT,100,r.ENGINE,veto='Primary halt',bids=.09)
        for a in delayed.values():
            self.assertEqual((a['long'],a['short'],a['fills']),(1700,1700,2))
            self.assertTrue(a['halt'])
        closed=self.run_tick(T+120000,POINT,100,r.ENGINE)
        for a in closed.values():
            self.assertEqual((a['long'],a['short'],a['fills']),(0,0,4))

    def test_partial_close_leaves_sellable_remainder(self):
        self.run_tick(T,POINT,100,r.ENGINE)
        partial=self.run_tick(T+60000,POINT,100,r.ENGINE,veto='Primary halt',bids=16.97)
        for a in partial.values():
            self.assertEqual((a['long'],a['short']),(11,11))
        closed=self.run_tick(T+120000,POINT,100,r.ENGINE)
        self.assertTrue(all(a['long']==a['short']==0 for a in closed.values()))

    def test_trims_and_minimum_executable_remainders(self):
        self.assertEqual(r.spot_reduction(1100,1,1200,100.),11)
        self.assertEqual(r.spot_reduction(1100,1,10,100.),0)
        self.assertEqual(r.spot_reduction(20,12,20,100.),20)
        self.assertEqual(r.spot_reduction(20,12,15,100.),0)
        self.assertEqual(r.spot_reduction(7,7,7,100.),0)
        for price in (24,53,100,250):
            for held in range(1,115):
                for room in (0,1,held//2,max(0,held-1),held+10):
                    size=r.spot_reduction(held,held,room,price)
                    self.assertTrue(0<=size<=min(room,held))
                    if size:
                        self.assertGreaterEqual(size/r.LOT*price*.9988,10)
                        if size<held:
                            self.assertGreaterEqual((held-size)/r.LOT*price*.9988,10)

    def test_unrecognized_engine_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'unrecognized'):
            r.process(core.blank(),dict(engine='unknown',phase='prepare'))
