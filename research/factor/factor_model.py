"""Rolling BTC hedge for an equally weighted, majority-timed short basket."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import isfinite, log
from statistics import fmean
import breadth
from history import DAY, BAR, digest
from residual_model import check

NAME='Fitted hedge'
ALWAYS='Always hedged'
DOLLAR='Dollar hedge'
MATCH='Matched short'
LEG='BTC leg'
REFS=(DOLLAR,ALWAYS,MATCH,LEG,breadth.NAME,*breadth.REFS)
ALL=(NAME,*REFS)


def changes(bars):
    prices=[x['c'] for x in bars[5::6]][-57:]
    return [log(e/s) for s,e in zip(prices[:-1],prices[1:],strict=True)]


def regression(x,y):
    """OLS with an intercept, minimizing variance of y - beta*x over 56 closed days."""
    check(len(x)==len(y)==56 and all(map(isfinite,(*x,*y))),'invalid returns')
    mx,my=fmean(x),fmean(y)
    var=sum((r-mx)**2 for r in x)
    beta=sum((r-mx)*(v-my) for r,v in zip(x,y))/var if var and min(x)!=max(x) else 0.
    check(isfinite(beta),'invalid hedge ratio')
    return beta,max(0.,min(2.,beta))


def point(sample,cutoff):
    base=breadth.point(sample,cutoff)
    btc=sample['BTC']
    check(len(btc)==360 and all(x['t']==cutoff-60*DAY+i*BAR and 0<x['c']<float('inf')
                            and 0<=x['v']<float('inf') for i,x in enumerate(btc)),'invalid BTC grid')
    volume=sum(r['c']*r['v'] for r in btc[-42:])/7
    names=base['eligible']
    n=len(names)
    usable=n>=4 and volume>=breadth.MIN_VOLUME
    permitted=usable and base['down']*2>n
    raw=beta=None
    policies={k:{} for k in ALL}
    if usable:
        policies.update(base['policies'])
        y=[fmean(v) for v in zip(*(changes(sample[c]) for c in names), strict=True)]
        raw,beta=regression(changes(btc),y)
        gross=.12*base['scale']
        short=gross*min(1.,2/(1+beta))
        basket=dict.fromkeys(names,-short/n)
        hedge={'BTC':short*beta} if beta else {}
        policies[ALWAYS]={**basket,**hedge}
        if permitted:
            policies[NAME]=dict(policies[ALWAYS])
            policies[MATCH]=basket
            policies[LEG]=hedge
            policies[DOLLAR]=dict(dict.fromkeys(names,-gross/n),BTC=gross)
    check(all(sum(map(abs,w.values()))<=.24+1e-12 and all(map(isfinite,w.values()))
              for w in policies.values()),'gross or weight limit')
    body=dict(asof=cutoff,last_label=cutoff,source=digest(sample),base=base,
              raw_beta=raw,beta=beta,btc_volume=volume,usable=usable,permitted=permitted,
              policies=policies)
    return dict(body,id=digest(body)[:20])


def calendar(data,first,days):
    check('BTC' in data and 60<=first<days and (days-first)%7==0 and
          all(len(rows)==6*days for rows in data.values()),'bad dates')
    start=data['BTC'][0]['t']
    return {day:point({c:rows[(day-60)*6:day*6] for c,rows in data.items()},start+day*DAY)
            for day in range(first,days,7)}

