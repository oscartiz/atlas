"""Score precommitted carry forecasts against synthetic outcomes and quote clocks."""
from copy import deepcopy
from unittest import TestCase

import carry_score as score
from history import BAR,DAY,digest
from tests.test_pair_research import sample


def daily(bars):
    return [score.forecast(bars[:d*6]) for d in range(120,len(bars)//6)]


class CarryScore(TestCase):
    def test_open_funding_and_terminal_close_reconcile_at_both_costs(self):
        bars=sample(123,rate=.00002)
        forecasts=daily(bars)
        quotes=[True,False,True]
        original=deepcopy((bars,forecasts,quotes))
        results=score.assess(bars,forecasts,quotes,2)
        self.assertEqual((bars,forecasts,quotes),original)
        # 17 units per side at $100. Open at 04 UTC on day one, liquidate
        # exactly once at the end of day three, after the 68th settlement.
        for path,multiple in (('base',1),('stress',2)):
            row=results[path]['original']
            funding=68*1700*.00002
            fees=2*1700*(.0007+.00045)*multiple
            slip=2*1700*(.0004+.0002)*multiple
            self.assertEqual(row['trades'],1)
            self.assertEqual(row['unquoted_fills'],1)
            self.assertAlmostEqual(row['fees'],fees)
            self.assertAlmostEqual(row['slippage'],slip)
            self.assertAlmostEqual(row['funding'],funding)
            self.assertAlmostEqual(row['net']*10000,funding-fees-slip)
            opening_fee=1700*multiple*((1+.0004*multiple)*.0007+(1-.0002*multiple)*.00045)
            self.assertEqual(len(row['closing_equity']),4)
            self.assertEqual(row['closing_equity'][0],10000)
            for i,hours in enumerate((20,44),1):
                self.assertAlmostEqual(row['closing_equity'][i],
                    10000+hours*1700*.00002-opening_fee-slip/2)
            self.assertAlmostEqual(row['closing_equity'][-1],10000+funding-fees-slip)
            self.assertRegex(row['trace'],r'^[a-f0-9]{64}$')
            self.assertEqual(results[path]['cash']['closing_equity'],[10000]*4)
            self.assertEqual(results[path]['cash']['unquoted_fills'],0)
        self.assertNotEqual(results['base']['original']['trace'],results['stress']['original']['trace'])

    def test_last_settlement_changes_pnl_without_changing_any_forecast(self):
        bars=sample(122,rate=.00002)
        issued=daily(bars)
        self.assertEqual(issued[0]['original']['asof'],120*DAY)
        self.assertEqual(issued[0]['adjusted']['eligibility_asof'],119*DAY+BAR)
        a=score.assess(bars,issued,[True,True],2)
        bars[-1]['rates'][-1]=-.00008
        self.assertEqual(issued,daily(bars))
        b=score.assess(bars,issued,[True,True],2)
        for key in ('original','adjusted','continuous','trailing'):
            self.assertAlmostEqual(10000*(a['base'][key]['net']-b['base'][key]['net']),.17)

    def test_adjusted_rule_can_abstain_when_original_and_controls_enter(self):
        bars=sample(122,rate=.00002)
        for d in range(30,120,2):
            bars[6*d+1]['perp']['o']=101.
        result=score.assess(bars,daily(bars),[True,True],2)
        for path in ('base','stress'):
            for key in ('continuous','trailing','original'):
                self.assertEqual(result[path][key]['trades'],1)
            self.assertEqual(result[path]['adjusted']['trades'],0)
            self.assertEqual(result[path]['adjusted']['closing_equity'],[10000]*3)

    def test_midnight_risk_exit_cannot_borrow_a_later_quote(self):
        bars=sample(122,rate=.00002)
        bars[121*6-1]['perp'].update(c=102.,h=103.)
        issued=daily(bars)
        for observations,missing in (([True,True],1),([True,False],1),([False,True],2)):
            row=score.assess(bars,issued,observations,2)['base']['original']
            self.assertEqual(row['trades'],1)
            self.assertEqual(row['unquoted_fills'],missing)
            self.assertAlmostEqual(row['funding'],20*1700*.00002)

    def test_refit_detects_resealed_forecasts_and_changed_training_input(self):
        bars=sample(122,rate=.00002)
        issued=daily(bars)
        for key in ('original','adjusted'):
            altered=deepcopy(issued)
            point=altered[0][key]
            point['edge']+=.00001
            point['id']=digest({k:v for k,v in point.items() if k!='id'})[:16]
            with self.subTest(key=key),self.assertRaises(ValueError):
                score.assess(bars,altered,[True,True],2)
        bars[120*6-1]['rates'][-1]=.0002
        with self.assertRaises(ValueError):
            score.assess(bars,issued,[True,True],2)

    def test_invalid_history_fails_before_a_forecast_can_be_issued(self):
        bars=sample(120)
        for x in (bars[:-1],bars[:-6],bars[1:]+[bars[-1]]):
            with self.assertRaises(ValueError):
                score.forecast(x)
        for bad in (dict(rates=[0.]*3),dict(rates=[None]*4),dict(rates=[.00501]*4),
                    dict(rates=[float('nan')]*4),dict(t=0),dict(spot=bars[0]['spot'])):
            changed=deepcopy(bars)
            changed[1].update(bad)
            with self.subTest(change=bad),self.assertRaises(ValueError):
                score.forecast(changed)

    def test_missing_or_misaligned_evidence_fails_closed(self):
        bars=sample(122,rate=.00002)
        issued=daily(bars)
        for points,quotes in ((issued,[True]),(issued,[1,True]),(issued,[False,None]),
                              (issued[::-1],[True,True]),(issued[:1],[True])):
            with self.subTest(quotes=quotes),self.assertRaises(ValueError):
                score.assess(bars,points,quotes,2)
        bars[-1]['rates'][-1]=None
        with self.assertRaises(ValueError):
            score.assess(bars,issued,[True,True],2)

    def test_positive_identical_policies_cannot_establish_a_lead(self):
        bars=sample(148,rate=.00002)
        path=score.assess(bars,daily(bars),[True]*28,2)
        accounts={coin:deepcopy(path) for coin in ('BTC','ETH','SOL','PUMP','ENA','XPL')}
        result=score.compare(accounts,28,False)
        model=result['paths']['base']['adjusted']
        self.assertEqual(model['trades'],6)
        self.assertEqual(model['unquoted_fills'],6)
        self.assertAlmostEqual(model['net_usd'],6*(668*1700*.00002-5.95))
        self.assertTrue(result['checks']['positive'])
        self.assertEqual(result['lower_daily']['original'],0.)
        for key in ('complete','paired','risk_adjusted','episodes'):
            self.assertFalse(result['checks'][key])
        self.assertFalse(result['passes_statistical_screen'])
        self.assertFalse(result['approved_for_trading'])
        accounts.pop('PUMP')
        with self.assertRaises(ValueError):
            score.compare(accounts,28,True)
