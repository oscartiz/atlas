"""Synthetic point-in-time market inputs and independent pooled ridge calculations."""
from math import exp, fsum, log, sqrt
from random import Random
from unittest import TestCase

import flow_alpha as model
from history import COINS, HOUR


CUT=400*HOUR


def frames():
    hour=[]
    for i in range(60):
        t=CUT-HOUR+i*60_000
        books={c:dict(t=t-200,decimals=dp) for c,dp in [('BTC',5),('ETH',4)]}
        markets={c:dict(mid=100*exp(i*drift),mark=100*exp(.0003),oracle=100,
                        volume=1e8*exp(i*.0001),oi=1e5*exp(i*.00002),spread_bps=.3,
                        funding=.00001,imbalance=(i-50)/100,block=None,liquidations=None)
                 for c,drift in [('BTC',.0001),('ETH',-.00005)]}
        hour.append(dict(t=t,books=books,markets=markets))
    return hour


def history():
    rng=Random(21454)
    rows=[]
    for i in range(72):
        t=CUT-(72-i)*HOUR
        x={c:[1.,sign]+[rng.uniform(-2,2) for _ in range(14)]
           for c,sign in [('BTC',1),('ETH',-1)]}
        y={c:12*v[2]-50*v[7]+rng.uniform(-8,8) for c,v in x.items()}
        rows.append(dict(t=t,matured=t+50*60_000,x=x,y=y))
    rows[0]['y'].update(BTC=450.,ETH=-510.)
    return rows


def independent_fit(rows,point):
    """Solve both normal systems by pivoted elimination, then measure residuals directly."""
    n=len(point)
    pairs=[(r['x'][c][:n],min(300,max(-300,r['y'][c]))) for r in rows for c in COINS]
    matrix=[]
    for i in range(n):
        a=[fsum(x[i]*x[j] for x,y in pairs)+32*(i==j) for j in range(n)]
        matrix.append(a+[fsum(x[i]*y for x,y in pairs),point[i]])
    for j in range(n):
        k=max(range(j,n),key=lambda k:abs(matrix[k][j]))
        matrix[j],matrix[k]=matrix[k],matrix[j]
        pivot=matrix[j][j]
        matrix[j]=[v/pivot for v in matrix[j]]
        for i in range(n):
            if i!=j:
                m=matrix[i][j]
                matrix[i]=[v-m*u for v,u in zip(matrix[i],matrix[j],strict=True)]
    w=[row[-2] for row in matrix]
    def predict(x):
        return fsum(a*b for a,b in zip(x,w,strict=True))
    rms=sqrt(fsum((y-predict(x))**2 for x,y in pairs)/len(pairs))
    width=rms*sqrt(fsum(point[i]*row[-1] for i,row in enumerate(matrix)))
    return w,predict(point),rms,width


