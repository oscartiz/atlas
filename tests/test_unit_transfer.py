"""Boundary, lot, inference and reporting checks with offline synthetic data."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

import pair_model as pm
import pair_sim
import unit_data as u
import unit_study as study
import unit_depth as depth
from tests.test_pair_research import sample


def synthetic(coin='BTC'):
    def quote(symbol,t,qty):
        return dict(symbol=symbol,t=t,received=t+100,start=t-80,
                    bids=[[99.99,qty]],asks=[[100.01,qty]])
    return dict(coin=coin,time=0,initial=quote(coin,1000,100),
                spot=quote('@'+str(u.SLOTS[coin][0]),1500,100),later=quote(coin,3500,100))


class PriceHistory(TestCase):
    def test_registered_universe_and_original_code(self):
        lock,p=study.guarded()
        self.assertEqual(lock['protocol'],p['id'])
        self.assertEqual(p['design']['primary'],['PUMP','ENA','XPL','WLD'])
        self.assertEqual(p['markets']['SOL']['common_decimals'],2)
        self.assertEqual(p['markets']['XPL']['common_decimals'],0)
        self.assertFalse(set(u.NEW)&set(u.KNOWN))
        self.assertEqual((u.END-u.TEST)//u.DAY,264)

    def test_rates_belong_to_ending_hour(self):
        x=sample(1)
        start=u.START
        series={k:[dict(e[k],t=e['t']+start) for e in x] for k in ('spot','perp')}
        series['rates']=[dict(t=start+n*u.HOUR,rate=n/100000) for n in range(1,25)]
        with patch.multiple(u,DAYS=1,END=start+u.DAY,SLOTS={'Z':None}):
            fixture={'Z':series}
            self.assertTrue(u.validate(fixture)['Z']['complete'])
            r=u.bars(fixture,'Z')
            self.assertEqual(r[0]['rates'],[.00001,.00002,.00003,.00004])
            self.assertEqual(r[-1]['rates'][-1],.00024)
            series['rates'].pop(12)
            self.assertFalse(u.validate(fixture)['Z']['complete'])
            with self.assertRaises(ValueError):
                u.bars(fixture,'Z')
            series['rates'].append(series['rates'][-1])
            with self.assertRaises(ValueError):
                u.validate(fixture)

    def test_invalid_input_rows_fail(self):
        b=dict(t=u.START,h=2,l=1,o=1,c=1,v=20)
        with patch.object(u,'SLOTS',{'Z':None}):
            for change in (dict(v=-1),dict(h=.99),dict(t=u.START+1),dict(l=0),dict(o=float('nan'))):
                row=dict(spot=[dict(b,**change)],perp=[b],rates=[])
                with self.assertRaises(ValueError):
                    u.validate({'Z':row})

    def test_precision_isolation_and_mature_horizon(self):
        bars=sample(151,rate=.00002)
        for row in bars:
            for key in ('spot','perp'):
                row[key].update(o=102.,h=103.,l=101.,c=102.)
        with patch.object(study,'DAYS',151):
            for decimals,amount in [(0,16.),(2,16.66),(5,16.66666)]:
                output,traces=study.instrument('sim',bars,decimals)
                fills=[e for e in traces['events']['base'][pm.MODEL] if e['kind']=='fill']
                self.assertAlmostEqual(fills[0]['dq'],amount)
                self.assertEqual(output['accuracy']['labels'],3)
                self.assertEqual(output['accuracy']['last_cutoff'],122*u.DAY)
                self.assertEqual(output['paths']['stress'][pm.MODEL]['trades'],1)
                self.assertLess(output['paths']['stress'][pm.MODEL]['net'],
                                output['paths']['base'][pm.MODEL]['net'])
        self.assertEqual(pair_sim.DECIMALS,2)

    def test_future_price_and_funding_cannot_change_first_forecast(self):
        bars=sample(152)
        prefix=dict(pm.generate(bars[:120*6],120,121))[120]
        for row in bars[120*6:]:
            row['spot']['c']*=3
            row['rates']=[-.005]*4
        self.assertEqual(prefix,dict(pm.generate(bars,120,122))[120])

    def test_pooled_returns_preserve_capital_and_idle_account(self):
        row=dict(closing_equity=[10000,12000,10600],net=.06,fees=100,slippage=50,
                 funding=550,episodes=[dict(basis=200)],trades=1,halt=False,exposure=dict(breaches=1))
        out=study.pool(['filled','missing'],{'filled':row,'missing':None},2)
        self.assertEqual(out['equity'],[20000,22000,20600])
        self.assertAlmostEqual(out['net'],.03)
        self.assertAlmostEqual(out['daily'][1],20600/22000-1)
        self.assertEqual(out['violations'],['filled'])
        self.assertEqual(out['expectancy'],600)
        row['funding']=500
        with self.assertRaisesRegex(ValueError,'attribution'):
            study.pool(['filled'],{'filled':row},2)

    def test_incomplete_group_is_cash_and_cannot_pass(self):
        cfg=dict(seed=1,draws=80,block_days=28,comparisons=3,one_sided=.05)
        pairs={k:dict(complete=False) for k in u.NEW}
        group=study.group(u.NEW,pairs,cfg)
        self.assertFalse(group['passed'])
        for k in ('episodes','complete','risk_adjusted','paired','positive','stress','breadth','leave_one_out'):
            self.assertFalse(group['checks'][k])
        row=group['paths']['base'][pm.MODEL]
        self.assertEqual(row['equity'][-1],40000)
        self.assertIsNone(row['sharpe'])
        self.assertIsNone(row['expectancy'])

    def test_resampling_is_reproducible_with_a_partial_block(self):
        cfg=dict(seed=55,draws=300,block_days=28,comparisons=3,one_sided=.05)
        for x in (-.0001,.0003,0.):
            self.assertAlmostEqual(study.lower([x]*73,cfg),x)
        self.assertEqual(study.lower([.01,.02,-.001]*41,cfg),study.lower([.01,.02,-.001]*41,cfg))
        with self.assertRaises(ValueError):
            study.lower([.5]*27,cfg)


class QuotedDepth(TestCase):
    def test_costs_include_both_legs_and_both_sides(self):
        row=depth.measure(synthetic())
        self.assertTrue(row['usable'])
        self.assertEqual(row['quantity'],17)
        self.assertAlmostEqual(row['immediate_bp'],27.)
        self.assertAlmostEqual(row['entry_delay_bp'],0)
        self.assertAlmostEqual(row['exit_delay_bp'],0)

    def test_partial_initial_and_delayed_depth_rejected(self):
        for leg in ('spot','initial','later'):
            for side in ('bids','asks'):
                row=synthetic('XPL')
                row[leg][side][0][1]=16.99
                self.assertFalse(depth.measure(row)['usable'])

    def test_bad_quotes_and_skew(self):
        row=synthetic('SOL')
        for change in (dict(t=-6000),dict(t=1499),dict(asks=[]),dict(start=0),dict(bids=[[120.,22.]])):
            candidate=deepcopy(row)
            candidate['later'].update(change)
            self.assertFalse(depth.measure(candidate)['usable'])
        row['spot']['symbol']='SOL'
        with self.assertRaises(ValueError):
            depth.measure(row)

    def test_wrong_roster_and_missing_quote(self):
        row=synthetic()
        row['failure']=dict(leg='spot',error='ValueError')
        self.assertFalse(depth.measure(row)['usable'])
        with self.assertRaises(ValueError):
            depth.summarize(dict(plan=u.plan()['id'],samples=[row]))
