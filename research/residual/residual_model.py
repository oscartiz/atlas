"""Weekly BTC hedge sized from rolling regressions and funding-adjusted residuals."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import isfinite, log, sqrt
from statistics import fmean
from history import BAR,DAY,digest

NAME='Residual trend'
HEDGE='Beta hedge'
FIXED='Dollar hedge'
SHORT='Short basket'
BTC='Long BTC'
LONG='Long basket'
TREND='20/60 trend'
CASH='Cash'
REFS=(HEDGE,FIXED,SHORT,BTC,LONG,TREND,CASH)
GROSS=.24
WINDOW=56
SHRINK=14*.015**2
MAX_BETA=2.5
MIN_VOLUME=2e6


def check(ok,message):
    if not ok:
        raise ValueError(message)


def estimate(x,y,cost):
    """Fit one slope with a prior at one and an unpenalized intercept."""
    check(len(x)==len(y)==WINDOW and all(isfinite(v) for v in (*x,*y,cost)),'bad factor sample')
    mx,my=fmean(x),fmean(y)
    slope=(sum((a-mx)*(b-my) for a,b in zip(x,y))+SHRINK)/(sum((a-mx)**2 for a in x)+SHRINK)
    beta=min(MAX_BETA,max(.25,slope))
    residual=[b-beta*a for a,b in zip(x,y)]
    intercept=fmean(residual)
    sigma=max(.015,sqrt(sum((r-intercept)**2 for r in residual)/(WINDOW-2)))
    move=sum(residual[-28:])
    # Hypothesis: laggards keep underperforming. Discount the trade by the
    # projected funding cost of shorting the laggard against the fitted hedge.
    strength=max(0.,min(1.,.5-(move+cost)/(2*sigma*sqrt(28))))
    return dict(beta=beta,raw=slope,alpha=intercept,sigma=sigma,residual=move,
                cost=cost,strength=strength)


def predict(sample,asof):
    """Accept only the last 60 closed days at a single UTC decision boundary."""
    assets=sorted(set(sample)-{'BTC'})
    check('BTC' in sample and len(assets)>=4 and type(asof) is int and asof%DAY==0,'invalid signal time')
    prices={}
    rates={}
    volumes={}
    changes={}
    for c,rows in sample.items():
        check(len(rows)==360 and all(b['t']==asof-60*DAY+i*BAR for i,b in enumerate(rows)),
              'signal history out of order')
        prices[c]=[b['c'] for b in rows[5::6]]
        check(all(isfinite(p) and p>0 for p in prices[c]),'bad close')
        rates[c]=[rate for b in rows[-42:] for rate in b['rates']]
        check(len(rates[c])==168 and all(type(r) in (float,int) and abs(r)<=.005 for r in rates[c]),
              'incomplete trailing funding')
        volumes[c]=sum(b['c']*b['v'] for b in rows[-42:])/7
        check(isfinite(volumes[c]) and volumes[c]>=0,'bad volume')
        last=prices[c][-WINDOW-1:]
        changes[c]=[log(p/q) for p,q in zip(last[1:],last)]
    rows={}
    for c in assets:
        beta=estimate(changes['BTC'],changes[c],0.)['beta']
        cost=4*(beta*sum(rates['BTC'])-sum(rates[c]))
        rows[c]=dict(**estimate(changes['BTC'],changes[c],cost),volume=volumes[c],
                     eligible=volumes[c]>=MIN_VOLUME)
    names=[c for c in assets if rows[c]['eligible']]
    out={p:{} for p in (NAME,*REFS)}
    valid=len(names)>=4 and volumes['BTC']>=MIN_VOLUME
    if valid:
        denom=sum(1/rows[c]['sigma'] for c in names)
        for policy in (NAME,HEDGE):
            weights=out[policy]
            for c in names:
                row=rows[c]
                conviction=row['strength'] if policy==NAME else 1.
                weights[c]=-GROSS*conviction/((1+row['beta'])*row['sigma']*denom)
            weights['BTC']=-sum(weights[c]*rows[c]['beta'] for c in names)
        n=len(names)
        out[FIXED]={'BTC':GROSS/2,**{c:-GROSS/(2*n) for c in names}}
        out[SHORT]={c:-GROSS/n for c in names}
        out[LONG]={c:GROSS/n for c in names}
        out[BTC]={'BTC':GROSS*.75}
        out[TREND]={c:GROSS/n*(1 if fmean(prices[c][-20:])>fmean(prices[c]) else -1) for c in names}
    for weights in out.values():
        check(all(isfinite(v) for v in weights.values()) and
              sum(map(abs,weights.values()))<=GROSS+1e-12,'invalid risk budget')
    result=dict(asof=asof,last_label=asof,eligible=names,valid=valid,
                policies=out,estimates=rows,inputs=digest(sample))
    result['id']=digest(result)[:20]
    return result


def forecasts(data,first,end):
    check(60<=first<end and all(len(b)>=6*end for b in data.values()),'bad evaluation boundaries')
    start=data['BTC'][0]['t']
    return {d:predict({c:b[(d-60)*6:d*6] for c,b in data.items()},start+d*DAY)
            for d in range(first,end,7)}
