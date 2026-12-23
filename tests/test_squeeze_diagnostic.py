"""The retrospective forecast diagnostics cannot change the original trading sample."""
from copy import deepcopy
from decimal import Decimal
import json
from unittest import TestCase

from history import DAY, load
import squeeze_data as d
import squeeze_diagnostic as q
import squeeze_view as v


class Diagnostics(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw=load(d.WIRE)['candles']
        cls.signals=load(d.EVENTS)['signals']
        cls.result=json.loads(q.OUT.read_text())

    def test_summary_cannot_add_baskets(self):
        doc=q.diagnostic()
        self.assertEqual(doc,self.result)
        self.assertFalse(doc['paper_hours'] or doc['registered_forecasts'] or doc['approved_for_trading'])
        self.assertEqual(doc['histogram'],{'1':18,'2':18,'3':16})
        self.assertEqual(len(doc['predictions']),408)
        self.assertEqual(doc['closest'],27)
        self.assertAlmostEqual(doc['weeks'][27]['gap'],18364.262017143,places=6)
        self.assertEqual(sum(r['liquid'] for r in doc['predictions']),100)

    def test_corrupted_liquidity_or_price_window(self):
        damaged=deepcopy(self.signals)
        damaged[1]['eligible']=[]
        with self.assertRaises(ValueError):
            q.diagnose(self.raw,damaged)
        bars=self.raw['TAO']
        single={**self.raw,'TAO':bars.copy()}
        pos=d.FIRST*6+1
        single['TAO'][pos]={**bars[pos],'t':bars[pos]['t']+1}
        with self.assertRaises(ValueError):
            q.diagnose(single,self.signals)

    def test_no_policy_change_allowed(self):
        damaged=deepcopy(self.signals)
        damaged[12]['policies']['Squeeze filter']={'TAO':-.03}
        with self.assertRaises(ValueError):
            q.diagnose(self.raw,damaged)

    def test_brier_roundtrip_independent(self):
        rows=self.result['predictions']
        self.assertEqual(max(r['cutoff'] for r in rows),d.END-14*DAY)
        for label,pool in [('all',rows),('liquid',[r for r in rows if r['liquid']])]:
            x=self.result[label]
            self.assertEqual(len(pool),x['n'])
            self.assertEqual(x['high']['n']+x['low']['n'],len(pool))
            self.assertEqual(sum(r['up'] for r in pool),x['rallies'])
            for source,target in [('p','loss'),('base','reference')]:
                brier=sum((Decimal(str(r[source]))-r['up'])**2 for r in pool)/len(pool)
                self.assertAlmostEqual(float(brier),x[target],places=13)

    def test_view_reports_actual_zero_trade_disposition(self):
        view,_=json.JSONDecoder().raw_decode(v.PAGE.read_text().split('const study=',1)[1])
        self.assertEqual(view,v.payload())
        self.assertEqual(sum(view['checks'].values()),2)
        self.assertFalse(view['approved_for_trading'])
        self.assertTrue(all(w['count']<4 for w in view['weeks']))
        self.assertEqual(view['weeks'][-1]['moves'],{})
        self.assertTrue(all(len(w['moves'])==8 for w in view['weeks'][:-1]))
