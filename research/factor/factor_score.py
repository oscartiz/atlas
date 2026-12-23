"""Paired portfolio comparisons using locked allocation code and public history only."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal
from statistics import fmean
import json
import sys
from datetime import UTC, datetime

import factor_model as m
import factor_data as d
import factor_verify
from history import BAR, DAY, HOUR, EVIDENCE, digest, load, now, save, require_grid
from residual_model import check
import basket_check
from basket_diagnostics import attribution
import residual_check
import residual_engine
import residual_search as p
from cohort import lower_bound

DEV=EVIDENCE/'factor-development.json'
FIELDS=('net','sharpe','drawdown','trades','expectancy','fees','slippage','funding','price_pnl',
        'loss_days','halt','breaches','volume','cash_ledger','audit','trace','range_drawdown',
        'max_gross','btc_beta','excluding_best','turnover')


def panel(raw, selection, start, treatment='signed'):
    """Check every scheduled row, retain the unmodified raw file separately."""
    check(start in (p.START,p.START+364*DAY) and treatment in ('signed','zero','opposite'),
          'unregistered history treatment')
    names=selection['assets']
    check(set(names)==set(raw['candles'])==set(raw['rates']) and 'BTC' not in names,
          'incorrect evaluation universe')
    data={'BTC':[x for x in p.development()['BTC'] if x['t']>=start]}
    for coin in names:
        mapping={}
        for e in raw['rates'][coin]:
            t=(e['time']+HOUR//2)//HOUR*HOUR
            rate=Decimal(e['fundingRate'])
            check(t not in mapping and e['coin']==coin and rate.is_finite(),'bad funding identity')
            if abs(rate)>Decimal('.005'):
                rate=Decimal('.005').copy_sign(rate)*dict(signed=1,zero=0,opposite=-1)[treatment]
            mapping[t]=float(rate)
        data[coin]=[]
        for row in raw['candles'][coin]:
            t=row['t']
            if t<start:
                continue
            hours=[t+i*HOUR for i in range(1,5)] if t>=max(start,p.RATES) else []
            check(all(h in mapping for h in hours),'missing settlement')
            data[coin].append(dict(row,rates=[mapping[h] for h in hours]))
    for c,rows in data.items():
        require_grid(rows,start,p.END,BAR,c)
        check(all(len(x['rates'])==4 and all(abs(r)<=.005 for r in x['rates'])
                  for x in rows if x['t']>=max(start,p.RATES)), 'bad funding grid')
    return data


def beta(x,y):
    check(len(x)==len(y)>1,'mismatched return dates')
    mx,my=fmean(x),fmean(y)
    denom=sum((a-mx)**2 for a in x)
    return sum((a-mx)*(b-my) for a,b in zip(x,y))/denom if denom and min(x)!=max(x) else None


def benchmark(data):
    btc=data['BTC']
    prices=[r['c'] for r in btc[6*p.FIRST-1::6]]
    return [b/a-1 for a,b in zip(prices,prices[1:])]


def replay(data,signals,lots,name,stress=1,delay=0):
    s,trace=residual_engine.simulate(data,signals,name,lots,p.FIRST,stress,delay)
    audit=residual_check.verify(data,signals,s,trace,lots,p.FIRST,delay=delay)
    money=basket_check.verify(trace,s,lots,stress)
    check(audit['signals']==len(signals) and audit['days']==len(signals)*7 and
          audit['fills']==money['fills'] and audit['settlements']==money['settlements'],
          'independent ledger disagreement')
    episodes,assets=attribution(trace,s)
    total=money['net_usd']
    return dict(**s,trace=digest(trace),audit=audit,cash_ledger=money,episodes=episodes,assets=assets,
                btc_beta=beta(benchmark(data),s['daily']),
                excluding_best=total-max([0.]+[e['net'] for e in episodes])),trace


def concise(result):
    return {k:result[k] for k in FIELDS}


def calendar(data):
    days=len(data['BTC'])//6
    records=m.calendar(data,p.FIRST,days)
    verified=factor_verify.verify(data,records,p.FIRST,days)
    return records,verified


def compare(data,lots,*,candidate_only=False):
    signals,verified=calendar(data)
    tables,events={},{}
    for label,cost,delay in d.CASES:
        table=tables[label]={}
        for name in ((m.NAME,) if candidate_only else m.ALL):
            row,trace=replay(data,signals,lots,name,cost,delay)
            table[name]=row
            if name==m.NAME:
                events[label]=trace
        print(label,len(table),'replays',flush=True)
    return signals,verified,tables,events


def omit(data,lots):
    results={}
    for coin in data:
        if coin=='BTC':
            continue
        one={c:s for c,s in data.items() if c!=coin}
        signals,verified=calendar(one)
        precision={c:lots[c] for c in one}
        row,_=replay(one,signals,precision,m.NAME)
        results[coin]=dict(**concise(row),decisions=digest(signals),forecast_audit=verified)
    return results


def assess(rows,omissions,names,valid):
    check(type(valid) is bool and set(rows)=={s[0] for s in d.CASES} and
          set(omissions)==set(names) and len(names)==8,'incomplete assessment')
    base=rows['Base'][m.NAME]
    days=len(base['daily'])
    check(days in (364,728) and (days==728 or not valid),'wrong window')
    for label,stress,delay in d.CASES:
        table=rows[label]
        check(set(table)==set(m.ALL),'incomplete comparisons')
        for name,r in table.items():
            check(len(r['daily'])==days and r['name']==name and r['stress']==stress and
                  r['delay']==delay and len(r['curve'])==days+1 and
                  all(x['t']==p.END-(days-i)*DAY for i,x in enumerate(r['curve'])),
                  'misaligned dates or strategy')
    tests={}
    for name in m.REFS:
        other=rows['Base'][name]
        delta=[x-y for x,y in zip(base['daily'],other['daily'],strict=True)]
        tests[name]=dict(mean=fmean(delta),lower=lower_bound(delta,d.BOOT) if valid else None,
                         sharpe_delta=base['sharpe']-other['sharpe'])
    eq=base['curve']
    blocks=[eq[i+182]['equity']/eq[i]['equity']-1 for i in range(0,days,182)]
    unhedged=rows['Base'][m.MATCH]
    checks=dict(data=valid,expectancy=base['net']>0 and (base['expectancy'] or 0)>0,
                episodes=base['trades']>=20,concentration=base['excluding_best']>0,
                stress=all(table[m.NAME]['net']>0 for k,table in rows.items() if k!='Base'),
                risk=all(not (r['halt'] or r['breaches'] or r['volume']['unsupported'])
                         for r in (table[m.NAME] for table in rows.values())),
                stability=len(blocks)==4 and sum(v>0 for v in blocks)>=3,
                omissions=all(r['net']>0 for r in omissions.values()),
                beta=unhedged['btc_beta'] is not None and base['btc_beta'] is not None and
                     abs(base['btc_beta'])<abs(unhedged['btc_beta']),
                sharpe=base['sharpe']>0 and all(x['sharpe_delta']>0 for x in tests.values()),
                inference=valid and all(x['lower']>0 for x in tests.values()))
    return dict(blocks=blocks,tests=tests,checks=checks,passes_screen=all(checks.values()),
                approved_for_trading=False,paper_hours=0)


def details():
    return dict(selection=d.selected()['id'],code=p.fingerprint(('factor_score.py','factor_verify.py')),
                metrics='Daily BTC sensitivity is the OLS slope of daily net simple returns vs BTC perpetual close-to-close simple returns on all scheduled dates including flat days. No minimum number of observations for this descriptive slope other than a variable BTC series.',
                pilot='Earlier eight-asset development panel. No optimization or comparison selection on these results. The model and thresholds were registered before ranking and collection.',
                integrity='Independent OLS and voting implementation. Verify each trade, funding event and risk action against the raw bars. Check account cash flows using separate Decimal calculations. Compare identical dates under each scenario.')


def lock():
    check(not any(x.exists() for x in (DEV,d.LOCK,d.SCORE,d.WIRE,d.EVENTS)),'scoring has begun')
    spec=details()
    t=now()
    d.write_once(d.LOCK,dict(t=t,spec=spec,id=digest([t,spec])))
    print('Locked',locked()['id'],datetime.fromtimestamp(t/1000,UTC))


def locked():
    r=json.loads(d.LOCK.read_text())
    check(r['spec']==details() and r['t']>=d.selected()['t'] and
          r['id']==digest([r['t'],r['spec']]),'changed scoring implementation')
    return r


def pilot():
    proof=locked()
    data=p.development()
    signals,audit=calendar(data)
    results={name:concise(replay(data,signals,p.KNOWN,name)[0]) for name in m.ALL}
    doc=dict(lock=proof['id'],source=digest(data),calendar=digest(signals),
             verification=audit,results=results)
    if DEV.exists():
        check(json.loads(DEV.read_text())==doc,'development replay changed')
    else:
        d.write_once(DEV,doc)
    print('Development',audit,results[m.NAME]['net'],results[m.NAME]['sharpe'])
    return doc


def window(coverage):
    if coverage['complete']:
        return p.START
    fallback=p.START+364*DAY
    if all(row['last_missing_bar']<fallback and row['last_missing_rate']<=fallback
           for row in coverage['assets'].values()):
        return fallback
    return None


def evaluate(raw,coverage):
    registration=d.selected()
    selection=registration['selection']
    names=selection['assets']
    lots={c:selection['lots'][c] for c in ['BTC',*names]}
    start=window(coverage)
    origin=dict(selection=registration['id'],source=digest(raw),coverage=digest(coverage))
    if start is None:
        return dict(**origin,phase='incomplete',passes_screen=False,
                    approved_for_trading=False,paper_hours=0),{}
    data=panel(raw,selection,start)
    signals,verified,rows,events=compare(data,lots)
    omissions=omit(data,lots)
    verdict=assess(rows,omissions,names,coverage['valid'])
    alternatives={}
    if coverage['conflicts']:
        for treatment in ('zero','opposite'):
            modified=panel(raw,selection,start,treatment)
            _,_,scores,_=compare(modified,lots,candidate_only=True)
            alternatives[treatment]={key:concise(tab[m.NAME]) for key,tab in scores.items()}
    bundle=dict(signals=list(signals.values()),events=events)
    phase='scored' if coverage['valid'] else 'diagnostic'
    return dict(**origin,phase=phase,start=start,market=digest(data),forecast_audit=verified,
                benchmark=benchmark(data),rows=rows,omissions=omissions,alternatives=alternatives,
                decisions=digest(bundle),**verdict),bundle


def run():
    proof=locked()
    dev=pilot()
    raw,coverage=d.read()
    check(proof['t']<=raw['frozen'],'scoring must predate panel completion')
    r,events=evaluate(raw,coverage)
    report=dict(lock=proof['id'],development=digest(dev),result=r)
    if d.SCORE.exists():
        check(json.loads(d.SCORE.read_text())==report and load(d.EVENTS)==events,'study changed')
    else:
        if d.EVENTS.exists():
            check(load(d.EVENTS)==events,'unmatched pending events')
        else:
            save(d.EVENTS,events)
        d.write_once(d.SCORE,report)
    print(r['phase'],r.get('checks'),r['passes_screen'])
    return report


if __name__=='__main__':
    if sys.argv[1:]==['lock']:
        lock()
    elif sys.argv[1:]==['development']:
        pilot()
    elif not sys.argv[1:]:
        run()
    else:
        raise SystemExit('usage: python3 research/factor/factor_score.py [lock | development]')

