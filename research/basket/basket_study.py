"""Lock first, then score one cross-market study. No online trading integration."""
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
from datetime import UTC,datetime
import json
import sys
from basket_data import (frozen,read,validate,DATA,MANIFEST,ASSETS,PRECISION,START,END,WARM,DAYS)
from basket_model import NAME,CONTROLS,generate,TERMS,FLOOR,MEMBERS,SAMPLES
from basket_sim import simulate
from basket_check import verify
from cohort import lower_bound
from history import EVIDENCE,ROOT,DAY,canonical,digest,load,save,write,now

LOCK=EVIDENCE/'basket-lock.json'
REPORT=EVIDENCE/'basket-results.json'
TRACE=EVIDENCE/'basket-trace.json.gz'
SOURCES=('basket_data.py','basket_model.py','basket_sim.py','basket_study.py','basket_check.py',
         'history.py','market.py','model.py','cohort.py','risk.py')


def specification():
    registration=frozen()
    return dict(registration=registration['id'],code=digest({f:(ROOT/f).read_text() for f in SOURCES}),
                version='weekly-1',model=NAME,features=list(TERMS),members=MEMBERS,
                weeks_per_member=SAMPLES,minimum_votes=5,minimum_spread=FLOOR,
                liquidity='At least $1m/day using prior seven days. At least four eligible contracts.',
                controls=list(CONTROLS),execution='Rebalance every 7 days at 04 UTC. All portfolios share stops.',
                funding='Require complete grid. Hourly funding charged on each four-hour close proxy.',
                assumptions='One leg per position. 10 bp impact plus 4.5 bp taker. Both doubled in stress.',
                volume_check='Invalidate unsupported asset/bar volume. Show fills above 1% of volume.',
                timing_check='Delay exits triggered by a new opening gap by one bar as a separate sensitivity.',
                screen=registration['design']['criteria'],bootstrap=registration['design']['inference'],
                approved_for_trading=False)


def register():
    if any(p.exists() for p in (LOCK,TRACE,REPORT,DATA,MANIFEST)):
        raise FileExistsError('registration must precede data assembly and evaluation')
    s=specification()
    t=now()
    row=dict(spec=s,registered=t,id=digest([s,t]))
    write(LOCK,canonical(row).encode())
    print(row['id'],datetime.fromtimestamp(t/1000,UTC).isoformat())


def locked():
    row=json.loads(LOCK.read_text())
    if (row['spec']!=specification() or row['id']!=digest([row['spec'],row['registered']])
            or row['registered']<frozen()['created']):
        raise ValueError('basket implementation has changed')
    if MANIFEST.exists() and json.loads(MANIFEST.read_text())['collected']<=row['registered']:
        raise ValueError('expected registration before completed history')
    return row


def comparative(rows,stress,config):
    if tuple(r['name'] for r in rows)!=(NAME,*CONTROLS) or len(rows)!=1+config['comparisons']:
        raise ValueError('incorrect comparison set')
    base=rows[0]
    n=len(base['daily'])
    if (not n or any(len(r['daily'])!=n or r['stress']!=1 for r in rows)
            or stress['stress']!=2 or stress['name']!=NAME or len(stress['daily'])!=n):
        raise ValueError('unaligned tests')
    cfg=dict(block_days=config['block_days'],seed=config['seed'],draws=config['draws'],
             alpha=config['one_sided'],tests=config['comparisons'])
    comparisons={}
    for r in rows[1:]:
        excess=[x-y for x,y in zip(base['daily'],r['daily'],strict=True)]
        comparisons[r['name']]=dict(daily_mean=sum(excess)/n,lower=lower_bound(excess,cfg),
                                    sharpe_delta=base['sharpe']-r['sharpe'])
    checks=dict(positive_net=base['net']>0 and (base['expectancy'] or 0)>0,
                twenty_episodes=base['trades']>=20,
                stable=all(not x['halt'] and not x['breaches'] for x in (base,stress)),
                positive_stress=stress['net']>0,
                risk_adjusted_lead=all(c['sharpe_delta']>0 for c in comparisons.values()),
                positive_lower_bounds=all(c['lower']>0 for c in comparisons.values()))
    return comparisons,checks


def evaluate(data,plan):
    coverage=validate(data)
    if any(x['missing'] for x in coverage.values()):
        raise ValueError('historical funding incomplete. No valid performance result')
    points=dict(generate(data,WARM,DAYS))
    if len(points)!=52:
        raise ValueError('wrong decision count')
    results=[]
    audits={}
    traces={}
    for name,stress,delay in [(k,1,False) for k in (NAME,*CONTROLS)]+[(NAME,2,False),(NAME,1,True)]:
        row,trace=simulate(data,points,name,WARM,DAYS,stress,delay_gap_exit=delay)
        if (len(row['daily'])!=364 or row['curve'][0]['t']!=START+WARM*DAY
                or row['curve'][-1]['t']!=END):
            raise ValueError('incorrect scoring calendar')
        key='Delayed gap exits' if delay else name if stress==1 else 'Double costs'
        audits[key]=dict(**verify(trace,row,PRECISION,stress),trace=digest(trace))
        # Retain all model decisions, and the full cash and risk history of the
        # candidate. Controls and stress are regenerated and checked by hash.
        if key==NAME:
            traces['events']=trace
        results.append(row)
    traces['predictions']=[dict(day=d,**p) for d,p in points.items()]
    base=traces['events']
    signals=[x for x in base if x['kind']=='signal']
    checks_by_reason=Counter(p['reason'] for p in points.values())
    stats=dict(reasons=dict(checks_by_reason),scheduled=len(signals),
               blocked=sum(x['veto'] for x in signals),
               active=sum(bool(x['weights']) and not x['veto'] for x in signals))
    delayed=results.pop()
    cmp,checks=comparative(results[:-1],results[-1],plan['spec']['bootstrap'])
    checks['complete_grid']=True
    checks['observed_volume']=not any(r['volume']['unsupported'] for r in results)
    report=dict(lock=plan['id'],data=digest(data),coverage=coverage,first=START+WARM*DAY,end=END,
                assets=list(ASSETS),rows=results[:-1],stress=results[-1],gap_sensitivity=delayed,decisions=stats,
                checks=checks,comparisons=cmp,audits=audits,record=digest(traces),
                research_pass=all(checks.values()),approved_for_trading=False)
    return report,traces


def run():
    plan=locked()
    data=read()
    report,traces=evaluate(data,plan)
    if REPORT.exists() or TRACE.exists():
        if (canonical(report)!=REPORT.read_text() or digest(load(TRACE))!=report['record']):
            raise ValueError('historical paper reproduction mismatch')
    else:
        save(TRACE,traces)
        write(REPORT,canonical(report).encode())
    for r in report['rows']+[report['stress']]:
        print({k:v for k,v in r.items() if k not in ('curve','daily')})
    print(report['decisions'],report['checks'],report['comparisons'])
    return report


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif sys.argv[1:]==[]:
        run()
    else:
        raise SystemExit('usage: python3 research/basket/basket_study.py [register]')
