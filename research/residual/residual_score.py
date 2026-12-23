"""Predefined independent source checks, after-cost scoring and falsification."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import gzip
import json
from math import fsum,log,sqrt
from statistics import fmean
import sys

import basket_check
from basket_diagnostics import attribution
from cohort import lower_bound
from history import BAR,DAY,EVIDENCE,digest,now,load,canonical,write
from residual_model import check
from residual_engine import simulate
import residual_check
import residual_search as search
import residual_transfer as study
from residual_transfer import CONFIG,NAME,REFS,LOTS,TEST,END,FIRST,DAYS,RESULT,TRACE

INITIAL_LOCK=EVIDENCE/'residual-score-lock.json'
SCORE_LOCK=EVIDENCE/'residual-score-amendment.json'
STRESS='Double costs'
LAG='Delayed execution'
SCENARIOS=((NAME,1,0),(STRESS,2,0),(LAG,1,1))


def definition():
    original=json.loads(INITIAL_LOCK.read_text())
    prior=search.fingerprint(['evidence/residual-score-initial.txt'])['evidence/residual-score-initial.txt']
    spec=dict(plan=study.registered()['id'],code={'residual_score.py':prior},
                execution='One selected strategy, ten references, two sensitivities, eight omission tests',
                statistic='Cohort circular block percentile, 28 daily observations per block. Adjustment across all ten comparisons. Controls keep their stops.',
                publication='Retain candidate traces. Reproduce every control and omission from frozen inputs. No trading authority.')
    check(original['spec']==spec and original['id']==digest([original['created'],spec]),
          'original scoring lock changed')
    return dict(**{**spec,'code':search.fingerprint(['residual_score.py'])},initial=original['id'],
        amendment='Development parity only. Compare identical return-based formulas exactly. Also require independent decimal cash result within 0.000001 USD. Max observed difference below 0.0000000003 USD. No changed signals, transfer computations, controls or pass criteria.')


def register():
    check(not any(f.exists() for f in (SCORE_LOCK,study.DATA,study.COVERAGE,TRACE,RESULT)),
          'scoring registration window closed')
    spec=definition()
    t=now()
    with SCORE_LOCK.open('x') as f:
        f.write(canonical(dict(spec=spec,created=t,id=digest([t,spec]))))
    print('Scoring implementation',locked()['id'])


def locked():
    row=json.loads(SCORE_LOCK.read_text())
    check(row['spec']==definition() and row['id']==digest([row['created'],row['spec']])
          and row['created']>=json.loads(INITIAL_LOCK.read_text())['created']
          >=study.registered()['time'],'scoring implementation changed')
    if study.COVERAGE.exists():
        check(row['created']<json.loads(study.COVERAGE.read_text())['frozen'],'late scorer')
    return row


def verify_candidate(data,d,point):
    """Independent reconstruction of the selected weights from daily closes."""
    cutoff=data['BTC'][0]['t']+DAY*d
    check(point['asof']==point['last_label']==cutoff and point['id']==
          digest({k:v for k,v in point.items() if k!='id'})[:20],'wrong forecast identity')
    recent={c:b[(d-60)*6:d*6] for c,b in data.items()}
    check(d>=60 and digest(recent)==point['source'],'unexpected forecast sample')
    days={}
    returns={}
    vol={}
    liquid=[]
    for c,rows in recent.items():
        check(len(rows)==360 and all(x['t']==cutoff-(360-i)*BAR for i,x in enumerate(rows)),
              'input outside forecast clock')
        if sum(b['c']*b['v'] for b in rows[-42:])/7>=2_000_000:
            liquid.append(c)
        closes=[rows[6*j-1]['c'] for j in range(1,61)]
        days[c]=closes
        changes=[log(closes[j]/closes[j-1]) for j in range(4,60)]
        returns[c]=changes
        vol[c]=max(.015,sqrt(fsum((v-fmean(changes))**2 for v in changes)/55))
    names=sorted(set(liquid)-{'BTC'})
    target={}
    multiplier=1.
    fitted=0.
    if 'BTC' in liquid and len(names)>=4:
        norm=fsum(1/vol[c] for c in names)
        for c in names:
            is_short=fsum(days[c][-20:])/20<fsum(days[c])/60
            target[c]=-.12/(vol[c]*norm) if is_short else 0.
        path=[fsum(returns[c][i]*target[c] for c in names) for i in range(56)]
        fitted=sqrt(fsum((v-fmean(path))**2 for v in path)/55)
        if fitted>.003:
            multiplier=.003/fitted
        target={c:v*multiplier for c,v in target.items()}
    actual=point['policies'][NAME]
    check(set(actual)==set(target) and all(abs(v-actual[c])<1e-12 for c,v in target.items()),
          'volatility, direction or size differs from closed prices')
    check(set(point['policies'])=={NAME,*REFS} and all(
          sum(map(abs,w.values()))<=.12+1e-12 for w in point['policies'].values()),
          'missing reference or gross limit exceeded')
    return dict(eligible=names,volatility=fitted,scale=multiplier,estimates=vol,
                trend={c:fsum(x[-20:])/20/(fsum(x)/60)-1 for c,x in days.items() if c!='BTC'})


def calendar(data):
    forecasts=study.points(data)
    check(list(forecasts)==list(range(FIRST,DAYS,7)) and len(forecasts)==104,'forecast days')
    review=[verify_candidate(data,d,x) for d,x in forecasts.items()]
    return forecasts,review


def replay(data,signals,precision,name,stress=1,delay=0):
    summary,trace=simulate(data,signals,name,precision,FIRST,stress,delay)
    audit=residual_check.verify(data,signals,summary,trace,precision,FIRST,delay=delay)
    money=basket_check.verify(trace,summary,precision,stress)
    check(audit['fills']==money['fills'] and audit['settlements']==money['settlements']
          and audit['days']==728 and audit['signals']==104,'incomplete replay')
    trades,assets=attribution(trace,summary)
    curve=summary['curve']
    check(curve[0]['t']==TEST and curve[-1]['t']==END,'wrong result window')
    periods=[curve[j+182]['equity']/curve[j]['equity']-1 for j in range(0,728,182)]
    best=max([0.]+[x['net'] for x in trades])
    return dict(**summary,periods=periods,episodes=trades,assets=assets,excluding_best=money['net_usd']-best,
                trace=digest(trace),cash_ledger=money,observations=audit),trace


def compare(paths,omit,markets=study.FRESH):
    check(set(paths)=={NAME,*REFS,STRESS,LAG} and set(omit)==set(markets) and len(omit)==8,
          'missing comparisons')
    base=paths[NAME]
    tests={}
    for ref in REFS:
        other=paths[ref]
        excess=[x-y for x,y in zip(base['daily'],other['daily'],strict=True)]
        check(len(excess)==728,'wrong comparison length')
        tests[ref]=dict(mean=fmean(excess),lower=lower_bound(excess,CONFIG),
                        delta=base['sharpe']-other['sharpe'])
    checks=dict(expectancy=base['net']>0 and (base['expectancy'] or 0)>0,
        count=base['trades']>=20,robust=paths[STRESS]['net']>0 and paths[LAG]['net']>0,
        risk=all(not (paths[p]['halt'] or paths[p]['breaches'] or paths[p]['volume']['unsupported'])
                 for p in (NAME,STRESS,LAG)),
        periods=sum(x>0 for x in base['periods'])>=3,concentration=base['excluding_best']>0,
        omissions=all(x['net']>0 for x in omit.values()),
        sharpe=all(r['delta']>0 for r in tests.values()),
        inference=all(r['lower']>0 for r in tests.values()))
    return dict(comparisons=tests,checks=checks,passes_screen=all(checks.values()),
                approved_for_trading=False)


def evaluate(data,precision):
    signals,review=calendar(data)
    summaries={}
    traces={}
    for key,stress,delay in SCENARIOS:
        summaries[key],traces[key]=replay(data,signals,precision,NAME,stress,delay)
    for name in REFS:
        summaries[name],_=replay(data,signals,precision,name)
    omissions={}
    for removed in precision:
        if removed=='BTC':
            continue
        lots={c:p for c,p in precision.items() if c!=removed}
        subset={c:data[c] for c in lots}
        sig,_=calendar(subset)
        row,_=replay(subset,sig,lots,NAME)
        omissions[removed]={k:row[k] for k in ('net','sharpe','drawdown','trades','halt','breaches',
                                                'cash_ledger','observations','trace')}
        omissions[removed]['decisions']=digest(list(sig.values()))
    evidence=dict(signals=list(signals.values()),audits=review,events=traces)
    return summaries,omissions,evidence


def development():
    lock=locked()
    data=search.development()
    selection=json.loads(search.RESULT.read_text())['output']
    check(digest(data)==selection['source'],'unexpected development history')
    rows,omit,trace=evaluate(data,search.KNOWN)
    for i,(label,_,_) in enumerate(SCENARIOS):
        original=selection['trials'][NAME][i]
        row=rows[label]
        same_formula=row['net']*10000-max([0.]+[x['net'] for x in row['episodes']])
        check(all(original[k]==row[k] for k in ('net','trades','sharpe','drawdown','fees',
                  'slippage','funding','volume')) and original['excluding_best']==same_formula
                  and abs(row['excluding_best']-same_formula)<1e-6,'development winner changed')
    summary=dict(lock=lock['id'],source=digest(data),trace=digest(trace),
                 paths=rows,omit=omit,**compare(rows,omit,set(search.KNOWN)-{'BTC'}))
    output=EVIDENCE/'residual-development.json'
    if output.exists():
        check(digest(json.loads(output.read_text()))==digest(summary),'development replay changed')
    else:
        with output.open('x') as f:
            f.write(canonical(summary))
    print('Development screen',summary['checks'])
    return summary


def run():
    lock=locked()
    data=study.read()
    rows,omit,trace=evaluate(data,LOTS)
    result=dict(lock=lock['id'],source=digest(data),trace=digest(trace),paths=rows,omit=omit,
                **compare(rows,omit))
    if RESULT.exists():
        saved=json.loads(RESULT.read_text())
        check(saved['result']==result and digest(load(TRACE))==result['trace'] and
              saved['id']==digest([saved['created'],result]) and
              saved['created']>=json.loads(study.COVERAGE.read_text())['frozen'],'transfer result mismatch')
    else:
        if TRACE.exists():
            check(digest(load(TRACE))==result['trace'],'unexpected partial study')
        else:
            write(TRACE,gzip.compress(canonical(trace).encode(),compresslevel=5,mtime=0))
        stamp=now()
        with RESULT.open('x') as dst:
            dst.write(canonical(dict(result=result,created=stamp,id=digest([stamp,result]))))
    for label,s in rows.items():
        print('%-25s'%label,'net %',round(s['net']*100,3),'Sharpe',round(s['sharpe'],3),
              'DD %',round(100*s['drawdown'],3),'trades',s['trades'],'halt',s['halt'])
    print('Screen',result['checks'])
    return result


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif sys.argv[1:]==['development']:
        development()
    elif sys.argv[1:]==[]:
        run()
    else:
        raise SystemExit('usage: python3 research/residual/residual_score.py [register|development]')
