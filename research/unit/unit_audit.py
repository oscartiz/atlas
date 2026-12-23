"""Tie the frozen hedge simulator's events to input bars and the pooled daily paths.

The separate Decimal replay checks aggregate cash flows. This pass also tests
whether the decision, mark and settlement sequence belongs to these inputs.
The collateral split is a diagnostic assumption. Four-hour turnover is only
a warning about fill plausibility and cannot establish available book depth.
"""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import floor,isfinite

from history import HOUR,BAR,DAY,digest
import pair_model


def check(ok,msg):
    if not ok:
        raise ValueError(msg)


def same(value,expected,msg,tol=1e-6):
    check(type(value) in (float,int) and isfinite(value) and abs(value-expected)<=tol,msg)


def audit(bars,points,policy,first,end,events,summary,decimals,stress):
    """Read only the supplied history. Count one exposure breach per sampled mark."""
    try:
        return _audit(bars,points,policy,first,end,events,summary,decimals,stress)
    except (KeyError,IndexError,TypeError,OverflowError,ZeroDivisionError,AttributeError) as exc:
        raise ValueError('Invalid transfer trace or source data') from exc


def _audit(bars,points,policy,first,end,events,summary,decimals,stress):
    check(type(decimals) is int and 0<=decimals<=8 and type(stress) in (int,float)
          and stress in (1,2),'Invalid precision or cost multiple')
    check(0<=first<end<=len(bars)//6 and policy==summary['name'],'Window or policy mismatch')
    start=bars[6*first]['t']
    check(start%DAY==0 and len(summary['curve'])==end-first+1 and
          len(summary['daily'])==end-first and summary['curve'][0]==dict(t=start,equity=10000),
          'Invalid starting curve or daily count')
    stream=iter(events)
    scale=10**decimals
    lots=fills=settlements=stops=0
    spot_cash,min_spot=3500.,3500.
    perp_cash,min_perp=6500.,6500.
    equity=peak=previous=10000.
    peak_gross=max_share=0.
    filled_bars=zero_volume=over_volume=0
    breaches=dict(open=0,post_fill=0,close=0)
    halted=exit_due=False

    def take(kind,t):
        e=next(stream,None)
        check(e is not None and e['kind']==kind and e['t']==t,f'Expected {kind} at {t}')
        if kind in ('mark','fill'):
            check(e['spot']==spot and e['perp']==perp,'Price differs from source candle')
        return e

    def mark(phase):
        nonlocal min_perp,peak_gross,equity,peak,day_stop,halted
        e=take('mark',t)
        long=lots/scale*spot
        short=lots/scale*perp
        margin=perp_cash-short
        min_perp=min(min_perp,margin)
        same(e['equity'],spot_cash+long+margin,'Segregated equity mismatch')
        equity=e['equity']
        peak=max(peak,equity)
        day_stop |= equity<=previous*.98
        halted |= 1-equity/peak>=.08
        gross=long+short
        peak_gross=max(peak_gross,gross)
        if gross>4600 or gross>.5*equity or max(long,short)>.25*equity:
            breaches[phase]+=1

    def adjust(target,reason):
        nonlocal lots,spot_cash,perp_cash,min_spot,volume,fills
        while lots!=target:
            e=take('fill',t)
            change=round(e['dq']*scale)
            q=change/scale
            check(e['reason']==reason and q==e['dq'] and change*(target-lots)>0
                  and abs(change)<=abs(target-lots),'Unexplained fill or incorrect lot')
            side=1 if change>0 else -1
            sp=spot*(1+side*.0004*stress)
            pp=perp*(1-side*.0002*stress)
            same(e['spot_px'],sp,'Spot cost mismatch',1e-10)
            same(e['perp_px'],pp,'Perpetual cost mismatch',1e-10)
            check(abs(q)*max(sp,pp)<=2400+1e-8,'Oversized order')
            spot_cash-=q*sp+abs(q)*sp*.0007*stress
            perp_cash+=q*pp-abs(q)*pp*.00045*stress
            min_spot=min(min_spot,spot_cash)
            lots+=change
            volume+=abs(q)
            fills+=1
            mark('post_fill')

    for i in range(first*6,end*6):
        b=bars[i]
        d,k=divmod(i,6)
        t=start+(i-6*first)*BAR
        check(b['t']==b['spot']['t']==b['perp']['t']==t and len(b['rates'])==4,
              'Unaligned source history')
        volume=0.
        if k==0:
            day_stop=False
        spot,perp=b['spot']['o'],b['perp']['o']
        mark('open')
        if lots and (exit_due or day_stop or halted or abs(perp/spot-1)>.015):
            adjust(0,'Risk exit')
            day_stop=True
            stops+=1
        cap=floor(min(4600,.5*equity)*.98/(spot+perp)*scale)
        cap=min(cap,floor(.98*.25*equity/max(spot,perp)*scale))
        if lots>max(cap,0):
            adjust(max(0,cap),'Exposure reduction')
        if k==1:
            e=take('decision',t)
            point=points[d] if d in points else points[str(d)]
            check(e['policy']==policy and point['asof']==t-BAR and
                  point['last_label_before']==t-DAY and
                  e['forecast']==point['id']==digest({k:v for k,v in point.items() if k!='id'})[:16],
                  'Unlinked forecast or decision time')
            active,reason=pair_model.decide(policy,point,bool(lots))
            if day_stop or halted or abs(perp/spot-1)>.005:
                active,reason=False,'Risk veto'
            target=0
            if active:
                target=floor(min(.17*equity,1900)/max(spot,perp)*scale)
                if lots and abs(target-lots)*max(spot,perp)/scale<.04*equity:
                    target=lots
                if not lots and target/scale*min(spot,perp)<12:
                    target=0
            check(e['reason']==reason and e['target']==target/scale,'Decision mismatch')
            adjust(target,reason)
        for n,rate in enumerate(b['rates'],1):
            check(type(rate) in (float,int) and abs(rate)<=.005,'Missing or invalid funding')
            if lots:
                e=take('funding',t+n*HOUR)
                proxy=spot if n<4 else b['spot']['c']
                check(e['unpublished'] is False and e['rate']==rate and e['oracle']==proxy,
                      'Wrong settlement source')
                paid=lots/scale*proxy*rate
                same(e['usd'],paid,'Funding amount mismatch')
                perp_cash+=paid
                settlements+=1
        t+=BAR
        spot,perp=b['spot']['c'],b['perp']['c']
        mark('close')
        if i==end*6-1:
            adjust(0,'Terminal close')
        exit_due=bool(lots and (day_stop or halted or abs(perp/spot-1)>.015))
        if k==5:
            row=summary['curve'][d-first+1]
            check(row['t']==t and row['equity']==equity,'Closing curve mismatch')
            same(summary['daily'][d-first],equity/previous-1,'Daily return mismatch',1e-12)
            previous=equity
        if volume:
            filled_bars+=1
            available=min(b['spot']['v'],b['perp']['v'])
            check(isfinite(available) and available>=0,'Invalid volume')
            if available:
                max_share=max(max_share,volume/available)
            else:
                zero_volume+=1
            over_volume+=int(volume>available)
    sentinel=object()
    check(lots==0 and next(stream,sentinel) is sentinel,'Open hedge or trailing events')
    check(summary['halt']==halted and summary['risk_exits']==stops,'Stop history mismatch')
    same(summary['net'],equity/10000-1,'Net return mismatch',1e-10)
    return dict(breaches=sum(breaches.values()),by_phase=breaches,peak_gross=peak_gross,
                min_spot_cash=min_spot,min_perp_equity=min_perp,paired_fills=fills,
                settlements=settlements,filled_bars=filled_bars,
                max_nonzero_volume_fraction=max_share,zero_volume_fill_bars=zero_volume,
                above_volume_fill_bars=over_volume)
