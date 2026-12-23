"""Forecast outcomes cannot alter weekly decisions or the registered score."""
import json
from unittest import TestCase
from unittest.mock import patch

from history import BAR,DAY
from basket_data import ASSETS,START
import basket_diagnostics as d
import basket_study as study
from basket_model import NAME
from tests.test_basket_study import bars,FRACTIONS,point,sim


class Outcomes(TestCase):
    def test_known_ranking_and_spread(self):
        x=bars(8)
        eligible=list(ASSETS[:4])
        scores=dict(zip(eligible,[.04,.02,-.02,-.04]))
        f=dict(point(0,FRACTIONS),day=0,scores=scores,eligible=eligible,
               reason='Test',support=6,spread=.06)
        e=dict(t=START+BAR,id=f['id'],weights=FRACTIONS,veto=False)
        for c,s in scores.items():
            x[c][43]['o']=100*(1+s)
        row=d.weeks(x,[f],[e])[0]
        self.assertAlmostEqual(row['information_coefficient'],1)
        self.assertAlmostEqual(row['raw_spread'],.06)
        stats=d.forecast_stats([row])
        self.assertEqual(stats['high_agreement']['above_cost'],1)
        self.assertEqual(stats['low_agreement']['n'],0)
        self.assertIsNone(stats['low_agreement']['mean'])

    def test_no_synthetic_outcome_for_truncated_tail(self):
        last=(d.END-START)//DAY-7
        f=dict(point(last,FRACTIONS),day=last,scores=FRACTIONS,eligible=list(FRACTIONS),
               reason='Test',support=7,spread=.3)
        e=dict(t=START+last*DAY+BAR,id=f['id'],weights=FRACTIONS,veto=True)
        row=d.weeks({},[f],[e])[0]
        self.assertFalse(row['active'])
        self.assertIsNone(row['outcomes'])
        self.assertIsNone(row['raw_spread'])
        with self.assertRaisesRegex(ValueError,'reference'):
            d.weeks({},[f],[dict(e,id='forged')])

    def test_cost_breakdown_conserves_cash(self):
        x=bars(1)
        x[ASSETS[0]][3]['rates'][1]=.001
        s,tr=sim.simulate(x,{0:point(0,FRACTIONS)},NAME,0,1)
        rows,by_symbol=d.attribution(tr,s)
        self.assertEqual(len(rows),4)
        self.assertEqual(len(by_symbol),4)
        self.assertAlmostEqual(sum(r['net'] for r in rows),s['net']*10000)
        with self.assertRaisesRegex(ValueError,'reconcile'):
            d.attribution(tr,dict(s,slippage=10000))
        next(e for e in tr if e['kind']=='funding')['qty']+=1
        with self.assertRaisesRegex(ValueError,'unmatched funding'):
            d.attribution(tr,s)

    def test_ranking_handles_ties(self):
        self.assertEqual(d.ranks([3,2,9,3]),[2.5,1.,4.,2.5])

    def test_study_lock_binds_economics(self):
        self.assertEqual(study.locked()['spec']['minimum_spread'],.0058)
        with patch.object(study,'FLOOR',0.):
            with self.assertRaisesRegex(ValueError,'implementation'):
                study.locked()

    def test_no_performance_based_approval(self):
        self.assertFalse(study.locked()['spec']['approved_for_trading'])
        if study.REPORT.exists():
            report=json.loads(study.REPORT.read_text())
            self.assertFalse(report['approved_for_trading'])
            self.assertEqual(len(report['audits']),8)
            self.assertEqual(len(report['rows']),6)
            self.assertEqual(sum(report['decisions']['reasons'].values()),52)
