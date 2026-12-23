"""Published-rate diagnostics keep the eligibility failure separate from cash effects."""
from decimal import Decimal
from unittest import TestCase
import breadth_funding as f
from history import DAY, HOUR


class Funding(TestCase):
    def test_daily_sums_do_not_repair_a_large_hour(self):
        t=20_000*DAY
        wire=[dict(coin='BANANA',time=t+i*HOUR+77,
                   fundingRate='-.0101' if i==2 else '.0001') for i in range(24)]
        daily=dict(query=dict(coin='BANANA'), rows=[dict(date=f.date(t),funding_rate=-.0078,n_events=24)])
        report=f.reconcile(wire,daily)
        self.assertEqual(report['matched'],1)
        self.assertEqual(report['exceptions'][0]['exceptions'],1)
        self.assertEqual(f.reconcile(wire[1:],daily)['full_days'],0)
        daily['rows'][0]['n_events']=23
        self.assertEqual(f.reconcile(wire,daily)['matched'],0)

    def test_exposure_depends_on_time_underlying_and_inventory(self):
        e=dict(kind='funding',coin='BANANA',rate=-.005,usd=-.5,proxy=5.,qty=-20.,t=HOUR)
        trade=[e,dict(e,coin='A'),dict(e,t=2*HOUR)]
        for qty in [-20.,20.]:
            e['qty']=qty
            e['usd']=qty*.025
            result=f.positions(trade,{('BANANA',HOUR):Decimal('-.012')})
            self.assertAlmostEqual(result['delta_usd'],qty*.035)
            self.assertEqual(len(result['held']),1)
        e['rate']=0.
        with self.assertRaises(ValueError):
            f.positions(trade,{('BANANA',HOUR):Decimal('-.012')})

    def test_rank_change_and_tie_are_distinct(self):
        t=8*DAY
        names=list('ABCD')
        data={c:{t-h*HOUR:Decimal('0') for h in range(168)} for c in names}
        for c,value in zip(names,['-.008','-.004','0','.001'],strict=True):
            data[c][t]=Decimal(value)
        self.assertEqual(f.ranking(t,names,data,'signed'),f.ranking(t,names,data,'reported'))
        self.assertEqual(f.ranking(t,names,data,'zero'),{})
        self.assertEqual(f.ranking(t,names,data,'opposite')['A'],-.03)
        self.assertEqual(f.ranking(t,names[1:],data,'opposite'),{})
