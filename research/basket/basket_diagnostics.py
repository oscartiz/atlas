"""Descriptive evaluation of held-out forecasts and reconstructed closed episodes."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from collections import defaultdict
from math import isclose
from statistics import fmean,correlation
import json

from basket_data import ASSETS,START,END,read
from basket_model import NAME,FLOOR,GROSS,spread
from basket_study import REPORT,TRACE,locked
from history import DAY,HOUR,EVIDENCE,canonical,digest,load,write

OUT=EVIDENCE/'basket-diagnostics.json'


def ranks(values):
    return [sum(x<y for x in values)+(sum(x==y for x in values)+1)/2 for y in values]


def weeks(data,forecasts,signals):
    """No final, incomplete horizon. These constant-quantity outcomes exclude stops."""
    if len(forecasts)!=len(signals):
        raise ValueError('unmatched schedule')
    result=[]
    for p,signal in zip(forecasts,signals,strict=True):
        d=p['day']
        t=START+d*DAY+4*HOUR
        if signal['id']!=p['id'] or signal['t']!=t or signal['weights']!=p['policies'][NAME]:
            raise ValueError('decision reference mismatch')
        predicted=p['scores']
        eligible=p['eligible']
        target=spread(predicted,eligible)
        row=dict(t=t,id=p['id'],scores=predicted,eligible=eligible,target=signal['weights'],
                 veto=signal['veto'],reason=p['reason'],votes=p['support'],spread=p['spread'],
                 active=bool(signal['weights']) and not signal['veto'],outcomes=None,
                 information_coefficient=None,raw_spread=None)
        if t+7*DAY<END and len(eligible)>=4:
            actual={}
            for c in eligible:
                i=d*6+1
                b=data[c]
                start,end=b[i],b[i+42]
                if start['t']!=t or end['t']!=t+7*DAY:
                    raise ValueError('wrong weekly horizon')
                flow=sum(r['c']*sum(r['rates']) for r in b[i:i+42])
                actual[c]=(end['o']-start['o']-flow)/start['o']
            row['outcomes']=actual
            a,b=ranks([predicted[c] for c in eligible]),ranks([actual[c] for c in eligible])
            if len(set(a))>1 and len(set(b))>1:
                row['information_coefficient']=correlation(a,b)
            if target:
                row['raw_spread']=sum(w*actual[c] for c,w in target.items())*2/GROSS
        result.append(row)
    return result


def attribution(trace,summary):
    """Cash-flow attribution for full position episodes, keeping trading costs separate."""
    by_coin=defaultdict(lambda:dict(gross=0.,fees=0.,slip=0.,funding=0.,net=0.,episodes=0))
    active={}
    episodes=[]
    for row in trace:
        if row['kind'] not in ('fill','funding'):
            continue
        c=row['coin']
        totals=by_coin[c]
        if row['kind']=='funding':
            if c not in active or not isclose(row['qty'],active[c]['qty'],abs_tol=1e-9):
                raise ValueError('unmatched funding quantity')
            active[c]['funding']+=row['usd']
            continue
        qty=row['qty']
        x=active.setdefault(c,dict(coin=c,side='long' if qty>0 else 'short',opened=row['t'],
                                   qty=0.,gross=0.,fees=0.,slip=0.,funding=0.))
        old=x['qty']
        x['qty']+=qty
        x['gross']-=qty*row['ref']
        x['fees']+=row['fee']
        x['slip']+=qty*(row['px']-row['ref'])
        if abs(x['qty'])<=1e-9:
            x.pop('qty')
            x.update(closed=row['t'],reason=row['reason'],net=x['gross']-x['fees']-x['slip']+x['funding'])
            episodes.append(x)
            del active[c]
            totals['episodes']+=1
            for k in ('gross','fees','slip','funding','net'):
                totals[k]+=x[k]
        elif old*x['qty']<0:
            raise ValueError('reversal omitted flat fill')
    if active or len(episodes)!=summary['trades']:
        raise ValueError('incomplete episode history')
    for k,key,scale in [('gross','price_pnl',1),('fees','fees',1),('slip','slippage',1),
                        ('funding','funding',1),('net','net',10000)]:
        if not isclose(sum(x[k] for x in episodes),summary[key]*scale,abs_tol=.00001):
            raise ValueError(f'episode {k} does not reconcile')
    return episodes,dict(sorted(by_coin.items()))


def forecast_stats(rows):
    measured=[r for r in rows if r['raw_spread'] is not None]
    ic=[r['information_coefficient'] for r in rows if r['information_coefficient'] is not None]
    def group(group):
        vals=[r['raw_spread'] for r in group]
        return dict(n=len(vals),mean=fmean(vals) if vals else None,
                    above_cost=sum(x>FLOOR for x in vals),positive=sum(x>0 for x in vals))
    return dict(rank_weeks=len(ic),mean_rank_correlation=fmean(ic) if ic else None,
                high_agreement=group([r for r in measured if r['votes']>=5]),
                low_agreement=group([r for r in measured if r['votes']<5]))


def run():
    plan=locked()
    data=read()
    report=json.loads(REPORT.read_text())
    traces=load(TRACE)
    if report['lock']!=plan['id'] or report['record']!=digest(traces) or report['data']!=digest(data):
        raise ValueError('wrong study evidence')
    trace=traces['events']
    signals=[x for x in trace if x['kind']=='signal']
    w=weeks(data,traces['predictions'],signals)
    episodes,breakdown=attribution(trace,report['rows'][0])
    result=dict(report_sha256=digest(report),weekly=w,forecasts=forecast_stats(w),
                wins=sum(x['net']>0 for x in episodes),positions=episodes,contribution=breakdown,
                approved_for_trading=False)
    if OUT.exists():
        if OUT.read_text()!=canonical(result):
            raise ValueError('diagnostic replay mismatch')
    else:
        write(OUT,canonical(result).encode())
    print(result['forecasts'],len(episodes),result['wins'])
    return result


if __name__=='__main__':
    run()
