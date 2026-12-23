"""A fixed comparative risk and return test. No change to the enrolled workers."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import ceil
from statistics import fmean
import json
import sys

import basket_check
from basket_diagnostics import attribution
from cohort import lower_bound
from history import DAY,canonical,digest,load,now,save
import leg_check
import leg_data as d
import leg_engine
import residual_search as search
import residual_transfer as prior
from residual_model import check
import spread_analysis
import spread_data as earlier
import spread_engine as e
import spread_study as original


def half(points):
    """The same calendar and rank choices, scaling only the gross target."""
    output={}
    for day,p in points.items():
        weights={c:.5*w for c,w in p['policies'][e.NAME].items()}
        point=dict(p,policies={**p['policies'],e.NAME:weights})
        del point['id']
        point['id']=digest(point)[:20]
        output[day]=point
    return output


def open_gross(trace,start,end):
    # The final mark at an open timestamp includes any same-timestamp fills.
    by_time={x['t']:x['gross'] for x in trace if x['kind']=='mark'}
    return fmean(by_time[t] for t in range(start,end,e.INTERVAL))


def tail(daily):
    """Positive values are losses. Use the ceiling for a fractional day count."""
    n=ceil(len(daily)/20)
    return -fmean(sorted(daily)[:n])


def run_path(data,points,precision,policy,stress=1,delay=0,exit_delay=0):
    if policy==d.CANDIDATE:
        r,trace=leg_engine.simulate(data,points,e.NAME,precision,60,stress,delay,exit_delay)
        audit=leg_check.verify(data,points,r,trace,precision,60,delay=delay,exit_delay=exit_delay)
        money=basket_check.verify(trace,r,precision,stress)
        check(audit['fills']==money['fills'] and audit['settlements']==money['settlements']
              and audit['signals']==len(points) and audit['days']==len(r['daily']),
              'independent checks disagree')
        episodes,assets=attribution(trace,r)
        best=max([0.]+[x['net'] for x in episodes])
        r=dict(**r,episodes=episodes,assets=assets,excluding_best=money['net_usd']-best,
               audit=audit,cash_ledger=money,trace=digest(trace))
    else:
        check(not exit_delay,'only the new exit can be delayed')
        name=e.NAME if policy in (d.PLAIN,d.SMALL) else policy
        signals=half(points) if policy==d.SMALL else points
        r,trace=original.replay(data,signals,precision,60,name,stress,delay)
        r['loss_exits']=0
    mean=open_gross(trace,r['curve'][0]['t'],r['curve'][-1]['t'])
    check(abs(mean-r.get('gross_mean_usd',mean))<1e-6,'inconsistent exposure')
    r.update(variant=policy,gross_mean_usd=mean,tail_loss=tail(r['daily']),
             worst_day=min(r['daily']),worst_episode=min([0.]+[x['net'] for x in r['episodes']]))
    return r,trace


def signals(panel):
    p=e.forecasts(panel,60)
    original.independently_check(panel,p,60)
    return p


def earlier_panel(data,skip):
    start=earlier.TEST+skip*7*DAY-60*DAY
    return {c:[b for b in bars if b['t']>=start] for c,bars in data.items()}


def development():
    saved,_=spread_analysis.read()
    first=earlier_panel(earlier.read()[0],0)
    seen={'Earlier DOGE group':(first,earlier.LOTS),
          'Later DOGE group':(original.aggregate(prior.read()),earlier.LOTS),
          'Later ATOM group':(original.aggregate(search.development()),d.LOTS)}
    result={}
    for label,(panel,lots) in seen.items():
        if label.startswith('Later'):
            panel={c:rows[(prior.FIRST-60)*3:] for c,rows in panel.items()}
        points=signals(panel)
        paths={}
        for policy in (d.PLAIN,d.SMALL,d.CANDIDATE):
            r,trace=run_path(panel,points,lots,policy)
            if policy==d.PLAIN and label=='Earlier DOGE group':
                prev=saved['result']['paths'][e.NAME][e.BASE]
                check(r['trace']==prev['trace'] and all(r[k]==prev[k] for k in
                      ('net','daily','fees','slippage','funding','trades','drawdown','halt')),
                      'the motivating result did not reproduce')
            if policy==d.PLAIN and label=='Later DOGE group':
                calibration=json.loads(earlier.BRIDGE.read_text())['eight_hour']
                check(r['trace']==calibration['trace'],'later timing comparison changed')
            paths[policy]=original.brief(r)
        result[label]=dict(panel=digest(panel),signals=digest(list(points.values())),
                           weeks=len(points),start=points[60]['asof'],paths=paths)
        print(label,[(n,round(r['net']*100,3),round(r['drawdown']*100,3),r['loss_exits'])
                     for n,r in paths.items()],flush=True)
    return dict(code=search.fingerprint(d.FILES),known=result,approved_for_trading=False)


def verify_development():
    x=json.loads(d.DEVELOPMENT.read_text())
    return (x['id']==digest([x['time'],x['result']]) and
            x['result']['code']==search.fingerprint(d.FILES) and
            x['time']>=json.loads(earlier.REPORT.read_text())['time'] and
            (not d.PLAN.exists() or x['time']<=json.loads(d.PLAN.read_text())['time']))


def known():
    result=development()
    if d.DEVELOPMENT.exists():
        check(verify_development() and json.loads(d.DEVELOPMENT.read_text())['result']==result,
              'development audit changed')
    else:
        check(not d.PLAN.exists() and not d.CACHE.exists(),'late development')
        t=now()
        with d.DEVELOPMENT.open('x') as f:
            f.write(canonical(dict(time=t,id=digest([t,result]),result=result)))
    return result


def assess(paths,stress,omissions,complete):
    check(set(paths)=={d.CANDIDATE,*d.REFS} and set(stress)=={s[0] for s in d.SCENARIOS[1:]}
          and set(omissions)==set(d.LOTS)-{'BTC'},'incomplete comparisons')
    base,orig,small=(paths[k] for k in (d.CANDIDATE,d.PLAIN,d.SMALL))
    comparisons={}
    periods=[]
    if complete:
        check(len(base['daily'])==273,'wrong evaluation duration')
        eq=base['curve']
        periods=[eq[i+91]['equity']/eq[i]['equity']-1 for i in (0,91,182)]
        for name in d.REFS:
            xs=[x-y for x,y in zip(base['daily'],paths[name]['daily'],strict=True)]
            comparisons[name]=dict(excess=fmean(xs),lower=lower_bound(xs,d.INFERENCE),
                                   delta=base['sharpe']-paths[name]['sharpe'])
    risk=dict(coverage=complete,intervention=base['loss_exits']>0,
              limits=all(not (x['halt'] or x['breaches'] or x['volume']['unsupported'])
                         for x in (base,*stress.values())),
              drawdown=base['drawdown']<orig['drawdown'],tail=base['tail_loss']<orig['tail_loss'],
              net=base['net']>=orig['net'],smaller_drawdown=base['drawdown']<=small['drawdown'],
              smaller_net=base['net']>=small['net'])
    strategy=dict(expectancy=base['net']>0 and (base['expectancy'] or 0)>0,
                  count=base['trades']>=20,stress=all(x['net']>0 for x in stress.values()),
                  concentration=base['excluding_best']>0,
                  omissions=all(r['net']>0 for r in omissions.values()),
                  periods=complete and sum(p>0 for p in periods)>=2,
                  sharpe=all(base['sharpe']>paths[name]['sharpe'] for name in d.REFS),
                  inference=complete and all(x['lower']>0 for x in comparisons.values()))
    return dict(risk=risk,strategy=strategy,comparisons=comparisons,periods=periods,
                passes_screen=all(risk.values()) and all(strategy.values()))


def evaluate(data,meta):
    coverage=meta['coverage']
    common=dict(lock=meta['lock'],history=meta['source'],coverage=digest(meta),
                approved_for_trading=False,credited_paper_hours=0,weeks=coverage['usable_weeks'])
    if coverage['usable_weeks']<13:
        return dict(**common,risk=dict(coverage=False),strategy={},passes_screen=False),{}
    panel=earlier_panel(data,coverage['skip_weeks'])
    points=signals(panel)
    check(len(points)==coverage['usable_weeks'],'incomplete forecast calendar')
    paths,stress,omissions={},{},{}
    evidence=dict(points=list(points.values()),events={})
    for name in (d.CANDIDATE,*d.REFS):
        r,trace=run_path(panel,points,d.LOTS,name)
        paths[name]=r
        if name in (d.CANDIDATE,d.PLAIN,d.SMALL):
            evidence['events'][name]=trace
    for label,mult,lag,wait in d.SCENARIOS[1:]:
        r,trace=run_path(panel,points,d.LOTS,d.CANDIDATE,mult,lag,wait)
        stress[label]=r
        evidence['events'][label]=trace
    for removed in list(d.LOTS)[1:]:
        lots={k:v for k,v in d.LOTS.items() if k!=removed}
        subset={k:panel[k] for k in lots}
        r,_=run_path(subset,signals(subset),lots,d.CANDIDATE)
        omissions[removed]=original.brief(r)
    return dict(**common,start=points[60]['asof'],end=earlier.END,paths=paths,stress=stress,
                omissions=omissions,**assess(paths,stress,omissions,coverage['complete'])),evidence


def run():
    check(verify_development(),'missing comparator history')
    data,meta=d.read()
    result,events=evaluate(data,meta)
    result['trace']=digest(events)
    if d.EVENTS.exists():
        check(result['trace']==digest(load(d.EVENTS)),'trace mismatch')
    else:
        check(not d.REPORT.exists(),'missing saved events')
        save(d.EVENTS,events)
    if d.REPORT.exists():
        x=json.loads(d.REPORT.read_text())
        check(x['result']==result and x['time']>=meta['frozen']
              and x['id']==digest([x['time'],result]),'results changed')
    else:
        t=now()
        with d.REPORT.open('x') as f:
            f.write(canonical(dict(time=t,id=digest([t,result]),result=result)))
    print(result['risk'],result['strategy'])
    for k,v in {**result.get('paths',{}),**result.get('stress',{})}.items():
        print(k,round(100*v['net'],3),round(100*v['drawdown'],3),round(100*v['tail_loss'],4),
              round(v['sharpe'],3),v['trades'],v['loss_exits'])
    return result


if __name__=='__main__':
    if sys.argv[1:]==['known']:
        known()
    elif len(sys.argv)==1:
        run()
    else:
        raise SystemExit('usage: python3 research/leg/leg_study.py [known]')
