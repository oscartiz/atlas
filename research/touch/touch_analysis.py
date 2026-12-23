"""Summarize public quote evidence without interpolating an outage or a missing exit."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from collections import Counter, defaultdict
from statistics import median
from math import ceil
import touch_feed as f
import touch_tape as tape


def audit(rows):
    f.require(rows and tape.check(rows),'empty or corrupt feed')
    prior=None
    ids=set()
    bases={}
    verified=[]
    for row in rows:
        p=row['payload']
        if prior:
            f.require(prior['after']==p['before'] and prior['t']<=p['start'],'unlinked quote cursor')
        elif row['seq']==1:
            f.require(p['before']==f.blank(),'invalid genesis')
        elif p['before']['session']:
            ids.add(p['before']['session'])
        for event in p['events']:
            if event[1]=='join':
                f.require(event[2] not in ids,'reused session')
                ids.add(event[2])
        base=p['base']
        if base:
            seq=base['seq']
            f.require((not bases or seq>=max(bases)) and
                      bases.setdefault(seq,base)==base,'different paper checkpoints')
        verified.append((row,f.replay(p)))
        prior=p
    return verified


def quantile(values,q):
    return sorted(values)[ceil(q*len(values))-1] if values else None


def summary(verified):
    """Only count observations which contain both new prices. Keep an explicit account gap."""
    f.require(verified,'no evidence')
    points,breaks,bases=[],[],{}
    channel=Counter()
    quotes=Counter()
    groups=defaultdict(list)
    lags=[]
    for row,paths in verified:
        p=row['payload']
        if p['base']:
            base=p['base']
            bases[str(base['seq'])]=base
        for event in p['events']:
            t,kind,*v=event
            channel[kind]+=1
            if kind=='quote':
                quotes[v[0]]+=1
                lags.append(t-v[1])
            if kind=='lost':
                f.require(event is p['events'][-1],'unsealed interruption')
        for x in paths:
            if breaks and breaks[-1]['next'] is None:
                breaks[-1]['next']=x['t']
            rec=dict(**x,seq=base['seq'] if x['metrics'] else None)
            points.append(rec)
            if x['metrics']:
                groups[rec['seq'],x['session']].append(rec)
        last_event=p['events'][-1]
        if last_event[1]=='lost':
            breaks.append(dict(t=last_event[0],reason=last_event[2],
                               before=points[-1]['t'] if points else None,next=None))
    use=[x for x in points if x['metrics']]
    thin=[x for x in use if x['metrics']['thin']]
    costs=[x['metrics']['cost'] for x in use if x['metrics']['cost'] is not None]
    drops=[]
    for (seq,sid),group in groups.items():
        eq=[x['metrics']['equity'] for x in group]
        if len(eq)>=3:
            low=eq.index(min(eq))
            drops.append(dict(seq=seq,t=group[low]['t'],session=sid,n=len(group),
                trough=eq[low],below_edges=min(eq[0],eq[-1])-eq[low],first=eq[0],last=eq[-1]))
    gaps=[b['t']-a['t'] for a,b in zip(points,points[1:])]
    delays=[x['t']-min(x['times']) for x in points]
    first,last=verified[0][0],verified[-1][0]
    end=last['payload']
    sessions=len(set(p['session'] for p in points))
    stats=dict(first=first['seq'],last=last['seq'],head=last['hash'],start=first['payload']['start'],
        end=end['t'],connected=bool(end['after']['session']),events=dict(channel),quotes=dict(quotes),
        sessions=sessions,pairs=len(points),accounts=len(bases),valuations=len(use),unpriced=len(points)-len(use),
        thin=len(thin),thin_by_coin=dict(Counter(c for x in thin for c in x['metrics']['thin'])),
        alerts=sum(bool(x['metrics']['alerts']) for x in use),costed=len(costs),
        median_cost=median(costs) if costs else None,maximum_cost=max(costs,default=None),
        worst_drawdown=max((x['metrics']['drawdown'] for x in use),default=None),
        median_latency=median(lags) if lags else None,latency_p95=quantile(lags,.95),
        pair_age_max=max(delays,default=None),max_gap=max(gaps,default=None),
        widest_dip=max(drops,key=lambda z:z['below_edges'],default=None),
        approved_for_trading=False,paper_hours=0,orders_sent=0)
    return dict(stats=stats,points=points,accounts=bases,interruptions=breaks)


def inspect(rows):
    return summary(audit(rows))


def current(view,now):
    s=view['stats']
    pts=view['points']
    if not s['connected'] or not pts or not 0<=now-s['end']<=12000:
        return 'Feed unavailable'
    last=pts[-1]
    if not 0<=now-last['t']<=12000 or any(x['t']>=last['t'] for x in view['interruptions']):
        return 'Waiting for fresh quotes'
    if not last['metrics'] or not f.account_ok(view['accounts'][str(last['seq'])],now,last['times']):
        return 'Account unavailable'
    if last['metrics']['alerts']:
        return 'Review risk limits'
    return 'Insufficient size' if last['metrics']['thin'] else 'Observing'

