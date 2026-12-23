"""Prospective BTC/ETH order book study. Forecasts only, with no exchange transport."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import isfinite, log, log1p, sqrt
from statistics import fmean

from history import COINS, HOUR, digest

MINUTE=60_000
CALIBRATION=72
MEMORY=24*14
PENALTY=32.
EDGE=15.
RICH='Market ridge'
PLAIN='Price ridge'
MOMENTUM='Momentum'
REVERSAL='Reversal'
BOOK='Book imbalance'
CASH='Cash'
MODELS=(RICH,PLAIN,MOMENTUM,REVERSAL,BOOK,CASH)
PRICES=('bias','asset','move5','move15','move60','relative','variation')
NAMES=PRICES+('pressure','pressure5','spread','oi_change','turnover_change',
              'basis','funding','liquidations','liquidation_missing')


def check(test,reason):
    if not test:
        raise ValueError(reason)


def bound(v,limit=4.):
    check(isfinite(v),'invalid model input')
    return max(-limit,min(limit,v))


def validate(t,frames):
    times=[f['t'] for f in frames]
    check(t%HOUR==0 and len(times)>=30 and t<=times[0]<t+180_000 and
          t+HOUR-180_000<=times[-1]<t+HOUR and
          all(0<b-a<=180_000 for a,b in zip(times,times[1:])), 'incomplete market hour')
    for f in frames:
        check(set(f['books'])==set(f['markets'])==set(COINS),'incomplete pair')
        for c in COINS:
            s=f['books'][c]
            check(-2000<=f['t']-s['t']<=30_000 and s['t']<t+HOUR and
                  s['decimals']==(5 if c=='BTC' else 4),'invalid quote time or size precision')


def signals(t,frames):
    """Use the previous UTC hour only. No unobserved liquidation total is treated as measured."""
    validate(t-HOUR,frames)
    def at(minutes):
        return next(r['markets'] for r in reversed(frames) if r['t']<t-minutes*MINUTE)
    first=frames[0]['markets']
    last=at(0)
    early=at(15)
    fast=at(5)
    moves={c:10000*log(last[c]['mid']/first[c]['mid']) for c in COINS}
    out={}
    for c,other in (COINS,COINS[::-1]):
        z=last[c]
        series=[f['markets'][c]['mid'] for f in frames]
        rv=sqrt(sum((10000*log(v/u))**2 for u,v in zip(series,series[1:])))
        pressure=fmean(f['markets'][c]['imbalance'] for f in frames[-5:])
        flow=z['liquidations']
        liquidation=0. if flow is None else log1p(flow['short']/100000)-log1p(flow['long']/100000)
        vector=[1.,1. if c=='BTC' else -1.,
                1000*log(z['mid']/fast[c]['mid']),500*log(z['mid']/early[c]['mid']),
                moves[c]/40,(moves[c]-moves[other])/25,rv/40,
                2*z['imbalance'],3*pressure,z['spread_bps'],
                500*log(max(1.,z['oi'])/max(1.,first[c]['oi'])),
                100*log(max(1.,z['volume'])/max(1.,first[c]['volume'])),
                2000*log(z['mark']/z['oracle']),50000*z['funding'],liquidation/2,float(flow is None)]
        out[c]=dict(x=[bound(v) for v in vector],risk_bp=max(20.,rv),move_bp=moves[c],
                    pressure=pressure,blocked=z['block'],
                    last=dict(mid=z['mid'],oi=z['oi'],turnover=z['volume'],
                              basis_bp=(z['mark']/z['oracle']-1)*10000,
                              funding_bp=z['funding']*10000,liquidations=flow))
    return out


def dot(x,y):
    return sum(a*b for a,b in zip(x,y,strict=True))


def factor(matrix):
    """Cholesky factor of the penalized normal matrix."""
    n=len(matrix)
    L=[[0.]*n for _ in range(n)]
    for i in range(n):
        for j in range(i+1):
            y=matrix[i][j]-dot(L[i][:j],L[j][:j])
            L[i][j]=sqrt(y) if i==j else y/L[j][j]
    return L


def forward(L,y):
    v=[]
    for j,row in enumerate(L):
        v.append((y[j]-dot(row[:j],v))/row[j])
    return v


def fit(examples):
    p=len(NAMES)
    a=[[0.]*p for _ in range(p)]
    rhs=[0.]*p
    yy=0.
    for i in range(p):
        a[i][i]=PENALTY
    for row in examples:
        for c in COINS:
            x=row['x'][c]
            y=bound(row['y'][c],300.)
            check(len(x)==p and all(isfinite(v) and abs(v)<=4. for v in x),'bad training row')
            yy+=y*y
            for i,u in enumerate(x):
                rhs[i]+=u*y
                r=a[i]
                for j in range(i+1):
                    r[j]+=u*x[j]
    fits={}
    for name,n in ((RICH,p),(PLAIN,len(PRICES))):
        L=factor(a[:n])
        v=forward(L,rhs[:n])
        w=[0.]*n
        for j in reversed(range(n)):
            w[j]=(v[j]-sum(L[i][j]*w[i] for i in range(j+1,n)))/L[j][j]
        sse=yy-dot(rhs[:n],w)-PENALTY*dot(w,w)
        rms=sqrt(max(0.,sse)/(2*len(examples)))
        fits[name]=(L,w,rms)
    return fits


def training(t,history):
    selected=[r for r in history if r['t']>=t-MEMORY*HOUR]
    check(all(r['t']%HOUR==0 and r['t']+HOUR<=t and r['t']<r['matured']<r['t']+HOUR
              for r in selected) and all(r['t']<s['t'] for r,s in zip(selected,selected[1:])),
          'unmatured or repeated outcome')
    return selected


def target(candidate,features):
    eligible=[c for c in COINS if candidate[c]['edge']>0 and not features[c]['blocked']]
    if not eligible:
        return None
    c=max(eligible,key=lambda c:candidate[c]['edge'])
    score=candidate[c]['score']
    limit=min(500.,20000/features[c]['risk_bp'])
    size=25*int(limit/25)
    if size<100:
        return None
    return dict(coin=c,side=1 if score>0 else -1,usd=size)


def forecast(t,features,history,*,paused=False):
    examples=training(t,history)
    ready=len(examples)>=CALIBRATION
    models=fit(examples) if ready else {}
    decisions={}
    for name in MODELS:
        stats={}
        weights=None
        if ready and name in models:
            L,weights,rms=models[name]
            for c in COINS:
                x=features[c]['x'][:len(weights)]
                mean=dot(weights,x)
                v=forward(L,x)
                # Forecast margin is a sizing diagnostic. It is not a win probability.
                width=rms*sqrt(dot(v,v))
                stats[c]=dict(score=mean,width=width,edge=abs(mean)-EDGE-.5*width,rms=rms)
        elif ready and name!=CASH:
            for c in COINS:
                z=features[c]
                value=z['pressure'] if name==BOOK else z['move_bp']*(-1 if name==REVERSAL else 1)
                stats[c]=dict(score=value,edge=abs(value))
        action=target(stats,features) if stats and not paused else None
        decisions[name]=dict(action=action,estimates=stats,weights=weights)
    training_id=digest(examples)
    row=dict(t=t,features=features,hours=len(examples),training=training_id,
             last_outcome=examples[-1]['matured'] if examples else None,
             paused=paused,ready=ready,policies=decisions)
    return dict(row,id=digest(row))

