"""Hypothetical BTC/ETH rebalance routes on a fixed clock. No order API."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal as D
from collections import Counter
from statistics import fmean
from touch_feed import COINS,require

SIZE={'BTC':D('.002'),'ETH':D('.060')}
SIDES=('buy','sell')
PATHS=('Cross','Through','Queue','Front')
COUNT=48
STEP=10000
AGE=1500
OBSERVE=9000


def stamps(start):
    return range(start,start+COUNT*STEP,STEP)


def row(t,coin,side,events):
    """Treat a delayed observation as missing. Never pad through a disconnect."""
    result=dict(t=t,coin=coin,side=side)
    if events is None:
        return dict(result,reason='session')
    quotes=[e for e in events if e[1]=='q' and e[2]==coin and e[0]<=t+OBSERVE]
    def next_at(stamp):
        r=next((e for e in quotes if e[3]>=stamp),None)
        if r and max(r[0],r[3])<=stamp+AGE:
            return r
    initial=next((e for e in reversed(quotes) if e[0]<=t and e[3]<=t),None)
    if not initial or initial[3]<t-AGE:
        return dict(result,reason='initial')
    arrive=next_at(t+400)
    if not arrive:
        return dict(result,reason='arrival')
    fallback=next_at(arrive[3]+4400)
    if not fallback:
        return dict(result,reason='fallback')
    own,other,sign,aggressor=(4,6,1,'A') if side=='buy' else (6,4,-1,'B')
    size=SIZE[coin]
    post,far=D(initial[own]),D(initial[other])
    mid=(post+far)/2
    joined=D(arrive[own])==post
    ahead=D(arrive[own+1])
    at=through=late=D(0)
    if joined:
        for e in events:
            if e[1]!='p' or e[2]!=coin or e[0]>t+OBSERVE or e[4]!=aggressor:
                continue
            dt=e[3]-arrive[3]
            diff=(D(e[5])-post)*sign
            if not 0<dt<3400 or diff>0:
                continue
            volume=D(e[6])
            if diff==0:
                at+=volume
            else:
                through+=volume
            if dt>=3000:
                late+=volume
    def fill(rest,quote):
        maker=min(rest,size)
        px=D(quote[other])
        acceptable=sign*(px-far)<=far*D('.0005')
        taker=min(size-maker,D(quote[other+1])) if acceptable else D(0)
        fee=post*maker*D('.00015')+px*taker*D('.00045')
        cost=fee+sign*((post-mid)*maker+(px-mid)*taker)
        return dict(maker=str(maker),taker=str(taker),left=str(size-maker-taker),
                    fees=str(fee),cost=str(cost))
    paths=dict(Cross=fill(D(0),arrive),Through=fill(through,fallback),
               Queue=fill(through+max(D(0),at-ahead),fallback),Front=fill(at+through,fallback))
    return dict(**result,reason=None,initial=initial,arrival=arrive,fallback=fallback,
                joined=joined,at=str(at),through=str(through),late=str(late),paths=paths)


def replay(raw,plan):
    rows=[]
    for t in stamps(plan['start']):
        segment=next((s for s in raw['sessions'] if s['start']<=t-AGE and
                      s['end']>=t+OBSERVE),None)
        events=None
        if segment:
            events=[e for e in segment['events'] if t-3000<=e[0]<=t+OBSERVE]
        rows.extend(row(t,c,side,events) for c in COINS for side in SIDES)
    return rows


def basis(r,path,field='cost'):
    require(D(r['paths'][path]['left'])==0,'unfilled cost not comparable')
    mid=(D(r['initial'][4])+D(r['initial'][6]))/2
    return float(D(r['paths'][path][field])*10000/(SIZE[r['coin']]*mid))


def results(rows):
    valid=[r for r in rows if r['reason'] is None]
    def done(r,k):
        return D(r['paths'][k]['left'])==0
    def mean(values):
        return fmean(values) if values else None
    matched=[r for r in valid if all(done(r,k) for k in PATHS)]
    paths={}
    for k in PATHS:
        filled=[r for r in valid if done(r,k)]
        maker=[r for r in valid if D(r['paths'][k]['maker'])>0]
        paired=[r for r in filled if done(r,'Cross')]
        advantage=[basis(r,'Cross')-basis(r,k) for r in paired]
        paths[k]=dict(full=len(filled),incomplete=len(valid)-len(filled),maker=len(maker),
                      all_passive=sum(D(r['paths'][k]['maker'])==SIZE[r['coin']] for r in maker),
                      fraction=mean([float(D(r['paths'][k]['maker'])/SIZE[r['coin']]) for r in valid]),
                      misses=sum(not done(r,k) and done(r,'Cross') for r in valid),
                      recovered=sum(done(r,k) and not done(r,'Cross') for r in valid),
                      comparable=len(paired),savings_bp=mean(advantage),
                      wins=sum(x>1e-9 for x in advantage),losses=sum(x< -1e-9 for x in advantage),
                      common_cost_bp=mean([basis(r,k) for r in matched]),
                      common_fees_bp=mean([basis(r,k,'fees') for r in matched]),
                      worst_bp=min(advantage,default=None))
    return dict(scheduled=len(rows),usable=len(valid),matched=len(matched),
                skipped=dict(Counter(r['reason'] for r in rows if r['reason'])),
                joined=sum(r['joined'] for r in valid),
                any_at=sum(D(r['at'])>0 for r in valid),
                any_through=sum(D(r['through'])>0 for r in valid),
                late=sum(D(r['late'])>0 for r in valid),paths=paths)


def summarize(rows):
    require(len(rows)==COUNT*4,'incomplete replay')
    total=results(rows)
    groups={c:{side:results([r for r in rows if r['coin']==c and r['side']==side])
               for side in SIDES} for c in COINS}
    # One-way engineering screen for additional study, never a deployment decision.
    queue=total['paths']['Queue']
    checks=dict(coverage=total['usable']>=.9*total['scheduled'],
                comparisons=total['matched']>=.80*total['scheduled'],
                no_new_misses=queue['misses']==0,
                savings=queue['savings_bp'] is not None and queue['savings_bp']>0,
                strict=total['paths']['Through']['savings_bp'] is not None and
                       total['paths']['Through']['savings_bp']>0,
                consistency=all((a['paths']['Queue']['savings_bp'] or 0)>0
                                for both in groups.values() for a in both.values()))
    return dict(total=total,groups=groups,checks=checks,further_study=all(checks.values()),
                approved_for_trading=False,signed=False,orders=0,paper_hours=0)
