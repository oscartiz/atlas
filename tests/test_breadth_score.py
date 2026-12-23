"""Synthetic checks for public inputs, risk, costs and held-out inference gates."""
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import breadth as b
import breadth_data as d
import breadth_score as score
from history import BAR, DAY, HOUR, digest
from tests.test_breadth import bars


class History(TestCase):
    def setUp(self):
        self.t = 21000*DAY
        self.enterContext(patch.object(d,'FRESH',('A',)))
        self.enterContext(patch.object(d,'past',SimpleNamespace(START=self.t,END=self.t+BAR,
                                                                RATES=self.t,TEST=self.t+HOUR)))
        self.prices = {'A':[dict(t=self.t,o=98,h=101,l=95,c=100,v=5.)]}
        self.wire = {'A':[dict(coin='A',time=self.t+h*HOUR+25, fundingRate='0.0000125') for h in range(1,5)]}

    def inspect(self):
        return d.examine(self.prices,self.wire)

    def test_hour_rounding_and_exact_limit(self):
        self.wire['A'][0]['fundingRate'] = '-0.005'
        result = self.inspect()
        self.assertTrue(result['valid'])
        self.assertEqual(result['assets']['A']['latest_sunday_ms'],25)
        self.wire['A'][0]['fundingRate'] = '-0.005000000000000001'
        before = digest(self.wire)
        result = self.inspect()
        self.assertFalse(result['valid'])
        self.assertTrue(result['complete'])
        self.assertEqual(result['conflicts'][0]['hour'],self.t+HOUR)
        self.assertEqual(digest(self.wire),before)

    def test_missing_rate_and_candle_cannot_pass(self):
        del self.wire['A'][1]
        self.prices['A'].clear()
        result = self.inspect()
        self.assertFalse(result['valid'])
        self.assertEqual(result['assets']['A']['last_missing_rate'],self.t+2*HOUR)
        self.assertEqual(result['assets']['A']['last_missing_bar'],self.t)

    def test_wrong_contract_duplicate_and_nonfinite_rejected(self):
        baseline = deepcopy(self.wire)
        for edit in (dict(coin='B'),dict(time=self.t+HOUR+28),dict(fundingRate='NaN')):
            self.wire = deepcopy(baseline)
            self.wire['A'][1].update(edit)
            with self.assertRaises(ValueError):
                self.inspect()

    def test_same_hour_without_matching_asset_disallowed(self):
        self.wire['B'] = self.wire.pop('A')
        with self.assertRaises(ValueError):
            self.inspect()


