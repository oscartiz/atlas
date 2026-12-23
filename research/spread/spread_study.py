"""One fixed earlier-time replication of a previously successful benchmark."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from collections import Counter
from fractions import Fraction
from statistics import fmean
import json
import sys

import basket_check
from basket_diagnostics import attribution
from cohort import lower_bound
from history import EVIDENCE,DAY,digest,now,canonical,save,load
from residual_model import check
import residual_sensitivity as sensitivity
import residual_transfer as previous
import spread_data as d
import spread_engine as e
import spread_check

CASES=((e.BASE,1,0),(e.DOUBLE,2,0),(e.LATE,1,1))


def independently_check(data,points,first):
    """Cross-check ranks, abstentions and endpoints without the allocation helper."""
    start=data['BTC'][0]['t']
    check(list(points)==list(range(first,len(data['BTC'])//3,7)),'weekly clock')
    for day,p in points.items():
        cutoff=start+day*DAY
        tail={c:bars[(day-60)*3:3*day] for c,bars in data.items()}
        check(cutoff==p['asof']==p['last_label'] and digest(tail)==p['source']
              and p['id']==digest({k:v for k,v in p.items() if k!='id'})[:20],'unbound signal')
        inputs={}
        for c,bars in tail.items():
            recent=bars[-21:]
            check(recent[0]['t']==cutoff-7*DAY and recent[-1]['t']+d.STEP==cutoff
                  and len(recent)==21 and all(len(x['rates'])==8 for x in recent),
                  'incomplete ranking week')
            if sum(b['v']*b['c'] for b in recent)>=14_000_000:
                inputs[c]=sum(Fraction(str(rate)) for b in recent for rate in b['rates'])
        target={}
        usable='BTC' in inputs and len(inputs)>=5
        if usable:
            inputs.pop('BTC')
            buy=[c for c,x in inputs.items() if sum(v<=x for v in inputs.values())<=2]
            sell=[c for c,x in inputs.items() if sum(v>=x for v in inputs.values())<=2]
            if len(buy)==len(sell)==2:
                target={**dict.fromkeys(buy,.03),**dict.fromkeys(sell,-.03)}
        check(set(p['policies'])=={e.NAME,*d.CONTROLS} and p['policies'][e.NAME]==target
              and p['reason']==('Ranked' if target else 'Tie' if usable else 'Liquidity'),
              'independent forecast disagrees')


def replay(data,points,precision,first,name,stress=1,delay=0):
    s,trace=e.simulate(data,points,name,precision,first,stress,delay)
    audit=spread_check.verify(data,points,s,trace,precision,first,delay=delay)
    money=basket_check.verify(trace,s,precision,stress)
    check(audit['fills']==money['fills'] and audit['settlements']==money['settlements']
          and audit['signals']==len(points) and audit['days']==len(s['daily']),
          'cash or event check disagrees')
    trades,assets=attribution(trace,s)
    best=max([0.]+[x['net'] for x in trades])
    return dict(**s,episodes=trades,assets=assets,cash_ledger=money,audit=audit,
                excluding_best=money['net_usd']-best,trace=digest(trace)),trace


def brief(r):
    return {k:v for k,v in r.items() if k not in ('episodes','assets','daily','curve')}


def aggregate(data):
    """Produce comparable eight-hour observations from the previously seen four-hour bars."""
    out={}
    for c,bars in data.items():
        check(len(bars)%2==0,'uneven bars')
        rows=[]
        for x,y in zip(bars[::2],bars[1::2],strict=True):
            check(y['t']==x['t']+d.STEP//2,'gap in conversion')
            rows.append(dict(t=x['t'],o=x['o'],h=max(x['h'],y['h']),l=min(x['l'],y['l']),
                             c=y['c'],v=x['v']+y['v'],rates=x['rates']+y['rates']))
        out[c]=rows
    return out


def bridge():
    data=previous.read()
    old=previous.points(data)
    original=json.loads(previous.RESULT.read_text())['result']['paths'][e.NAME]
    delayed=sensitivity.read()['transfer']['cases']['Delayed execution'][e.NAME]
    merged=aggregate(data)
    points=e.forecasts(merged,previous.FIRST)
    independently_check(merged,points,previous.FIRST)
    current,_=replay(merged,points,d.LOTS,previous.FIRST,e.NAME)
    changes=[]
    for day,x in points.items():
        before=old[day]['policies'][e.NAME]
        after=x['policies'][e.NAME]
        if before!=after:
            changes.append(dict(t=x['asof'],before=before,after=after))
    output=dict(source=digest(data),merged=digest(merged),weeks=len(points),changed=changes,
                original=brief(original),same_entry=brief(delayed),eight_hour=brief(current),
                approved_for_trading=False)
    if d.BRIDGE.exists():
        check(json.loads(d.BRIDGE.read_text())==output,'calibration replay changed')
    else:
        check(not d.PLAN.exists() and not d.CACHE.exists(),'late calibration')
        with d.BRIDGE.open('x') as f:
            f.write(canonical(output))
    print('Changed targets',len(changes),'of',len(points))
    for row in (original,delayed,current):
        print(row['net'],row['sharpe'],row['trades'])
    return output


def assess(paths,omissions,complete):
    check(set(paths)=={e.NAME,*d.CONTROLS} and set(omissions)==set(d.LOTS)-{'BTC'}
          and all(set(cases)=={x[0] for x in CASES} for cases in paths.values()),'missing scenarios')
    candidate=paths[e.NAME]
    base=candidate[e.BASE]
    groups=[]
    comparisons={}
    if complete:
        check(len(base['daily'])==273,'wrong duration')
        curve=base['curve']
        groups=[curve[i+91]['equity']/curve[i]['equity']-1 for i in (0,91,182)]
        for ref in d.CONTROLS:
            benchmark=paths[ref][e.BASE]
            diff=[x-y for x,y in zip(base['daily'],benchmark['daily'],strict=True)]
            comparisons[ref]=dict(mean=fmean(diff),lower=lower_bound(diff,d.INFERENCE),
                                  delta=base['sharpe']-benchmark['sharpe'])
    checks=dict(coverage=complete,expectancy=base['net']>0 and (base['expectancy'] or 0)>0,
        count=base['trades']>=20,stress=candidate[e.DOUBLE]['net']>0 and candidate[e.LATE]['net']>0,
        risk=all(not (p['halt'] or p['breaches'] or p['volume']['unsupported']) for p in candidate.values()),
        periods=complete and sum(v>0 for v in groups)>=2,concentration=base['excluding_best']>0,
        omissions=all(v['net']>0 for v in omissions.values()),
        sharpe=all(base['sharpe']>paths[r][e.BASE]['sharpe'] for r in d.CONTROLS),
        inference=complete and all(v['lower']>0 for v in comparisons.values()))
    return dict(checks=checks,periods=groups,comparisons=comparisons,passes_screen=all(checks.values()))


def evaluate(data,meta):
    coverage=meta['coverage']
    common=dict(lock=meta['lock'],coverage=digest(meta),history=meta['source'],
                approved_for_trading=False,credited_paper_hours=0,weeks=coverage['usable_weeks'])
    if coverage['usable_weeks']<13:
        return dict(**common,checks=dict(coverage=False),passes_screen=False),{}
    first=60
    cutoff=d.TEST+coverage['skip_weeks']*7*DAY
    panel={c:[b for b in bars if b['t']>=cutoff-first*DAY] for c,bars in data.items()}
    points=e.forecasts(panel,first)
    independently_check(panel,points,first)
    check(len(points)==coverage['usable_weeks'] and points[first]['asof']==cutoff,'incomplete sample')
    paths={}
    events=dict(signals=list(points.values()),traces={})
    for name in (e.NAME,*d.CONTROLS):
        paths[name]={}
        for label,stress,delay in CASES:
            row,trace=replay(panel,points,d.LOTS,first,name,stress,delay)
            paths[name][label]=row if label==e.BASE or name==e.NAME else brief(row)
            if name==e.NAME:
                events['traces'][label]=trace
    omissions={}
    for removed in list(d.LOTS)[1:]:
        lots={c:p for c,p in d.LOTS.items() if c!=removed}
        subset={c:panel[c] for c in lots}
        reduced=e.forecasts(subset,first)
        independently_check(subset,reduced,first)
        row,_=replay(subset,reduced,lots,first,e.NAME)
        omissions[removed]=dict(**brief(row),decisions=digest(list(reduced.values())))
    return dict(**common,first=cutoff,end=d.END,paths=paths,omissions=omissions,
                decisions=dict(Counter(p['reason'] for p in points.values())),
                **assess(paths,omissions,coverage['complete'])),events


def run():
    data,meta=d.read()
    result,events=evaluate(data,meta)
    result['trace']=digest(events)
    if d.EVENTS.exists():
        check(digest(load(d.EVENTS))==result['trace'],'execution evidence changed')
    else:
        check(not d.REPORT.exists(),'missing existing trace')
        save(d.EVENTS,events)
    if d.REPORT.exists():
        row=json.loads(d.REPORT.read_text())
        check(row['time']>=meta['frozen'] and row['result']==result and
              row['id']==digest([row['time'],result]),'study replay changed')
    else:
        stamp=now()
        with d.REPORT.open('x') as f:
            f.write(canonical(dict(time=stamp,id=digest([stamp,result]),result=result)))
    print('Weeks',result['weeks'],'checks',result['checks'])
    for label,scenarios in result.get('paths',{}).items():
        r=scenarios[e.BASE]
        print(label,round(100*r['net'],4),round(r['sharpe'],3),round(100*r['drawdown'],3),
              r['trades'],r['halt'])
    return result


if __name__=='__main__':
    if sys.argv[1:]==['bridge']:
        bridge()
    elif len(sys.argv)==1:
        run()
    else:
        raise SystemExit('usage: python3 research/spread/spread_study.py [bridge]')
