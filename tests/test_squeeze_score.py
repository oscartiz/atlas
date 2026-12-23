"""Negative controls and release criteria, without downloads or time credit."""
from unittest import TestCase
from unittest.mock import patch

from history import BAR, DAY
import squeeze_audit as a
import squeeze_data as d
import squeeze_model as m
import squeeze_score as s
from tests.test_squeeze_check import synthetic


class Registration(TestCase):
    def test_selections_and_code(self):
        study=d.registered()
        picks=d.selected()
        self.assertEqual(len(d.candidates()),36)
        self.assertNotIn('ENA',d.candidates())
        self.assertEqual(picks['selection']['assets'],
                         ['POPCAT','TAO','ONDO','ETHFI','GOAT','EIGEN','BRETT','kFLOKI'])
        self.assertEqual(len({*m.REFS}),12)
        self.assertEqual(len(study['study']['gates']),11)
        self.assertEqual(s.locked()['spec']['selection'],picks['id'])
        self.assertEqual(d.RANK_END,d.START)
        self.assertEqual(d.END-d.TEST,364*DAY)

    def test_ties_missing_screen_and_duplicate(self):
        screen=d.screen()
        rows={c:[dict(t=j,c='3',v='4') for j in range(d.RANK_START,d.RANK_END,DAY)]
              for c in d.candidates()}
        rows['PEOPLE'].pop()
        rows['PEOPLE'][0]['v']='99999999'
        ranking=screen.rank(rows)
        self.assertEqual(ranking[-1]['coin'],'PEOPLE')
        self.assertEqual(ranking[0]['slot'],101)
        rows['PEOPLE'].append(rows['PEOPLE'][0])
        with self.assertRaises(ValueError):
            screen.rank(rows)

    def test_missing_grid_stops_before_simulator(self):
        with patch.object(s,'adapter',side_effect=AssertionError('unneeded replay')):
            r,bundle=s.evaluate({},dict(complete=False))
        self.assertFalse(bundle or r['passes_screen'] or r['approved_for_trading'] or r['paper_hours'])
        self.assertEqual(r['phase'],'incomplete')


class Predictions(TestCase):
    def setUp(self):
        self.days=112
        self.data=synthetic(self.days)
        self.calendar=m.calendar(self.data,91,self.days)

    def test_no_last_week_target_and_no_posthoc_filter(self):
        x=s.prediction(self.data,self.calendar,self.days)
        self.assertEqual(x['n'],12)
        self.assertEqual([g['n'] for g in (x['skipped'],x['kept'])],
                         [sum(u['skipped'] for u in x['rows']),sum(not u['skipped'] for u in x['rows'])])
        self.assertEqual(sum(z['n'] for z in x['bins']),12)
        self.assertEqual(max(t['cutoff'] for t in x['rows']),self.calendar[98]['asof'])
        raw=dict(candles=self.data)
        with patch.object(d,'START',self.data['A'][0]['t']),patch.object(
                d,'END',self.data['A'][0]['t']+self.days*DAY):
            self.assertEqual(a.outcomes(raw,list(self.calendar.values()),x)['scored'],12)
            x['rows'][-1]['skipped']=not x['rows'][-1]['skipped']
            with self.assertRaises(ValueError):
                a.outcomes(raw,list(self.calendar.values()),x)

    def test_small_universe_means_no_scored_predictions(self):
        for signal in self.calendar.values():
            signal['eligible']=signal['eligible'][:3]
        x=s.prediction(self.data,self.calendar,self.days)
        self.assertEqual(x['n'],0)
        self.assertIsNone(x['loss'])

    def test_funding_never_enters_training_or_selector(self):
        for c,bars in self.data.items():
            for bar in bars:
                bar['rates']=[.004]*4
        new=m.calendar(self.data,91,self.days)
        for j,r in self.calendar.items():
            self.assertNotEqual(new[j]['reference'],r['reference'])
            for k in ('probability','train','features','count'):
                self.assertEqual(new[j][k],r[k])
            for name in (m.NAME,m.SHORT,m.MATCH):
                self.assertEqual(new[j]['policies'][name],r['policies'][name])

    def test_forecast_ineligible_if_window_has_no_volume(self):
        for c in 'ABC':
            for bar in self.data[c]:
                bar['v']=0
        for sig in m.calendar(self.data,91,self.days).values():
            self.assertEqual(len(sig['eligible']),3)
            for name in (m.NAME,m.MATCH,m.SHORT):
                self.assertFalse(sig['policies'][name])


