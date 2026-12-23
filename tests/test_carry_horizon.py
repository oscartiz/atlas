"""Causality and abstention invariants for the exploratory duration rule."""
from copy import deepcopy
import json
from unittest import TestCase

import carry_horizon as h
import pair_model as pm
from tests.test_pair_research import sample
from history import BAR,DAY


class Duration(TestCase):
    def test_censored_last_transition(self):
        flags=[True]*90
        r=h.estimate(flags)
        self.assertEqual((r['continued'],r['at_risk']),(89,89))
        self.assertAlmostEqual(r['probability'],90/91)
        self.assertAlmostEqual(r['expected_days'],sum((90/91)**i for i in range(28)))
        flags[-1]=False
        self.assertEqual(h.estimate(flags)['continued'],88)
        self.assertEqual(h.estimate([False]*90)['probability'],.5)
        with self.assertRaises(ValueError):
            h.estimate([True]*89)

    def test_entry_price_and_all_future_rows_are_excluded(self):
        bars=sample(123)
        points=dict(pm.generate(bars,120,121))
        initial=deepcopy(points)
        prefix=h.shrink(bars[:120*6],points)
        for b in bars[120*6:]:
            b['spot']['o']=1.
            b['spot']['v']=0.
            b['rates']=[.004]*4
        self.assertEqual(prefix,h.shrink(bars,points))
        self.assertEqual(initial,points)
        self.assertEqual(prefix[120]['eligibility_asof'],119*DAY+BAR)
        self.assertEqual(prefix[120]['original_id'],initial[120]['id'])
        self.assertNotEqual(prefix[120]['id'],initial[120]['id'])

    def test_interrupted_liquidity_vetoes_entry_while_preserving_exit(self):
        bars=sample(121,rate=.000015)
        for j in range(30,120,2):
            # Dislocate past 04:00 openings while leaving the current book intact.
            bars[j*6+1]['perp']['o']=101.
        original=dict(pm.generate(bars,120,121))
        current=h.shrink(bars,original)[120]
        self.assertTrue(pm.decide(pm.MODEL,original[120],False)[0])
        self.assertFalse(pm.decide(pm.MODEL,current,False)[0])
        self.assertEqual(pm.decide(pm.MODEL,current,True),pm.decide(pm.MODEL,original[120],True))
        self.assertLess(current['duration']['expected_days'],1.1)
        original[120]['edge']=1.
        with self.assertRaisesRegex(ValueError,'underlying'):
            h.shrink(bars,original)

    def test_original_and_follow_up_are_distinct_evidence(self):
        plan=json.loads(h.PLAN.read_text())
        self.assertEqual(plan['definition'],h.definition())
        self.assertIn('Exploratory',plan['definition']['purpose'])
        self.assertNotEqual(h.RESULT,h.study.RESULT)
        self.assertNotEqual(h.TRACE,h.study.TRACE)
