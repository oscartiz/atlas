"""Attribution must agree with prior holdings, terminal cost and actual cash."""
from copy import deepcopy
from unittest import TestCase

import spread_analysis as analysis
import spread_data as d
import spread_engine as engine
import spread_study as study
from tests.test_spread import bars


class Report(TestCase):
    def setUp(self):
        self.data=bars(74)
        self.data['DOGE'][181].update(c=102.,h=102.)
        for x in self.data['DOGE'][182:]:
            x.update(o=102.,l=102.,c=102.,h=102.)
        self.points=engine.forecasts(self.data,60)
        self.row,self.trace=study.replay(self.data,self.points,d.LOTS,60,engine.NAME)
        self.signals=list(self.points.values())

    def test_mark_to_market_with_unchanged_quantity_before_terminal_sale(self):
        rows=analysis.weeks(self.trace,self.signals,self.row)
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]['closing'],rows[1]['opening'])
        self.assertEqual(rows[0]['held']['DOGE'],200.)
        self.assertAlmostEqual(rows[0]['price'],4.)
        self.assertAlmostEqual(rows[1]['price'],0.)
        self.assertEqual(rows[1]['held']['DOGE'],204.)
        self.assertGreater(rows[1]['fees'],0.)
        self.assertAlmostEqual(sum(r['net'] for r in rows),self.row['net']*10000)
        self.assertEqual(rows[-1]['until'],self.row['curve'][-1]['t'])

    def test_reject_changed_amount_even_when_final_cash_still_matches(self):
        wrong=deepcopy(self.trace)
        flows=[row for row in wrong if row['kind']=='funding']
        flows[0]['usd']+=1
        flows[-1]['usd']-=1
        with self.assertRaisesRegex(ValueError,'decision cash flows'):
            analysis.weeks(wrong,self.signals,self.row)

    def test_reject_wrong_timestamps_and_inconsistent_market_totals(self):
        self.row['assets']['DOGE']['net']-=1
        with self.assertRaisesRegex(ValueError,'attribution'):
            analysis.weeks(self.trace,self.signals,self.row)
        self.signals[0]['asof']+=1
        with self.assertRaisesRegex(ValueError,'forecast'):
            analysis.weeks(self.trace,self.signals,self.row)

    def test_all_cash_retains_weeks_and_zero_values(self):
        for rows in self.data.values():
            for x in rows:
                x['rates']=[.00001]*8
        points=engine.forecasts(self.data,60)
        summary,trace=study.replay(self.data,points,d.LOTS,60,engine.NAME)
        weeks=analysis.weeks(trace,list(points.values()),summary)
        self.assertTrue(all(x['reason']=='Tie' for x in points.values()))
        self.assertTrue(all(w['net']==w['price']==w['funding']==0 for w in weeks))

