"""Weekly selection and closed-window sizing on synthetic prices only."""
from copy import deepcopy
from math import exp,sqrt
from unittest import TestCase

from history import BAR,DAY,digest
import residual_search as search
from residual_transfer import NAME,PLAIN,PASSIVE,REFS,project
from residual_score import verify_candidate


ASSETS=('A','B','C','D')


def sample(days=60):
    data={}
    for c,drift in zip(('BTC',*ASSETS),(0.,-.003,-.001,.002,0.)):
        rows=[]
        for k in range(6*days):
            p=100*exp(drift*(k//6))
            rows.append(dict(t=k*BAR,o=p,h=p,l=p,c=p,v=100000.,rates=[0.]*4))
        data[c]=rows
    return data


def paths(sharpes=(1.,1.,1.)):
    return [dict(net=.01,stress=cost,delay=lag,sharpe=score,trades=20,
                 halt=False,breaches=0,volume=dict(unsupported=0),
                 halves=[.01,.01,.01,-.02],excluding_best=.01)
            for (cost,lag),score in zip(((1,0),(2,0),(1,1)),sharpes,strict=True)]


class Forecast(TestCase):
    def test_weekly_rolling_window_excludes_old_and_future_bars(self):
        data=sample(75)
        points=search.forecast(data,first=61,end=75)
        self.assertEqual(list(points),[61,68])
        first=points[61]
        self.assertEqual(first['asof'],61*DAY)
        self.assertEqual(first,search.allocate({k:b[6:366] for k,b in data.items()},61*DAY))
        data['A'][5]['c']=1000.
        data['A'][366]['rates']=[.004]*4
        data['A'][371]['c']=1000.
        new=search.forecast(data,first=61,end=75)
        self.assertEqual(new[61],first)
        self.assertNotEqual(new[68]['policies'][NAME],points[68]['policies'][NAME])
        with self.assertRaisesRegex(ValueError,'invalid study period'):
            search.forecast(data,first=59,end=75)

    def test_downtrends_only_preserves_idle_weight_and_excludes_btc(self):
        data=sample()
        point=project(data,60*DAY)
        policies=point['policies']
        self.assertEqual(set(policies),{NAME,*REFS})
        self.assertEqual(policies[NAME],search.allocate(data,60*DAY)['policies'][NAME])
        self.assertEqual(policies[PLAIN],{'A':-.03,'B':-.03,'C':0.,'D':0.})
        self.assertEqual(set(policies[NAME]),set(ASSETS))
        for c in ASSETS:
            self.assertAlmostEqual(policies[NAME][c],policies[PLAIN][c])
            self.assertAlmostEqual(policies[PASSIVE][c],-.03)
        self.assertGreater(policies['Crossover']['C'],0)
        self.assertEqual(verify_candidate(data,60,point)['scale'],1.)

    def test_inverse_volatility_weights_and_btc_offset(self):
        data=sample()
        for i,b in enumerate(data['B']):
            b['c']*=exp(.04*(i//6%2))
        signal=search.allocate(data,60*DAY)
        plain=signal['policies'][NAME]
        self.assertAlmostEqual(plain['A']/plain['B'],.04*sqrt(56/55)/.015)
        hedged=signal['policies'][NAME+' + BTC hedge']
        self.assertGreater(hedged['BTC'],0)
        self.assertAlmostEqual(hedged['BTC']+sum(
            hedged[k]*signal['inputs'][k]['beta'] for k in ASSETS),0.)
        for weights in signal['policies'].values():
            self.assertLessEqual(sum(map(abs,weights.values())),.12+1e-12)
        verify_candidate(data,60,project(data,60*DAY))

    def test_common_shocks_shrink_exposure_to_daily_risk_cap(self):
        data=sample()
        for c in ASSETS:
            for i,b in enumerate(data[c]):
                d=i//6
                b['c']=100*exp(-.003*d+.1*(d%2))
        point=project(data,60*DAY)
        reviewed=verify_candidate(data,60,point)
        # Each daily change is -.003 plus or minus .1. The four legs
        # are perfectly correlated, so diversification cannot reduce risk.
        sigma=.1*sqrt(56/55)
        self.assertAlmostEqual(reviewed['scale'],.003/(.12*sigma))
        for label in (NAME,PASSIVE):
            self.assertAlmostEqual(-sum(point['policies'][label].values())*sigma,.003)
        self.assertAlmostEqual(-sum(point['policies'][PLAIN].values()),.12)

    def test_exact_liquidity_boundary_and_minimum_universe(self):
        for c in ('D','BTC'):
            data=sample()
            for b in data[c][-42:]:
                b['v']=0.
            data[c][-1]['v']=140000.  # $14M in seven days, including this final bar
            self.assertLess(project(data,60*DAY)['policies'][NAME]['A'],0)
            data[c][-1]['v']-=1
            with self.subTest(illiquid=c):
                point=project(data,60*DAY)
                self.assertFalse(any(point['policies'].values()))
                verify_candidate(data,60,point)

    def test_rank_ties_and_funding_cutoff(self):
        self.assertEqual(search.rank(dict(A=3,B=2,C=2,D=1)),dict(A=1.,B=0.,C=0.,D=-1.))
        data=sample()
        data['A'][-43]['rates']=[]
        data['A'][-1]['rates'][3]=.001
        data['D'][-1]['rates'][3]=-.001
        weights=search.allocate(data,60*DAY)['policies']
        self.assertEqual(weights['Funding spread'],{})
        self.assertLess(weights['Funding rank']['A'],0.)
        self.assertGreater(weights['Funding rank']['D'],0.)
        data['B'][-42]['rates'][0]=.0001
        self.assertEqual(project(data,60*DAY)['policies']['Funding spread'],
                         dict(A=-.03,B=-.03,C=.03,D=.03))
        for rate in ([],[None]*4,[.00501]*4):
            data['B'][-42]['rates']=rate
            with self.subTest(rate=rate),self.assertRaisesRegex(ValueError,'incomplete trailing funding'):
                project(data,60*DAY)

    def test_recomputed_id_does_not_hide_wrong_weights_or_source(self):
        data=sample()
        original=project(data,60*DAY)
        for label in ('size','source','missing reference','oversized reference'):
            point=deepcopy(original)
            if label=='size':
                point['policies'][NAME]['A']=-.01
            elif label=='source':
                point['source']='old inputs'
            elif label=='missing reference':
                del point['policies'][PLAIN]
            else:
                point['policies'][PASSIVE]['A']=-.08
            del point['id']
            point['id']=digest(point)[:20]
            with self.subTest(label=label),self.assertRaises(ValueError):
                verify_candidate(data,60,point)


class Selection(TestCase):
    def test_worst_path_selects_and_tie_break_is_deterministic(self):
        rows={k:paths((3.,.9,2.)) for k in reversed(search.FAMILY)}
        a,b=search.FAMILY[:2]
        rows[a]=paths((1.4,1.1,1.2))
        rows[b]=paths((4.,1.1,2.))
        result=search.select(rows)
        self.assertEqual(result['winner'],min(a,b))
        self.assertEqual(result['scores'][a],1.1)
        rows[a][2]['sharpe']=1.
        self.assertEqual(search.select(rows)['winner'],b)

    def test_every_screen_can_force_abstention(self):
        for key,i,changes in [('count',0,dict(trades=19)),('net',1,dict(net=0.)),
                              ('net',2,dict(net=-.001)),('risk',2,dict(halt=True)),
                              ('risk',1,dict(breaches=1)),('risk',0,dict(volume={'unsupported':1})),
                              ('periods',0,dict(halves=[.1,.1,0.,0.])),
                              ('concentration',0,dict(excluding_best=0.))]:
            rows={k:paths() for k in search.FAMILY}
            for series in rows.values():
                series[i].update(changes)
            result=search.select(rows)
            with self.subTest(screen=key,changes=changes):
                self.assertIsNone(result['winner'])
                self.assertEqual(result['scores'],{})
                self.assertTrue(all(not checks[key] for checks in result['checks'].values()))

    def test_partial_search_and_missing_sensitivity_rejected(self):
        rows={k:paths() for k in search.FAMILY}
        rows[NAME].pop()
        with self.assertRaisesRegex(ValueError,'missing stress'):
            search.select(rows)
        del rows[NAME]
        with self.assertRaisesRegex(ValueError,'incomplete family'):
            search.select(rows)
