"""Execution stress diagnostics on fixed historical fills. Does not generate signals."""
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
import json
from math import isclose

import basket_check
import breadth as model
import breadth_data as plan
from breadth_depth import monitor
import breadth_score as scoring
from history import BAR, EVIDENCE, canonical, digest, load
import residual_check
from residual_model import check

RESULT = EVIDENCE/'breadth-execution.json'


def available(attempt):
    """Require both directions at both quotes within the historical 10 bp allowance."""
    costs = ('sell_bp','cover_bp','delayed_sell_bp','delayed_cover_bp')
    if not attempt['usable']:
        return attempt['reason']
    if max(attempt[k] for k in costs)>10+1e-8:
        return 'over 10 bp'
    return 'pass'


def capacity(trace, rounds, probe):
    """Keep historical dollar amounts. Re-price on each sampled book with current lot rounding."""
    orders = defaultdict(list)
    for trade in trace:
        if trade['kind']!='fill' or trade['reason']!='Weekly allocation':
            continue
        check(trade['qty']<0 and trade['coin'] in plan.FRESH, 'Unexpected long or unregistered market')
        usd = -trade['qty']*trade['ref']
        orders[trade['t']].append((trade['coin'],usd))
    counts, by_name = Counter(), defaultdict(Counter)
    weeks = []
    for t,trades in sorted(orders.items()):
        check(len({c for c,_ in trades})==len(trades),'Multiple increases in one market')
        tests = []
        for i,record in enumerate(rounds):
            results = {}
            for name,amount in trades:
                reason = available(probe(record,name,amount))
                by_name[name][reason]+=1
                counts[reason]+=1
                results[name]=reason
            tests.append(dict(index=i,ok=all(s=='pass' for s in results.values()),outcomes=results))
        weeks.append(dict(t=t,amounts=dict(trades),tests=tests,passed=sum(x['ok'] for x in tests)))
    return dict(history=weeks,attempts=sum(counts.values()),passed=counts['pass'],
                reasons=dict(counts),by_market={c:dict(v) for c,v in by_name.items()},
                weeks=len(weeks),baskets=len(weeks)*len(rounds),
                whole=sum(w['passed'] for w in weeks),never=sum(not w['passed'] for w in weeks),
                every=sum(w['passed']==len(rounds) for w in weeks))


def price_sensitivity(data, trace, row):
    """Separate the funding proxy choice from the trading rule. No fill or size changes."""
    origin = data['BTC'][0]['t']
    value = low = high = traded = 0.
    count = 0
    for e in trace:
        if e['kind']=='fill':
            traded+=abs(e['qty']*e['ref'])
        if e['kind']!='funding':
            continue
        # A payment exactly on the next bar boundary belongs to the prior bar.
        bar = data[e['coin']][(e['t']-1-origin)//BAR]
        check(bar['t']<e['t']<=bar['t']+BAR and e['proxy']==bar['c'], 'Incorrect funding proxy')
        exposure = -e['qty']*e['rate']
        a,z = exposure*bar['l'],exposure*bar['h']
        check(isclose(exposure*bar['c'],e['usd'],abs_tol=1e-8), 'Incorrect payment')
        low += min(a,z)
        high += max(a,z)
        value += e['usd']
        count+=1
    check(isclose(value,row['funding'],abs_tol=1e-6) and count==row['audit']['settlements'],
          'Incorrect funding reconciliation')
    net=row['net']*10000
    return dict(reference_turnover=traded, additional_cost_to_zero_bp=1e4*net/traded if traded else None,
                funding=value,adverse_funding=low,favorable_funding=high,adverse_net=net-value+low,
                favorable_net=net-value+high,settlements=count)


def assess():
    lock = scoring.locked()
    raw,coverage=plan.read()
    results=json.loads(plan.RESULT.read_text())
    r=results['result']
    check(r['phase']!='incomplete','No execution test is possible without a complete price and funding window')
    history=load(plan.EVENTS)
    check(results['lock']==lock['id'] and results['amendment']==lock['amendment']
          and r['source']==digest(raw) and r['decisions']==digest(history), 'Different test')
    data=scoring.markets(raw,coverage['complete'],'signed')
    calendar,verification=scoring.signal_calendar(data)
    check(r['market']==digest(data) and list(calendar.values())==history['signals']
          and verification==r['forecast_audit'], 'Different decision inputs')
    obs=monitor()
    samples=load(obs.SAMPLES)
    report=obs.summarize(samples)
    check(report==json.loads(obs.RESULT.read_text()), 'Different book sample')
    paths={}
    for label,stress,delay in plan.CASES:
        trace=history['events'][label]
        row=r['rows'][label][model.NAME]
        check(digest(trace)==row['trace'] and basket_check.verify(trace,row,plan.LOTS,stress)==row['cash_ledger']
              and residual_check.verify(data,calendar,row,trace,plan.LOTS,scoring.past.FIRST,delay=delay)==row['audit'],
              'Different orders, cash or exposure')
        cap=capacity(trace,samples['rounds'],obs.probe)
        paths[label]=dict(capacity=cap,prices=price_sensitivity(data,trace,row))
        print(label,cap['whole'],'of',cap['baskets'],'complete basket checks',flush=True)
    return dict(source=digest(results),books=report['source'],cases=paths,approved_for_trading=False,
                interpretation='Reprice only the dollar amounts of new and increased shorts. Each sample requires both directions at two snapshots. The comparisons reuse a small set of current quotes across many historical sizes. They are neither historical fills nor independent trials. Funding price extremes are sensitivity cases rather than oracle bounds.')


def run():
    result=assess()
    if RESULT.exists():
        check(json.loads(RESULT.read_text())==result,'Changed execution evidence')
    else:
        with RESULT.open('x') as f:
            f.write(canonical(result))


if __name__=='__main__':
    run()
