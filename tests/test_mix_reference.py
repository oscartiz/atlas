"""Independent checks on synthetic windows and the existing development panel only."""
from copy import deepcopy
from math import exp,sqrt
from unittest import TestCase

from history import BAR,DAY,digest
import mix_reference
import residual_search as search
import residual_transfer as transfer


SUNDAY = 178*DAY  # 1970-06-28 UTC
ASSETS = ('A','B','C','D','E')


def window():
    rows = {}
    for coin,trend in zip(('BTC',*ASSETS),(0,-1,-1,0,1,1)):
        series = []
        for i in range(360):
            price = 100*exp(.002*trend*(i//6))
            series.append(dict(t=SUNDAY-60*DAY+i*BAR,c=price,v=100000.,rates=[0.]*4))
        rows[coin] = series
    funding(rows,[4,3,2,1,0])
    return rows


def funding(data,values):
    for c,x in zip(ASSETS,values):
        data[c][-1]['rates'][-1]=x*.0001


def resign(point):
    point['id']=digest({k:v for k,v in point.items() if k!='id'})[:20]
    return point


class MixReference(TestCase):
    def check_point(self,data):
        point=transfer.project(data,SUNDAY)
        audit=mix_reference.verify(data,60,point)
        return point,audit

    def test_all_development_cutoffs_and_subset(self):
        data=search.development()
        points=transfer.points(data)
        self.assertEqual(list(points),list(range(70,798,7)))
        for day,signal in points.items():
            with self.subTest(day=day):
                mix_reference.verify(data,day,signal)
        subset={c:x for c,x in data.items() if c!='ATOM'}
        day=70
        signal=transfer.project({c:x[60:420] for c,x in subset.items()},search.TEST)
        self.assertNotIn('ATOM',mix_reference.verify(subset,day,signal)['eligible'])

    def test_closed_window_does_not_read_future_bars(self):
        data=window()
        point=transfer.project(data,SUNDAY)
        class Guarded(list):
            def __getitem__(self,key):
                if isinstance(key,slice) and key.stop==360 or key==0:
                    return super().__getitem__(key)
                raise AssertionError('read outside the closed window')
            def __iter__(self):
                raise AssertionError('iterated unbounded source')
        frozen={c:Guarded(bars+[None]) for c,bars in data.items()}
        self.assertEqual(mix_reference.verify(frozen,60,point)['eligible'],list(ASSETS))

    def test_source_and_cutoff_binding(self):
        data=window()
        point=transfer.project(data,SUNDAY)
        for field,value in [('source','incorrect'),('asof',SUNDAY+BAR),('last_label',SUNDAY+1)]:
            with self.subTest(field=field),self.assertRaises(ValueError):
                mix_reference.verify(data,60,resign(dict(point,**{field:value})))
        with self.assertRaisesRegex(ValueError,'identity'):
            mix_reference.verify(data,60,dict(point,id='unbound'))
        data['A'][-1]['t']+=BAR
        with self.assertRaisesRegex(ValueError,'four-hour'):
            mix_reference.verify(data,60,resign(dict(point,source=digest(data))))

    def test_rehashed_targets_and_inputs_must_still_match(self):
        data=window()
        point=transfer.project(data,SUNDAY)
        for name in ('Downtrends only','Funding spread','Crossover','Dollar hedge 12'):
            fake=deepcopy(point)
            fake['policies'][name]['A']*=-1
            with self.subTest(policy=name),self.assertRaisesRegex(ValueError,'targets'):
                mix_reference.verify(data,60,resign(fake))
        point['inputs']['A']['sigma']*=1.01
        with self.assertRaisesRegex(ValueError,'features'):
            mix_reference.verify(data,60,resign(point))

    def test_funding_ties_only_block_a_selection_boundary(self):
        data=window()
        funding(data,[2,2,1,0,0])
        point,_=self.check_point(data)
        self.assertEqual(point['policies']['Funding spread'],dict(A=-.03,B=-.03,D=.03,E=.03))
        for rates in ([3,2,2,1,0],[3,2,1,1,0],[0]*5):
            funding(data,rates)
            point,_=self.check_point(data)
            self.assertFalse(point['policies']['Funding spread'])
            point['policies']['Funding spread']=dict(A=-.03,B=-.03,D=.03,E=.03)
            with self.assertRaisesRegex(ValueError,'Funding spread'):
                mix_reference.verify(data,60,resign(point))

    def test_exact_liquidity_floor_btc_and_minimum_breadth(self):
        data=window()
        del data['E']
        for coin in ('BTC','C'):
            for row in data[coin][-42:]:
                row['v']=0.
            data[coin][-1]['v']=140000.
            point,audit=self.check_point(data)
            self.assertEqual(len(audit['eligible']),4)
            self.assertEqual(point['policies']['Dollar hedge 12']['BTC'],.06)
            data[coin][-1]['v']-=1
            point,audit=self.check_point(data)
            self.assertFalse(audit['eligible'])
            self.assertFalse(any(point['policies'].values()))
            data[coin][-1]['v']+=1

    def test_correlated_losses_require_daily_volatility_cap(self):
        data=window()
        for c in ASSETS:
            for i,b in enumerate(data[c]):
                day=i//6
                b['c']=100*exp(-.003*day+.08*(day%2))
        point,audit=self.check_point(data)
        risk=.08*sqrt(56/55)
        for name in ('Downtrends only','Crossover'):
            self.assertAlmostEqual(audit['scale'][name],.003/(.12*risk))
            self.assertAlmostEqual(-sum(point['policies'][name].values())*risk,.003)

    def test_bad_funding_page_even_after_source_rebound(self):
        data=window()
        point=transfer.project(data,SUNDAY)
        for values in ([0.]*3,[.006]*4):
            data['E'][-42]['rates']=values
            with self.assertRaisesRegex(ValueError,'funding'):
                mix_reference.verify(data,60,resign(dict(point,source=digest(data))))