class Criteria(TestCase):
    def setUp(self):
        self.names=list('ABCDEFGH')
        self.omit={c:dict(net=.01) for c in self.names}
        self.pred=dict(n=22,loss=.20,reference=.24)
        self.tables={}
        for label,cost,delay in d.CASES:
            self.tables[label]={}
            for name in m.ALL:
                pnl=364 if name==m.NAME else 0
                self.tables[label][name]=dict(name=name,stress=cost,delay=delay,net=pnl/10000,
                    sharpe=2 if pnl else 0,fees=0,slippage=0,funding=0,turnover=0,price_pnl=pnl,
                    cash_ledger=dict(net_usd=pnl),expectancy=pnl/25,trades=25,
                    daily=[.0001 if pnl else 0]*364,excluding_best=pnl-20,halt=False,
                    breaches=0,volume=dict(unsupported=0),curve=[dict(t=d.TEST+i*DAY,
                    equity=10000+(i if pnl else 0)) for i in range(365)])

    def assess(self,valid=True):
        with patch.object(s,'lower_bound',side_effect=lambda values,config:min(values)) as boot:
            row=s.assess(self.tables,self.omit,self.names,valid,self.pred)
            self.assertEqual(boot.call_count,12 if valid else 0)
        self.assertFalse(row['approved_for_trading'] or row['paper_hours'])
        return row

    def test_passing_is_never_authority(self):
        self.assertTrue(self.assess()['passes_screen'])
        self.pred['loss']=.24
        r=self.assess()
        self.assertFalse(r['passes_screen'] or r['checks']['prediction'])

    def test_disputed_rates_withhold_all_inference(self):
        row=self.assess(False)
        self.assertFalse(row['checks']['inference'] or row['passes_screen'])
        self.assertTrue(all(z['lower'] is None for z in row['tests'].values()))

    def test_bad_dates_and_missing_or_extra_peers(self):
        table=self.tables['Later entry']
        row=table.pop(m.SHORT)
        with self.assertRaises(ValueError):
            self.assess()
        table[m.SHORT]=row
        row['curve'][100]['t']+=BAR
        with self.assertRaises(ValueError):
            self.assess()

    def test_stress_or_omission_veto(self):
        self.tables['Double costs'][m.NAME]['net']=0
        self.tables['Later entry'][m.NAME]['volume']['unsupported']=1
        self.omit['C']['net']=0
        r=self.assess()['checks']
        self.assertEqual({k for k in r if not r[k]},{'omissions','stress','risk'})

    def test_tie_cannot_pass(self):
        self.tables['Base'][m.MATCH]['sharpe']=2
        self.tables['Base'][m.MATCH]['daily']=[.0001]*364
        r=self.assess()['checks']
        self.assertEqual({k for k in r if not r[k]},{'sharpe','inference'})

    def test_wrong_net_attribution(self):
        self.tables['Base'][m.NAME]['funding']=.40
        with self.assertRaises(ValueError):
            self.assess()

    def test_daily_volume_uses_decimal(self):
        bars=[dict(t=i*BAR,o=2+i,h=4+i,l=1+i,c=3+i,v=.1) for i in range(6)]
        self.assertEqual(list(map(str,a.aggregate(bars))),['2','9','1','8','0.6'])
        bars[-1]['t']+=1
        with self.assertRaises(ValueError):
            a.aggregate(bars)
