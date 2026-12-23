"""Replay the locked protocol, check predictions independently and attribute net performance."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from datetime import UTC, datetime
from statistics import fmean
from types import SimpleNamespace
import json
import sys

from cohort import lower_bound
from history import BAR, DAY, digest, load, now, save
from residual_model import check
import residual_search as prior
import squeeze_model as m
import squeeze_data as d


def adapter():
    """Isolate prior audit and ledger functions so other studies keep their original clocks."""
    import squeeze_check
    engine=d.private('factor_score')
    engine.d=d
    engine.p=SimpleNamespace(START=d.START,FIRST=d.FIRST,TEST=d.TEST,RATES=d.RATES,
                             END=d.END,development=load)
    engine.m=m
    engine.factor_verify=squeeze_check
    return engine


def details():
    return dict(selection=d.selected()['id'],
        code=prior.fingerprint(('squeeze_score.py','squeeze_check.py','factor_score.py','factor_verify.py')),
        training='Compute features from closed candles only. Hash the set of mature labels for every refit. Rebuild neighbors, forecasts and targets independently before validating ledger and market traces.',
        primary='The full 52-week replay includes all 364 daily returns. No trading inference on a disputed grid. The Brier comparison pools all eligible instrument forecasts from the first 51 weeks with enough markets, even if a risk guard vetoes execution.',
        additional='Break down the change in net dollars from the unfiltered strategy into exposure change and selection at the same target gross. Report Brier diagnostics by probability bin. No further selection.')


def lock():
    check(not any(x.exists() for x in (d.LOCK,d.SCORE,d.WIRE,d.EVENTS)),'scoring already started')
    spec=details()
    t=now()
    d.write_once(d.LOCK,dict(t=t,spec=spec,id=digest([t,spec])))
    print('Locked',locked()['id'],datetime.fromtimestamp(t/1000,UTC))


def locked():
    r=json.loads(d.LOCK.read_text())
    check(r['spec']==details() and r['t']>=d.selected()['t'] and
          r['id']==digest([r['t'],r['spec']]),'changed scoring registration')
    return r


def prediction(data, signals, end):
    checks=[]
    for j,f in signals.items():
        if j+7>=end or len(f['eligible'])<4:
            continue
        for c in f['eligible']:
            p=f['probability'][c]
            baseline=f['base']
            left,right=data[c][6*j+1],data[c][6*(j+7)+1]
            check(f['asof']+BAR==left['t'] and right['t']==left['t']+7*DAY,
                  'invalid forecast horizon')
            move=right['o']/left['o']
            y=int(move>=1.05)
            checks.append(dict(coin=c,cutoff=f['asof'],end=right['t'],up=y,change=move-1,
                               p=p,base=baseline,loss=(p-y)**2,reference=(baseline-y)**2,
                               skipped=c not in f['policies'][m.NAME]))
    def group(a):
        if not a:
            return dict(n=0,mean=None,rate=None,loss=None,reference=None)
        return dict(n=len(a),mean=fmean(s['p'] for s in a),rate=fmean(s['up'] for s in a),
                    loss=fmean(s['loss'] for s in a),reference=fmean(s['reference'] for s in a))
    checks.sort(key=lambda s:(s['cutoff'],s['coin']))
    return dict(**group(checks),rows=checks,bins=[group([s for s in checks if
                min(4,int(s['p']*5))==i]) for i in range(5)],
                skipped=group([s for s in checks if s['skipped']]),
                kept=group([s for s in checks if not s['skipped']]))


def attribution(table):
    def delta(left,right):
        a,b=table[left],table[right]
        changes={key:a[key]-b[key] for key in ('price_pnl','funding','slippage','fees','turnover')}
        changes['net']=a['cash_ledger']['net_usd']-b['cash_ledger']['net_usd']
        check(abs(changes['price_pnl']+changes['funding']-changes['slippage']-
                  changes['fees']-changes['net'])<1e-6,'attribution mismatch')
        return changes
    return dict(sizing=delta(m.MATCH,m.SHORT),selection=delta(m.NAME,m.MATCH),
                total=delta(m.NAME,m.SHORT))


def assess(rows,omissions,names,valid,forecast):
    check(type(valid) is bool and set(rows)=={s[0] for s in d.CASES} and
          set(omissions)==set(names) and len(names)==8,'incomplete assessment')
    for label,cost,delay in d.CASES:
        table=rows[label]
        check(set(table)==set(m.ALL),'missing comparison')
        for name,r in table.items():
            check(len(r['daily'])==364 and r['name']==name and r['stress']==cost and
                  r['delay']==delay and len(r['curve'])==365 and
                  all(x['t']==d.TEST+i*DAY for i,x in enumerate(r['curve'])),
                  'misaligned scenario')
    base=rows['Base'][m.NAME]
    tests={}
    for name in m.REFS:
        other=rows['Base'][name]
        delta=[x-y for x,y in zip(base['daily'],other['daily'],strict=True)]
        tests[name]=dict(mean=fmean(delta),lower=lower_bound(delta,d.BOOT) if valid else None,
                         sharpe_delta=base['sharpe']-other['sharpe'])
    eq=base['curve']
    blocks=[eq[i+91]['equity']/eq[i]['equity']-1 for i in range(0,364,91)]
    checks=dict(data=valid,expectancy=base['net']>0 and (base['expectancy'] or 0)>0,
                episodes=base['trades']>=20,concentration=base['excluding_best']>0,
                stress=all(table[m.NAME]['net']>0 for k,table in rows.items() if k!='Base'),
                risk=all(not (r['halt'] or r['breaches'] or r['volume']['unsupported'])
                         for r in (table[m.NAME] for table in rows.values())),
                stability=sum(v>0 for v in blocks)>=3,
                omissions=all(r['net']>0 for r in omissions.values()),
                prediction=forecast['n']>0 and forecast['loss']<forecast['reference'],
                sharpe=base['sharpe']>0 and all(x['sharpe_delta']>0 for x in tests.values()),
                inference=valid and all(x['lower']>0 for x in tests.values()))
    return dict(blocks=blocks,tests=tests,checks=checks,passes_screen=all(checks.values()),
                attribution={k:attribution(table) for k,table in rows.items()},
                approved_for_trading=False,paper_hours=0)


def evaluate(raw,coverage):
    registration=d.selected()
    selection=registration['selection']
    names=selection['assets']
    lots={c:selection['lots'][c] for c in ['BTC',*names]}
    origin=dict(selection=registration['id'],source=digest(raw),coverage=digest(coverage))
    if not coverage['complete']:
        return dict(**origin,phase='incomplete',passes_screen=False,
                    approved_for_trading=False,paper_hours=0),{}
    engine=adapter()
    data=engine.panel(raw,selection,d.START)
    signals,verified,rows,events=engine.compare(data,lots)
    forecasts=prediction(data,signals,d.DAYS)
    omissions=engine.omit(data,lots)
    verdict=assess(rows,omissions,names,coverage['valid'],forecasts)
    alternatives={}
    if coverage['conflicts']:
        for treatment in ('zero','opposite'):
            modified=engine.panel(raw,selection,d.START,treatment)
            changed,_,scores,_=engine.compare(modified,lots,candidate_only=True)
            check(all(s['probability']==changed[j]['probability'] and
                      s['policies'][m.NAME]==changed[j]['policies'][m.NAME]
                      for j,s in signals.items()),'funding leaked into model')
            alternatives[treatment]={key:engine.concise(tab[m.NAME]) for key,tab in scores.items()}
    bundle=dict(signals=list(signals.values()),events=events)
    return dict(**origin,phase='scored' if coverage['valid'] else 'diagnostic',
                market=digest(data),forecast_audit=verified,forecasts=forecasts,rows=rows,
                omissions=omissions,alternatives=alternatives,decisions=digest(bundle),**verdict),bundle


def run():
    proof=locked()
    raw,coverage=d.read()
    check(proof['t']<=raw['frozen'],'scoring lock too late')
    result,events=evaluate(raw,coverage)
    report=dict(lock=proof['id'],result=result)
    if d.SCORE.exists():
        check(json.loads(d.SCORE.read_text())==report and load(d.EVENTS)==events,'study changed')
    else:
        if d.EVENTS.exists():
            check(load(d.EVENTS)==events,'pending event mismatch')
        else:
            save(d.EVENTS,events)
        d.write_once(d.SCORE,report)
    print(result['phase'],result.get('checks'),result['passes_screen'])
    return report


if __name__=='__main__':
    if sys.argv[1:]==['lock']:
        lock()
    elif not sys.argv[1:]:
        run()
    else:
        raise SystemExit('usage: python3 research/squeeze/squeeze_score.py [lock]')
