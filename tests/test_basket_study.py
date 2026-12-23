"""These tests use no experimental market observations or running service."""
from unittest import TestCase
from unittest.mock import patch

import basket_data as b
import basket_model as model
import basket_study as study
import basket_sim as sim
from basket_check import verify

A,B,C,D=b.ASSETS[:4]
FRACTIONS={A:.075,B:.075,C:-.075,D:-.075}


def bars(days):
    return {c:[dict(t=b.START+k*b.BAR,o=100.,l=100.,h=100.,c=100.,v=100000.,
                    rates=[0.]*4) for k in range(days*6)] for c in b.ASSETS}


def point(day,weights):
    return dict(asof=b.START+day*b.DAY,last_label=b.START+(day-1)*b.DAY+b.BAR,
                id=str(day),policies={model.NAME:weights})


class Execution(TestCase):
    def play(self,data,weights=FRACTIONS,stress=1):
        days=len(data[A])//6
        points={d:point(d,weights) for d in range(0,days,7)}
        result,rows=sim.simulate(data,points,model.NAME,0,days,stress)
        self.assertAlmostEqual(verify(rows,result,b.PRECISION,stress)['net_usd'],1e4*result['net'],6)
        return result,rows

    def test_charge_entry_exit_hourly_and_final_boundary(self):
        data=bars(1)
        for row in data[C]:
            row['rates']=[.0005]*4
        for row in data[A]:
            row['rates']=[.00025]*4
        s,trace=self.play(data)
        events=[x for x in trace if x['kind']=='funding']
        self.assertEqual(len(events),20*4)
        self.assertEqual(events[0]['t'],b.START+5*b.HOUR)
        self.assertEqual(events[-1]['t'],b.START+b.DAY)
        self.assertEqual(s['trades'],4)
        self.assertAlmostEqual(s['funding'],20*100*(7.46*.0005-7.46*.00025))
        self.assertAlmostEqual(s['fees'],s['turnover']*.00045)
        self.assertAlmostEqual(s['slippage'],s['turnover']*.001)
        self.assertAlmostEqual(s['net']*1e4,s['funding']-s['fees']-s['slippage'])
        stress,_=self.play(data,stress=2)
        self.assertAlmostEqual(stress['funding'],s['funding'])
        self.assertAlmostEqual(stress['fees'],2*s['fees'])
        self.assertAlmostEqual(stress['slippage'],2*s['slippage'])

    def test_midnight_stop_before_scheduled_reentry(self):
        data=bars(8)
        for coin in (A,B):
            data[coin][41].update(c=82.,l=82.)
            for row in data[coin][42:]:
                row.update(o=83.,h=83.,l=83.,c=83.)
        s,tr=self.play(data)
        self.assertEqual(s['forced'],1)
        self.assertEqual(s['trades'],4)
        self.assertEqual(s['loss_days'],1)
        self.assertFalse(s['halt'])
        sales=[x for x in tr if x['kind']=='fill' and x['reason']=='Risk exit']
        self.assertEqual(len(sales),4)
        self.assertEqual(sales[0]['t'],b.START+7*b.DAY)
        self.assertEqual(sales[0]['ref'],83.)
        self.assertTrue([x for x in tr if x['kind']=='signal'][-1]['veto'])

    def test_wick_sensitivity_never_sets_entry(self):
        data=bars(7)
        ordinary,_=self.play(data)
        data[A][7]['l']=1.
        data[C][7]['h']=500.
        extreme,_=self.play(data)
        self.assertEqual(ordinary['net'],extreme['net'])
        self.assertGreater(extreme['range_drawdown'],.3)
        self.assertGreater(extreme['range_gross'],4600)

    def test_crash_drawdown_persistent(self):
        data=bars(15)
        for c in (C,D):
            data[c][9].update(c=175.,h=175.)
            for row in data[c][10:]:
                row.update(c=175.,h=175.,l=175.,o=175.)
        s,tr=self.play(data)
        self.assertTrue(s['halt'])
        self.assertEqual(s['forced'],1)
        self.assertEqual(s['trades'],4)
        self.assertGreater(s['drawdown'],.08)
        self.assertEqual(sum(e['veto'] for e in tr if e['kind']=='signal'),2)

    def test_leg_or_gross_limit(self):
        account=sim.Portfolio(1)
        prices={c:100 for c in b.ASSETS}
        account.fill(A,1500,prices,b.START,'allowed')
        with self.assertRaisesRegex(ValueError,'independent risk'):
            account.fill(A,1100,prices,b.START,'oversized cumulative position')
        with self.assertRaisesRegex(ValueError,'unapproved gross'):
            self.play(bars(1),{A:.17,B:.17})
        with self.assertRaisesRegex(ValueError,'order over limit'):
            sim.Portfolio(1).fill(A,2500,{c:100 for c in b.ASSETS},b.START,'bad order')

    def test_no_lookahead_or_unpriced_funding(self):
        data=bars(1)
        s=point(0,FRACTIONS)
        s['last_label']=b.START+b.HOUR
        with self.assertRaisesRegex(ValueError,'premature'):
            sim.simulate(data,{0:s},model.NAME,0,1)
        data[A][3]['rates'][0]=None
        with self.assertRaisesRegex(ValueError,'funding'):
            self.play(data)

    def test_flat_day(self):
        s,tr=self.play(bars(7),{})
        self.assertEqual(s['net'],0.)
        self.assertIsNone(s['expectancy'])
        self.assertFalse(any(x['kind'] in ('fill','funding') for x in tr))

    def test_capped_reduction_finishes_on_a_new_open(self):
        a=sim.Portfolio(1)
        op={c:100. for c in b.ASSETS}
        a.rebalance(b.START,op,FRACTIONS)
        gap={c:(325. if c==A else 90.) for c in b.ASSETS}
        a.mark(b.START+b.BAR,gap)
        self.assertEqual(a.breaches,0)
        a.rebalance(b.START+b.BAR,gap,{})
        self.assertTrue(a.exit)
        self.assertGreater(a.qty(A),0)
        a.flatten(b.START+2*b.BAR,gap,'Residual')
        self.assertFalse(a.exit)
        self.assertFalse(any(a.lots.values()))
        self.assertTrue(all(abs(e['px']*e['qty'])<=2400 for e in a.trace if e['kind']=='fill'))

    def test_volume_is_checked_only_after_execution(self):
        data=bars(1)
        original,history=self.play(data)
        data[A][1]['v']=0.
        data[B][1]['v']=100.
        changed,other=self.play(data)
        self.assertEqual(other,history)
        self.assertEqual(original['volume']['unsupported'],0)
        self.assertEqual(changed['volume']['unsupported'],1)
        self.assertEqual(changed['volume']['above_one_percent'],2)

    def test_gap_price_sensitivity_preserves_exit_if_price_recovers(self):
        data=bars(2)
        for c in (A,B):
            data[c][2].update(o=80.,l=80.)
            data[c][3].update(o=95.,l=95.)
        original,_=self.play(data)
        delayed,trace=sim.simulate(data,{0:point(0,FRACTIONS)},model.NAME,0,2,delay_gap_exit=True)
        sales=[e for e in trace if e['kind']=='fill' and e['reason']=='Risk exit']
        self.assertEqual(sales[0]['t'],b.START+3*b.BAR)
        self.assertEqual(sales[0]['ref'],95.)
        self.assertGreater(delayed['net'],original['net'])
        verify(trace,delayed,b.PRECISION)

    def test_split_reversal(self):
        data=bars(9)
        signals={0:point(0,FRACTIONS),7:point(7,{c:-w for c,w in FRACTIONS.items()})}
        s,tr=sim.simulate(data,signals,model.NAME,0,9)
        audit=verify(tr,s,b.PRECISION)
        self.assertEqual(audit['episodes'],8)
        self.assertEqual(audit['fills'],16)
        changes=[x['qty'] for x in tr if x['kind']=='fill' and x['coin']==A]
        self.assertEqual(changes[0],-changes[1])
        self.assertEqual(changes[2],-changes[3])


