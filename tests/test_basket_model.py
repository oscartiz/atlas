"""Causality, cohort votes and allocation controls on synthetic prices only."""
from math import exp
import unittest
from unittest.mock import patch

import basket_model as model
from basket_data import ASSETS,START,WARM
from history import BAR,DAY


def sample(days=WARM,flat=False):
    data={}
    for rank,c in enumerate(ASSETS):
        drift=0. if flat else (rank-3.5)*.001
        data[c]=[dict(t=START+i*BAR,o=100*exp(drift*i/6),c=100*exp(drift*(i+1)/6),
                      v=50000.,rates=[drift*.001]*4) for i in range(days*6)]
    return data


class BasketModel(unittest.TestCase):
    def test_refit_matches_truncated_prefix_and_ignores_inaccessible_future(self):
        data=sample(WARM+7)
        cached=dict(model.generate(data,WARM,WARM+8))
        self.assertEqual(list(cached),[WARM,WARM+7])
        self.assertEqual(cached[WARM+7],model.build(data,WARM+7))
        prefix={c:bars[:WARM*6] for c,bars in data.items()}
        before=model.build(prefix,WARM)
        self.assertEqual(before,cached[WARM])
        for bars in prefix.values():
            bars.extend([None]*42)
        self.assertEqual(model.build(prefix,WARM),before)
        self.assertEqual(before['asof'],START+WARM*DAY)
        self.assertEqual(before['last_label'],before['asof']-DAY+BAR)
        self.assertEqual({x['last'] for x in before['fits']},set(range(WARM-14,WARM-7)))
        for fit in before['fits']:
            self.assertEqual(fit['last']-fit['first'],19*7)
            self.assertLess(START+(fit['last']+7)*DAY+BAR,before['asof'])

    def test_label_uses_delayed_open_and_only_funding_while_held(self):
        data=sample(10,flat=True)
        c=ASSETS[0]
        b=data[c]
        b[0]['o']=80.
        b[0]['rates']=[.005]*4
        b[1]['rates'][0]=.001
        b[42]['rates'][-1]=.002
        b[43]['o']=105.
        b[43]['rates']=[.005]*4
        with self.assertRaisesRegex(ValueError,'not matured'):
            model.label(data,0,7)
        labels=model.label(data,0,8)
        self.assertAlmostEqual(labels[c]-labels[ASSETS[1]],.05-.001-.002)
        self.assertAlmostEqual(sum(labels.values()),0.)
        b[42]['rates'][-1]=None
        with self.assertRaisesRegex(ValueError,'incomplete label'):
            model.label(data,0,8)

    def test_allocation_and_control_directions(self):
        result=model.build(sample(),WARM)
        portfolios=result['policies']
        self.assertEqual(portfolios[model.CASH],{})
        self.assertEqual(set(portfolios[model.LONG]),set(ASSETS))
        for c in ASSETS:
            self.assertAlmostEqual(portfolios[model.LONG][c],.30/8)
            expected=-1 if c in ASSETS[:4] else 1
            self.assertAlmostEqual(portfolios[model.TREND][c],expected*.30/8)
        for key in (model.NAME,model.MOMENTUM,model.CARRY):
            w=portfolios[key]
            self.assertEqual(set(w),set(ASSETS[:2]+ASSETS[-2:]))
            self.assertAlmostEqual(sum(abs(v) for v in w.values()),.30)
            self.assertAlmostEqual(sum(w.values()),0.)
            for c,v in w.items():
                expected=-1 if c in ASSETS[:2] else 1
                self.assertAlmostEqual(v,expected*(-1 if key==model.CARRY else 1)*.075)

    def test_requires_five_cost_clearing_votes_even_with_strong_median(self):
        data=sample()
        # Isolate the vote boundary using a known slope on standardized momentum.
        def predict(count,slope):
            beta=[0.,slope]+[0.]*6
            with patch.object(model,'fit',side_effect=[beta]*count+[[0.]*8]*(7-count)):
                return model.build(data,WARM)
        for count in (4,5):
            result=predict(count,.01)
            self.assertGreater(result['spread'],.0058)
            self.assertEqual(result['support'],count)
            self.assertAlmostEqual(result['confidence'],count/7)
            self.assertEqual(bool(result['policies'][model.NAME]),count==5)
        weak=predict(7,.0001)
        self.assertGreater(weak['spread'],0.)
        self.assertLess(weak['spread'],.0058)
        self.assertEqual(weak['support'],0)
        self.assertEqual(weak['policies'][model.NAME],{})

    def test_turnover_veto_applies_to_every_portfolio(self):
        data=sample()
        for c in ASSETS[4:]:
            for row in data[c][-42:]:
                row['v']=0.
        result=model.build(data,WARM)
        self.assertEqual(result['eligible'],list(ASSETS[:4]))
        self.assertEqual(set(result['policies'][model.LONG]),set(ASSETS[:4]))
        for w in result['policies'].values():
            self.assertTrue(set(w)<=set(ASSETS[:4]))
        for row in data[ASSETS[3]][-42:]:
            row['v']=0.
        result=model.build(data,WARM)
        self.assertFalse(any(result['policies'].values()))
        self.assertIn('turnover',result['reason'])

    def test_tied_scores_and_invalid_inputs_do_not_create_a_spread(self):
        data=sample(flat=True)
        p=model.build(data,WARM)['policies']
        for key in (model.NAME,model.MOMENTUM,model.CARRY):
            self.assertEqual(p[key],{})
        with self.assertRaisesRegex(ValueError,'insufficient training'):
            model.build(data,176)
        data[ASSETS[0]][-1]['rates'][0]=None
        with self.assertRaisesRegex(ValueError,'incomplete features'):
            model.build(data,WARM)
        data[ASSETS[0]].pop()
        with self.assertRaisesRegex(ValueError,'cutoff mismatch'):
            model.build(data,WARM)