class Experiment(TestCase):
    def series(self):
        days=91
        data = bars(days=days)
        for c,rows in data.items():
            for i,row in enumerate(rows):
                row.update(o=row['c'],l=row['c']-.1,h=row['c']+.1)
                if c=='D' and 70*6<=i<77*6:
                    row['v']=0.
        signals,report = score.signal_calendar(data)
        self.assertEqual(report['liquid'],2)
        self.assertEqual(report['weeks'],3)
        return data,signals

    def test_real_costs_hourly_inventory_and_closing_ledger(self):
        data,signals=self.series()
        scale = dict.fromkeys(data,3)
        a,events = score.replay(data,signals,scale,b.NAME)
        self.assertEqual(a['audit']['signals'],3)
        self.assertEqual(a['trades'],8)
        self.assertGreater(a['fees'],0)
        self.assertGreater(a['slippage'],a['fees'])
        self.assertGreater(a['funding'],0)
        self.assertFalse(any(x.get('coin')=='BTC' for x in events))
        self.assertAlmostEqual(a['cash_ledger']['net_usd'],sum(x['net'] for x in a['episodes']))
        first=data['BTC'][70*6]['t']
        f=next(x for x in events if x['kind']=='fill')
        h=next(x for x in events if x['kind']=='funding')
        self.assertEqual(f['t'],first+BAR)
        self.assertEqual(h['t'],first+BAR+HOUR)
        later,trace=score.replay(data,signals,scale,b.NAME,delay=1)
        self.assertEqual(next(x['t'] for x in trace if x['kind']=='fill'),first+2*BAR)
        self.assertLess(later['audit']['settlements'],a['audit']['settlements'])
        stressed,_=score.replay(data,signals,scale,b.NAME,stress=2)
        self.assertGreater(stressed['fees'],a['fees'])
        self.assertLess(stressed['net'],a['net'])

    def test_rotation_preserves_quorum_and_uses_actual_week_weights(self):
        _,sig=self.series()
        sig[84]['policies'][b.NAME]={}
        baseline=deepcopy(sig)
        changed=score.rotate(sig,1)
        self.assertEqual(sig,baseline)
        self.assertEqual(set(changed[70]['policies']),{b.NAME})
        self.assertFalse(changed[70]['policies'][b.NAME])
        self.assertFalse(changed[77]['policies'][b.NAME])
        self.assertEqual(changed[84]['policies'][b.NAME],sig[84]['policies'][b.PASSIVE])
        self.assertTrue(all(x['counterfactual'] for x in changed.values()))
        with self.assertRaises(ValueError):
            score.rotate(sig,2)

    def test_timing_uses_the_whole_replay(self):
        data,signals=self.series()
        with patch.object(d,'LOTS',dict.fromkeys(data,3)):
            base,_=score.replay(data,signals,d.LOTS,b.NAME)
            rows=score.timing(data,signals,2,base)
            self.assertEqual(rows[0]['net'],base['net'])
            with self.assertRaisesRegex(ValueError,'Zero shift'):
                score.timing(data,signals,2,dict(base,fees=0.))

    def test_missing_recent_coverage_aborts_without_signal_or_inference(self):
        record=dict(plan='p',payload='q',complete=False,assets={'A':dict(
            last_missing_rate=score.past.END,last_missing_bar=0)})
        verdict,events=score.evaluate({},record)
        self.assertFalse(events)
        self.assertFalse(verdict['passes_screen'] or verdict['approved_for_trading'])
        self.assertEqual(verdict['phase'],'incomplete')


class Gates(TestCase):
    def setUp(self):
        self.paths = {}
        for label,_,_ in d.CASES:
            row = dict(net=.01,sharpe=1.,drawdown=.04,trades=20,expectancy=5.,
                       daily=[.00002]*728, curve=[dict(equity=10000.+i) for i in range(729)],
                       halt=False,breaches=0,volume=dict(unsupported=0),excluding_best=20.)
            self.paths[label] = {b.NAME:row,**{n:dict(sharpe=0.,daily=[0.]*728) for n in b.REFS}}
        self.leave={c:dict(net=.01) for c in d.FRESH}

    def test_one_failure_each_and_no_automatic_approval(self):
        with patch.object(score,'lower_bound',return_value=.00001) as bound:
            verdict=score.assess(self.paths,self.leave,True)
            self.assertTrue(verdict['passes_screen'])
            self.assertFalse(verdict['approved_for_trading'])
            self.assertEqual(bound.call_count,9)
            self.paths['Base'][b.FUND]['sharpe']=1.
            self.paths['Later entry'][b.NAME]['net']=0.
            self.paths['Double costs'][b.NAME]['volume']['unsupported']=1
            self.leave['TRX']['net']=0.
            self.paths['Base'][b.NAME].update(trades=19,expectancy=-.01,excluding_best=0.)
            bound.return_value=0.
            result=score.assess(self.paths,self.leave,True)
            self.assertFalse(result['passes_screen'])
            self.assertEqual({k for k,v in result['checks'].items() if v},{'stability','data'})

    def test_anomaly_disallows_inference_for_all_references(self):
        with patch.object(score,'lower_bound',side_effect=AssertionError('invalid inference')):
            outcome=score.assess(self.paths,self.leave,False)
        self.assertFalse(outcome['passes_screen'])
        self.assertFalse(outcome['checks']['inference'])
        self.assertTrue(all(v['lower'] is None for v in outcome['tests'].values()))

    def test_mismatched_calendar_or_omission_is_fatal(self):
        leave=dict(self.leave)
        del leave['TRX']
        with self.assertRaises(ValueError):
            score.assess(self.paths,leave,True)
        self.paths['Double costs'][b.FUND]['daily'].pop()
        with self.assertRaises(ValueError):
            score.assess(self.paths,self.leave,True)
