"""Offline gates, matched exposure and two synthetic order books."""
import ast
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import residual_attribution as attribution
from residual_depth import probe
import residual_score as score
from residual_score import NAME,REFS,STRESS,LAG


def quotes(lag=2000):
    def snapshot(t,mid):
        book=dict(t=t,mark=mid,oracle=mid,volume=1e6,oi=100.,funding=0.,decimals=1,
                  bids=[[mid-.01,10.]],asks=[[mid+.01,.5],[mid+.04,10.]])
        return dict(received=t+10,books={'INJ':book})
    return dict(first=snapshot(100000,100.),next=snapshot(100000+lag,100.2))


class BookPairs(TestCase):
    def test_rounded_quantity_depth_costs_and_delay_against_initial_mid(self):
        row=probe(quotes(),'INJ',159.99)
        self.assertTrue(row['usable'])
        self.assertEqual(row['quantity'],1.5)
        self.assertEqual(row['lag'],2000)
        self.assertAlmostEqual(row['spread_bp'],2.)
        # The cover takes half a lot at 100.01 and one at 100.04.
        bid,ask=99.99*.9999,100.03*1.0001
        self.assertAlmostEqual(row['sell_bp'],(100-bid)*100)
        self.assertAlmostEqual(row['cover_bp'],(ask-100)*100)
        self.assertAlmostEqual(row['round_trip_bp'],(ask-bid+.00045*(ask+bid))*100)
        self.assertAlmostEqual(row['delayed_sell_bp'],(100-100.19*.9999)*100)
        self.assertAlmostEqual(row['delayed_cover_bp'],(100.23*1.0001-100)*100)

    def test_either_quote_can_disqualify_the_pair(self):
        for key in ('first','next'):
            for problem in ('wide spread','stale or divergent','insufficient depth','request failure'):
                pair=quotes()
                side=pair[key]
                book=side['books']['INJ']
                if problem=='wide spread':
                    book['bids'][0][0]-=.05
                elif problem=='stale or divergent':
                    side['received']=book['t']+10001
                elif problem=='insufficient depth':
                    # Top quote is valid but the next level exceeds the impact cap.
                    book['asks'][1][0]+=.2
                else:
                    pair[key]=dict(failure='TimeoutError')
                with self.subTest(key=key,problem=problem):
                    self.assertEqual(probe(pair,'INJ',150),dict(usable=False,reason=problem))

    def test_latency_window_and_minimum_size(self):
        for lag in (500,15000):
            self.assertTrue(probe(quotes(lag),'INJ',150)['usable'])
        for lag in (-1,0,499,15001):
            self.assertEqual(probe(quotes(lag),'INJ',150),dict(usable=False,reason='quote skew'))
        self.assertEqual(probe(quotes(),'INJ',19),dict(usable=False,reason='minimum lot'))

    def test_corrupt_book_is_an_error(self):
        for updates in (dict(decimals=2),dict(oi=float('nan')),dict(asks=[[100.01,1],[100.01,2]])):
            pair=quotes()
            pair['next']['books']['INJ'].update(updates)
            with self.subTest(updates=updates),self.assertRaises(ValueError):
                probe(pair,'INJ',150)


def comparison():
    paths={name:dict(net=.01,expectancy=5.,trades=20,halt=False,breaches=0,
                     volume=dict(unsupported=0),periods=[.01,.01,.01,0.],
                     excluding_best=1.,sharpe=1.,daily=[.0002]*728)
           for name in (NAME,STRESS,LAG)}
    paths.update({name:dict(sharpe=.5,daily=[.0001]*728) for name in REFS})
    omit={c:dict(net=.01) for c in 'ABCDEFGH'}
    return paths,omit