class Screen(TestCase):
    def setUp(self):
        config=study.specification()['bootstrap']
        self.cfg=dict(config,draws=100)
        self.rows=[dict(name=n,stress=1,halt=False,breaches=0,trades=21,net=.1,
                        expectancy=1.,sharpe=2. if i==0 else 1.,
                        daily=[.002 if not i else .001]*28)
                   for i,n in enumerate((model.NAME,*model.CONTROLS))]
        self.stress=dict(self.rows[0],stress=2)

    def test_all_controls_and_costs_matter(self):
        pairs,checks=study.comparative(self.rows,self.stress,self.cfg)
        self.assertEqual(len(pairs),5)
        self.assertTrue(all(checks.values()))
        self.stress['net']=-.001
        self.rows[-1].update(sharpe=2.1,daily=[.003]*28)
        _,checks=study.comparative(self.rows,self.stress,self.cfg)
        self.assertFalse(checks['positive_stress'])
        self.assertFalse(checks['positive_lower_bounds'])
        self.assertFalse(checks['risk_adjusted_lead'])

    def test_short_or_missing_control_rejected(self):
        with self.assertRaisesRegex(ValueError,'comparison'):
            study.comparative(self.rows[:-1],self.stress,self.cfg)
        self.rows[-1]['daily'].pop()
        with self.assertRaisesRegex(ValueError,'unaligned'):
            study.comparative(self.rows,self.stress,self.cfg)

    def test_missing_funding_blocks_all_results(self):
        with patch.object(study,'validate',return_value={A:dict(missing=1)}),patch.object(study,'generate') as g:
            with self.assertRaisesRegex(ValueError,'incomplete'):
                study.evaluate({}, {})
            g.assert_not_called()
