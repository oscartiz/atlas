"""Attribution of disputed funding inputs. This never changes the registered calculations."""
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
from datetime import UTC, datetime
from decimal import Decimal
import json

import breadth as b
import breadth_data as d
import breadth_score as s
from history import DAY, EVIDENCE, HOUR, canonical, digest, load
from residual_model import check

DAILY = EVIDENCE/'breadth-daily.json'
OUT = EVIDENCE/'breadth-funding.json'


def date(t):
    return datetime.fromtimestamp(t/1000, UTC).date().isoformat()


def reconcile(wire, daily):
    """Compare complete UTC publication days. Do not treat partial days as missing rates."""
    rates = defaultdict(list)
    for x in wire:
        check(x['coin']=='BANANA','Wrong public market')
        rates[date(x['time'])].append(Decimal(x['fundingRate']))
    official = {r['date']:r for r in daily['rows']}
    check(len(official)==len(daily['rows']) and daily['query']['coin']=='BANANA','Invalid comparison history')
    comparisons = []
    for day,values in sorted(rates.items()):
        if len(values)!=24:
            continue
        check(day in official, 'Missing connector observation')
        record = official[day]
        diff = float(abs(Decimal(str(record['funding_rate']))-sum(values)))
        comparisons.append(dict(date=day, connector=record['funding_rate'], published=float(sum(values)),
            difference=diff, match=record['n_events']==24 and diff<=1e-10,
            exceptions=sum(abs(x)>Decimal('.005') for x in values)))
    return dict(observed=len(rates), full_days=len(comparisons),
                matched=sum(r['match'] for r in comparisons),
                exceptions=[r for r in comparisons if r['exceptions']],
                discrepancies=[r for r in comparisons if not r['match']],
                max_difference=max((r['difference'] for r in comparisons),default=None))


def ranking(t,names,events,mode):
    scores = {}
    for c in names:
        rates = [events[c][stamp] for stamp in range(t-7*DAY+HOUR,t+HOUR,HOUR)]
        check(len(rates)==168,'Incomplete ranking history')
        if mode!='reported':
            adjusted = {'signed':1,'zero':0,'opposite':-1}[mode]
            rates = [x if abs(x)<=Decimal('.005') else adjusted*Decimal('.005').copy_sign(x) for x in rates]
        scores[c] = sum(rates)
    if len(names)<4:
        return {}
    buy = [c for c in names if sum(v<=scores[c] for v in scores.values())<=2]
    sell = [c for c in names if sum(v>=scores[c] for v in scores.values())<=2]
    if len(buy)!=2 or len(sell)!=2:
        return {}
    return {**dict.fromkeys(buy,.03),**dict.fromkeys(sell,-.03)}


def positions(trace, issues):
    """Price the same signed inventory at reported versus capped rates. No new trades."""
    held = []
    for row in trace:
        if row['kind']!='funding':
            continue
        key = (row['coin'],row['t'])
        if key not in issues:
            continue
        rate = issues[key]
        check(row['rate']==float(Decimal('.005').copy_sign(rate)), 'Incorrect signed-cap event')
        original = -row['qty']*row['proxy']*float(rate)
        held.append(dict(coin=row['coin'],hour=row['t'],qty=row['qty'],proxy=row['proxy'],
                         signed=row['usd'],published=original,difference=original-row['usd']))
    return dict(held=held, delta_usd=sum(x['difference'] for x in held))


def compute():
    lock=s.locked()
    raw,coverage=d.read()
    result=json.loads(d.RESULT.read_text())
    daily=json.loads(DAILY.read_text())
    r=result['result']
    check(result['lock']==lock['id'] and result['amendment']==lock['amendment']
          and r['source']==digest(raw) and r['phase']=='diagnostic', 'Expected a diagnostic sample')
    events={c:{(x['time']+HOUR//2)//HOUR*HOUR:Decimal(x['fundingRate']) for x in records}
            for c,records in raw['rates'].items()}
    issues={(c,t):x for c,rates in events.items() for t,x in rates.items() if abs(x)>Decimal('.005')}
    check(len(issues)==len(coverage['conflicts']), 'Unexpected count of disputed rates')
    data=s.markets(raw,coverage['complete'],'signed')
    sig,audit=s.signal_calendar(data)
    check(audit==r['forecast_audit'] and digest(data)==r['market'],'Wrong source')
    affected=[]
    for p in sig.values():
        t=p['asof']
        names=p['eligible']
        weights={mode:ranking(t,names,events,mode) for mode in ('signed','reported','zero','opposite')}
        check(weights['signed']==p['policies'][b.FUND],'Incorrect benchmark reconstruction')
        disputed=[[c,h] for c,h in issues if t-7*DAY<h<=t]
        if disputed:
            affected.append(dict(t=t,disputed=disputed,eligible=names,targets=weights,
                                 changed=any(x!=weights['signed'] for x in weights.values())))
    exposure={}
    for label,stress,delay in d.CASES:
        exposure[label]={}
        for name in (b.NAME,*b.REFS):
            account,trace=s.replay(data,sig,d.LOTS,name,stress,delay)
            check(account==r['rows'][label][name],'Replay changed')
            exposure[label][name]=positions(trace,issues)
    proof=reconcile(raw['rates']['BANANA'],daily)
    return dict(source=digest(result),daily=digest(daily),calendar=proof,windows=affected,exposure=exposure,
                accounts_checked=sum(len(v) for v in exposure.values()),approved_for_trading=False,
                interpretation='The two retrieval methods may share upstream records. Fixed quantities do not model hypothetical changes in subsequent risk limits, rankings or order sizes. The input failure remains binding.')


if __name__=='__main__':
    report=compute()
    if OUT.exists():
        check(json.loads(OUT.read_text())==report,'Changed rate attribution')
    else:
        with OUT.open('x') as out:
            out.write(canonical(report))
    print('Daily sums',report['calendar']['matched'],'of',report['calendar']['full_days'])
    print('Changed funding allocations',sum(x['changed'] for x in report['windows']))
    print('Accounts with exposure',[(k,n,len(x['held'])) for k,rows in report['exposure'].items()
                                   for n,x in rows.items() if x['held']])