class FlowAlpha(TestCase):
    def test_previous_hour_scaling_and_strict_lookbacks(self):
        hour=frames()
        hour[-1]['markets']['BTC']['liquidations']=dict(short=300000,long=100000)
        result=model.signals(CUT,hour)
        btc=result['BTC']
        self.assertAlmostEqual(btc['move_bp'],59)
        self.assertAlmostEqual(btc['pressure'],.07)
        self.assertEqual(btc['risk_bp'],20.)
        expected=[1,1,.5,.75,59/40,88.5/25,sqrt(59)/40,.18,.21,.3,
                  .59,.59,.6,.5,log(2)/2,0]
        for actual,wanted in zip(btc['x'],expected,strict=True):
            self.assertAlmostEqual(actual,wanted)
        self.assertAlmostEqual(result['ETH']['x'][5],-88.5/25)
        self.assertEqual(result['ETH']['x'][-2:],[0,1])
        hour[-1]['markets']['ETH'].update(liquidations=dict(long=0,short=0),funding=-.001)
        self.assertEqual(model.signals(CUT,hour)['ETH']['x'][-3:],[-4,0,0])

    def test_future_stale_and_incomplete_data_cannot_become_features(self):
        hour=frames()
        for invalid in (hour[3:],hour[:-4],hour[:20]+hour[23:],hour[:20]+hour[19:],
                        hour+[dict(hour[-1],t=CUT)]):
            with self.assertRaises(ValueError):
                model.signals(CUT,invalid)
        for delta in (-30001,2001):
            bad=frames()
            bad[5]['books']['ETH']['t']=bad[5]['t']+delta
            with self.assertRaises(ValueError):
                model.signals(CUT,bad)
        hour[-1]['t']=CUT-1000
        for book in hour[-1]['books'].values():
            book['t']=CUT
        with self.assertRaises(ValueError):
            model.signals(CUT,hour)

    def test_both_ridge_forecasts_match_independent_solutions(self):
        rows=history()
        features=model.signals(CUT,frames())
        output=model.forecast(CUT,features,rows)
        self.assertTrue(output['ready'])
        for key,n in ((model.RICH,16),(model.PLAIN,7)):
            policy=output['policies'][key]
            for c in COINS:
                w,score,rms,width=independent_fit(rows,features[c]['x'][:n])
                for v,expected in zip(policy['weights'],w,strict=True):
                    self.assertAlmostEqual(v,expected,places=9)
                estimate=policy['estimates'][c]
                self.assertAlmostEqual(estimate['score'],score,places=9)
                self.assertAlmostEqual(estimate['rms'],rms,places=9)
                self.assertAlmostEqual(estimate['width'],width,places=9)
                self.assertAlmostEqual(estimate['edge'],abs(score)-15-.5*width,places=9)

    def test_only_unique_matured_hours_inside_memory_contribute(self):
        rows=history()
        features=model.signals(CUT,frames())
        t=CUT-14*24*HOUR
        first=dict(rows[0],t=t,matured=t+1)
        old=dict(rows[1],t=t-HOUR,matured=t-1)
        a=model.forecast(CUT,features,[first]+rows)
        self.assertEqual(a['hours'],73)
        self.assertEqual(a['last_outcome'],rows[-1]['matured'])
        self.assertEqual(a,model.forecast(CUT,features,[old,first]+rows))
        for bad in (rows+rows[-1:],list(reversed(rows)),rows+[dict(rows[0],t=CUT,matured=CUT+1)],
                    rows[:-1]+[dict(rows[-1],matured=CUT)]):
            with self.assertRaises(ValueError):
                model.forecast(CUT,features,bad)
        rows[0]['y']['BTC']=float('nan')
        with self.assertRaises(ValueError):
            model.forecast(CUT,features,rows)

    def test_cold_start_pause_and_distinct_controls(self):
        rows=history()
        features=model.signals(CUT,frames())
        cold=model.forecast(CUT,features,rows[1:])
        self.assertFalse(cold['ready'])
        self.assertTrue(all(not r['estimates'] and r['action'] is None for r in cold['policies'].values()))
        features['ETH']['pressure']=-.9
        ready=model.forecast(CUT,features,rows)
        decisions=ready['policies']
        self.assertEqual(decisions[model.MOMENTUM]['action'],dict(coin='BTC',side=1,usd=500))
        self.assertEqual(decisions[model.REVERSAL]['action'],dict(coin='BTC',side=-1,usd=500))
        self.assertEqual(decisions[model.BOOK]['action'],dict(coin='ETH',side=-1,usd=500))
        self.assertIsNone(decisions[model.CASH]['action'])
        paused=model.forecast(CUT,features,rows,paused=True)
        self.assertNotEqual(paused['id'],ready['id'])
        for name,p in paused['policies'].items():
            self.assertIsNone(p['action'])
            self.assertEqual(p['estimates'],decisions[name]['estimates'])

    def test_cost_threshold_veto_and_volatility_sizing(self):
        f=model.signals(CUT,frames())
        scores=dict(BTC=dict(edge=4,score=-25),ETH=dict(edge=3,score=20))
        self.assertEqual(model.target(scores,f),dict(coin='BTC',side=-1,usd=500))
        f['BTC']['blocked']='wide spread'
        f['ETH']['risk_bp']=73.
        self.assertEqual(model.target(scores,f),dict(coin='ETH',side=1,usd=250))
        f['ETH']['risk_bp']=200.
        self.assertEqual(model.target(scores,f)['usd'],100)
        f['ETH']['risk_bp']=201.
        self.assertIsNone(model.target(scores,f))
        f['ETH']['risk_bp']=20.
        scores['ETH']['edge']=0.
        self.assertIsNone(model.target(scores,f))