class TransferScreen(TestCase):
    def compare(self,paths,omit):
        # A deterministic bound isolates the pass logic from bootstrap sampling.
        with patch.object(score,'lower_bound',side_effect=lambda excess,config:min(excess)):
            return score.compare(paths,omit,markets='ABCDEFGH')

    def test_all_ten_paired_excesses_pass_without_trading_authority(self):
        result=self.compare(*comparison())
        self.assertTrue(result['passes_screen'])
        self.assertFalse(result['approved_for_trading'])
        self.assertEqual(len(result['comparisons']),10)
        for row in result['comparisons'].values():
            self.assertEqual(row,dict(mean=.0001,lower=.0001,delta=.5))

    def test_each_gate_can_independently_veto(self):
        for gate,name,change in [
                ('expectancy',NAME,dict(net=0.)),('expectancy',NAME,dict(expectancy=None)),
                ('count',NAME,dict(trades=19)),('robust',STRESS,dict(net=0.)),
                ('robust',LAG,dict(net=-.001)),('risk',NAME,dict(halt=True)),
                ('risk',LAG,dict(breaches=1)),('risk',STRESS,dict(volume=dict(unsupported=1))),
                ('periods',NAME,dict(periods=[.01,.02,0.,-.01])),
                ('concentration',NAME,dict(excluding_best=0.)),('omissions','H',dict(net=0.)),
                ('sharpe',REFS[-1],dict(sharpe=1.)),
                ('inference',REFS[-1],dict(daily=[.0001]*727+[.0002]))]:
            paths,omit=comparison()
            (omit if gate=='omissions' else paths)[name].update(change)
            with self.subTest(gate=gate,name=name):
                result=self.compare(paths,omit)
                self.assertEqual([k for k,v in result['checks'].items() if not v],[gate])
                self.assertFalse(result['passes_screen'])
                self.assertFalse(result['approved_for_trading'])

    def test_missing_paths_and_incomplete_calendars_rejected(self):
        for name in (REFS[0],STRESS,LAG,'H'):
            paths,omit=comparison()
            del (omit if name=='H' else paths)[name]
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,'missing comparisons'):
                self.compare(paths,omit)
        paths,omit=comparison()
        paths[REFS[0]]['daily'].pop()
        with self.assertRaises(ValueError):
            self.compare(paths,omit)
        paths[NAME]['daily'].pop()
        with self.assertRaisesRegex(ValueError,'wrong comparison length'):
            self.compare(paths,omit)

    def test_amendment_preserves_transfer_code(self):
        def functions(path):
            return {n.name:ast.dump(n) for n in ast.parse(path.read_text()).body
                    if isinstance(n,ast.FunctionDef)}
        original=functions(score.EVIDENCE/'residual-score-initial.txt')
        current=functions(Path(score.__file__))
        for name in ('verify_candidate','calendar','replay','compare','evaluate','run'):
            with self.subTest(function=name):
                self.assertEqual(current[name],original[name])


class MatchedExposure(TestCase):
    def test_target_is_redistributed_over_all_eligible_markets(self):
        inputs={c:dict(sigma=s) for c,s in zip('ABCD',(.015,.03,.06,.06))}
        point=dict(inputs=inputs,policies={NAME:{'A':-.04,'B':-.04,'C':0.,'D':0.}},
                   asof=100,last_label=100,id='source')
        row=attribution.controls({1:point})[1]
        self.assertEqual(row['source'],'source')
        for name,gross in ((attribution.MATCH,.08),(attribution.FIXED,.06)):
            weights=row['policies'][name]
            self.assertAlmostEqual(sum(weights.values()),-gross)
            for c,units in zip('ABCD',(4,2,1,1)):
                self.assertAlmostEqual(weights[c],-gross*units/8)

    def test_abstention_and_invalid_exposure(self):
        weights=attribution.control_weights
        self.assertEqual(weights(dict(inputs={}),0.),{})
        with self.assertRaisesRegex(ValueError,'abstention'):
            weights(dict(inputs={}),.01)
        for names,gross,sigma in [('ABC',.01,.02),('ABCD',.121,.02),('ABCD',-.01,.02),
                                  ('ABCD',.12,.0149),('ABCD',.12,float('nan'))]:
            point=dict(inputs={c:dict(sigma=sigma) for c in names})
            with self.subTest(names=names,gross=gross,sigma=sigma),self.assertRaises(ValueError):
                weights(point,gross)
