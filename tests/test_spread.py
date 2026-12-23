"""Fixed funding rule, disjoint window, execution costs and rejection conditions."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from history import DAY,HOUR,digest
import spread_data as d
import spread_engine as e
import spread_study as s


def bars(days=67):
    out={}
    for i,c in enumerate(d.LOTS):
        out[c]=[dict(t=d.TEST+(j-180)*8*HOUR,o=100.,l=99.,h=101.,c=100.,v=10000.,
                     rates=[i*.000001]*8) for j in range(days*3)]
    return out


class Forecast(TestCase):
    def setUp(self):
        self.data=bars()
        self.sample={c:rows[:180] for c,rows in self.data.items()}

    def signal(self):
        return e.forecast(self.sample,d.TEST)

    def test_cutoff_and_absolute_ranking(self):
        p=self.signal()
        self.assertEqual(p['policies'][e.NAME],{'DOGE':.03,'INJ':.03,'LINK':-.03,'STX':-.03})
        self.assertEqual(p['policies']['Reversed funding'],{c:-v for c,v in p['policies'][e.NAME].items()})
        first=e.forecasts(self.data,60)
        self.data['STX'][180]['rates'][0]=-.0049
        self.assertEqual(first,e.forecasts(self.data,60))
        self.sample['DOGE'][-1]['rates'][-1]=.0049
        self.assertEqual(self.signal()['policies'][e.NAME]['DOGE'],-.03)
        self.sample['DOGE'][-1]['t']+=HOUR
        with self.assertRaises(ValueError):
            self.signal()

    def test_ties_at_either_cut_are_flat_even_if_group_order_differs(self):
        for a,b in (('INJ','SUI'),('LDO','LINK')):
            sample=deepcopy(self.sample)
            for left,right in zip(sample[a],sample[b]):
                left['rates']=list(right['rates'])
            # Exactly offsetting different decimal inputs in an otherwise equal week.
            base=sample[b][-1]['rates'][0]
            sample[a][-1]['rates'][:2]=[2*base,0.]
            p=e.forecast(sample,d.TEST)
            self.assertEqual(p['policies'][e.NAME],{})
            self.assertEqual(p['reason'],'Tie')
        self.assertEqual(e.tails(dict(a=0,b=0,c=1,d=1)),dict(a=.03,b=.03,c=-.03,d=-.03))

    def test_liquidity_check_and_invalid_inputs(self):
        for c in ['BTC','LDO']:
            sample=deepcopy(self.sample)
            for row in sample[c][-21:]:
                row['v']=0.
            p=e.forecast(sample,d.TEST)
            self.assertFalse(p['inputs'][c]['eligible'])
            if c=='BTC':
                self.assertTrue(all(not x for x in p['policies'].values()))
        for v in (None,float('nan'),True,.00501):
            self.sample['STX'][-1]['rates'][-1]=v
            with self.assertRaises(ValueError):
                self.signal()

    def test_independent_weights_reject_changed_or_forged_action(self):
        points=e.forecasts(self.data,60)
        s.independently_check(self.data,points,60)
        p=points[60]
        p['policies'][e.NAME]={}
        p['id']=digest({k:v for k,v in p.items() if k!='id'})[:20]
        with self.assertRaises(ValueError):
            s.independently_check(self.data,points,60)

    def test_known_costs_quantity_rounding_and_settled_hours(self):
        points=e.forecasts(self.data,60)
        for label,stress,delay in s.CASES:
            row,trace=s.replay(self.data,points,d.LOTS,60,e.NAME,stress,delay)
            fills=[x for x in trace if x['kind']=='fill']
            self.assertEqual(len(fills),8)
            self.assertEqual(row['trades'],4)
            self.assertEqual(row['audit']['settlements'],4*(168-8*(1+delay)))
            self.assertAlmostEqual(row['price_pnl'],0.)
            self.assertAlmostEqual(row['fees'],row['turnover']*.00045*stress)
            self.assertAlmostEqual(row['slippage'],sum(abs(x['qty']*x['ref']) for x in fills)*.001*stress)
            self.assertAlmostEqual(row['net']*10000,row['funding']-row['fees']-row['slippage'])
            self.assertEqual(fills[0]['t'],d.TEST+(1+delay)*e.INTERVAL)


class Inputs(TestCase):
    def test_registered_window_avoids_known_missingness_and_prior_market_samples(self):
        self.assertEqual(d.END-d.TEST,39*7*DAY)
        self.assertTrue(d.END<d.precedent.START)
        self.assertEqual(len(d.btc()),1008)
        self.assertEqual(len(d.registered()['study']['controls']),8)

    def test_omitted_hours_invalidate_inference_and_move_common_window(self):
        btc=d.btc()
        data={c:deepcopy(btc) for c in d.LOTS}
        self.assertTrue(d.inspect(data)['complete'])
        i=(d.TEST-d.START)//d.STEP
        data['SUI'][i]['rates'][0]=None
        proof=d.inspect(data)
        self.assertFalse(proof['complete'])
        self.assertEqual(proof['skip_weeks'],2)
        self.assertEqual(proof['assets']['SUI']['missing_rates'],[d.TEST+HOUR])
        data['LDO'].pop()
        coverage=d.inspect(data)
        self.assertEqual(coverage['usable_weeks'],0)
        result,events=s.evaluate(data,dict(coverage=coverage,lock='test',source=digest(data)))
        self.assertFalse(result['passes_screen'])
        self.assertEqual(events,{})

    def test_result_cannot_pass_without_each_comparison_or_robustness_check(self):
        example=dict(net=.03,expectancy=1.,sharpe=1.,trades=35,drawdown=.01,excluding_best=20.,
                     daily=[.001]*273,curve=[dict(equity=10000+j) for j in range(274)],
                     breaches=0,halt=False,volume=dict(unsupported=0))
        rows={n:{label:deepcopy(example) for label,_,_ in s.CASES} for n in (e.NAME,*d.CONTROLS)}
        for name in d.CONTROLS:
            rows[name][e.BASE].update(sharpe=0.,daily=[0.]*273)
        omissions={c:dict(net=.01) for c in d.LOTS if c!='BTC'}
        with patch.object(s,'lower_bound',return_value=.0001):
            self.assertTrue(s.assess(rows,omissions,True)['passes_screen'])
            self.assertFalse(s.assess(rows,omissions,False)['passes_screen'])
            rows[e.NAME][e.LATE]['halt']=True
            self.assertFalse(s.assess(rows,omissions,True)['passes_screen'])
            rows[e.NAME][e.LATE]['halt']=False
            omissions['CRV']['net']=0
            self.assertFalse(s.assess(rows,omissions,True)['passes_screen'])
            omissions['CRV']['net']=.01
            rows['BTC 12'][e.BASE]['sharpe']=1.
            self.assertFalse(s.assess(rows,omissions,True)['passes_screen'])
        with patch.object(s,'lower_bound',return_value=0.):
            self.assertFalse(s.assess(rows,omissions,True)['checks']['inference'])

