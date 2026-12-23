"""Strict timestamp, leg accounting, and risk tests on synthetic history."""
from copy import deepcopy
import unittest
import pair_model as model
import pair_study
import pair_sim
from pair_check import verify
from history import DAY,HOUR,BAR


def sample(days=212,rate=.00001):
    bars=[]
    for j in range(6*days):
        px=100.
        price=dict(t=j*BAR,o=px,c=px,l=px-1,h=px+1,v=20000.)
        bars.append(dict(t=j*BAR,spot=dict(price),perp=dict(price),rates=[rate]*4))
    return bars


class Pairs(unittest.TestCase):
    def test_prefix_does_not_depend_on_future_costs_or_quotes(self):
        x=sample()
        prefix=dict(model.generate(x[:181*6],181,182))[181]
        self.assertLess(prefix['last_label_before'],181*DAY)
        for r in x[181*6:]:
            r.update(rates=[.001]*4)
            r['spot']['c']*=2
            r['perp']['o']*=.01
        self.assertEqual(prefix,dict(model.generate(x,180,183))[181])

    def test_flat_spread_pnl_exactly_funding_less_all_costs(self):
        bars=sample()
        forecasts=dict(model.generate(bars,181,212))
        row,trace=pair_sim.simulate(bars,forecasts,model.MODEL,181,212)
        audit=verify(trace,row,2)
        self.assertEqual(audit['fills'],2)
        self.assertEqual(audit['settlements'],31*24-4)
        self.assertAlmostEqual(audit['net_usd'],row['funding']-row['fees']-row['slippage'])
        self.assertGreater(row['net'],0)
        self.assertEqual([r['t'] for r in trace if r['kind']=='fill'],[181*DAY+BAR,212*DAY])
        high,stress_trace=pair_sim.simulate(bars,forecasts,model.MODEL,181,212,stress=2)
        verify(stress_trace,high,2,stress=2)
        self.assertLess(high['net'],row['net'])

    def test_negative_carry_abstains(self):
        bars=sample(rate=-.00001)
        forecasts=dict(model.generate(bars,181,212))
        for name in (model.MODEL,model.TRAIL,model.CASH):
            row,trace=pair_sim.simulate(bars,forecasts,name,181,212)
            self.assertEqual(row['trades'],0)
            self.assertEqual(verify(trace,row,2)['net_usd'],0)

    def test_equal_price_moves_hedge_return(self):
        bars=sample(rate=0.)
        for x in bars[182*6:]:
            for side in ('perp','spot'):
                x[side].update(o=125.,c=125.)
        row,trace=pair_sim.simulate(bars,dict(model.generate(bars,181,212)),model.ALWAYS,181,212)
        verify(trace,row,2)
        self.assertAlmostEqual(row['net']*10000,-row['fees']-row['slippage'])

    def test_basis_shock_exits_and_carries_risk_to_next_open(self):
        bars=sample()
        for r in bars[182*6-1:]:
            r['perp'].update(c=106.,o=106.)
        bars[182*6-1]['perp']['o']=100.
        row,trace=pair_sim.simulate(bars,dict(model.generate(bars,181,212)),model.MODEL,181,212)
        self.assertEqual(row['risk_exits'],1)
        self.assertEqual([x['t'] for x in trace if x['kind']=='fill'][-1],182*DAY)
        verify(trace,row,2)
        self.assertLess(row['net'],0)

    def test_missing_rate_is_a_veto(self):
        x=sample()
        x[180*6]['rates'][0]=None
        point=dict(model.generate(x,181,182))[181]
        self.assertFalse(model.decide(model.MODEL,point,False)[0])

    def test_circular_bootstrap_identity(self):
        lo,hi=pair_study.bounds([.001]*95)
        self.assertAlmostEqual(lo,.001)
        self.assertAlmostEqual(hi,.001)
