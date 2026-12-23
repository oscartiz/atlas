"""Report realized simulation outcomes without silently assigning missing fills to cash."""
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
from decimal import Decimal as D
from hashlib import sha256
import json

from history import EVIDENCE, ROOT, HOUR, canonical, digest, load, save
from ioc_depth import require
import basket_ioc
import ioc_check
import ioc_samples as source

LOCK=EVIDENCE/'ioc-implementation.json'
CORRECTION=EVIDENCE/'ioc-correction.json'
EVENTS=EVIDENCE/'ioc-orders.json.gz'
REPORT=EVIDENCE/'ioc-results.json'


def implementation(tape):
    lock=json.loads(LOCK.read_text())
    change=json.loads(CORRECTION.read_text())
    require(lock['design']==tape['id'] and tape['started']<=lock['created']<change['created']<=tape['finished']
            and all(sum(w[-1]['received']<=x['created'] for w in tape['windows'])==x['complete_windows']
                    for x in (lock,change)) and change['prior']==digest(lock)
            and lock['hashes']=={f:sha256((EVIDENCE/name).read_bytes()).hexdigest() for f,name in
                    [('basket_ioc.py','ioc-engine-first.txt'),('ioc_check.py','ioc-audit-first.txt')]}
            and change['hashes']=={f:sha256((ROOT/f).read_bytes()).hexdigest()
                                 for f in ('basket_ioc.py','ioc_check.py')}, 'implementation differs')
    comparisons=changed=0
    for window in tape['windows']:
        for frame in window:
            for b in frame.get('books',{}).values():
                mid=(D(str(b['bids'][0][0]))+D(str(b['asks'][0][0])))/2
                mark=D(str(b['mark']))
                gaps=100*abs(mid-mark)
                comparisons+=1
                changed+=int((gaps>mid)!=(gaps>mark))
    return dict(record=digest(change),books_checked=comparisons,different_mark_decisions=changed)


def total(rows, field):
    return sum((D(r[field]) for r in rows),D(0))


def residual(trace):
    """Value terminal residuals at initial mid. Unknown means up to last attempted quantity."""
    starts={o['coin']:D(o['mid']) for o in trace['orders'] if not o['frame']}
    uncertain={o['coin']:abs(D(o['qty'])) for o in trace['orders'] if o['filled'] is None}
    return sum((starts[c]*(uncertain[c] if q is None else abs(D(q)))
                for c,q in trace['positions'].items() if q is None or D(q)!=0),D(0))


def detail(trace):
    orders=trace['orders']
    submitted=[o for o in orders if not o['frame']]
    known=[o for o in orders if o['filled'] is not None]
    sales=[o for o in known if not o['frame'] and D(o['filled'])]
    buys=[o for o in known if o['frame'] and D(o['filled'])]
    closed=trace['flat'] and bool(sales)
    last=max((o['frame'] for o in orders),default=0)
    short=total(sales,'notional')
    result=dict(entry=trace['entry'], submitted=len(submitted), orders=len(orders), fills=len(sales)+len(buys),
                unknown=sum(o['filled'] is None for o in orders), open_legs=len(sales), flat=trace['flat'],
                sold=str(short), residual=str(residual(trace)), last=last,
                max_possible_entry=str(sum(((abs(D(o['qty'])) if o['filled'] is None else
                         abs(D(o['filled'])))*D(o['mid']) for o in submitted),D(0))),
                fees=trace['fees'], net=trace['net'], closed=closed,
                first_cover_incomplete=any(o['frame']==1 and o['result']!='full' for o in orders),
                entry_shortfall=str(total(sales,'shortfall')),exit_shortfall=str(total(buys,'shortfall')),
                bought=str(total(buys,'notional')), partial_orders=sum(o['result']=='partial' for o in orders),
                no_fill_orders=sum(o['result']=='expired' for o in orders))
    if closed:
        require(short>0 and short-total(buys,'notional')-D(trace['fees'])==D(trace['net']),
                'round-trip cash mismatch')
        # Difference between decision midpoints, separated from walking the book and fees.
        drift=sum((D(o['filled'])*D(o['mid']) for o in sales+buys),D(0))
        require(-drift-D(result['entry_shortfall'])-D(result['exit_shortfall'])-
                D(trace['fees'])==D(trace['net']), 'shortfall decomposition')
        result['drift']=str(drift)
    return result


def rollup(traces):
    rows=[detail(t) for t in traces]
    closed=[r for r in rows if r['closed']]
    multi=[r for r,t in zip(rows,traces,strict=True) if len(t['positions'])>1]
    net=total(closed,'net')
    basis=total(closed,'sold')
    summaries={k:sum(r[k] for r in rows) for k in
               ('orders','fills','unknown','open_legs','partial_orders','no_fill_orders')}
    return dict(paths=len(rows), outcomes=dict(Counter(r['entry'] for r in rows)),
                multileg=dict(paths=len(multi),outcomes=dict(Counter(r['entry'] for r in multi)),
                              full_closed=sum(r['entry']=='full' and r['flat'] for r in multi),
                              unresolved=sum(not r['flat'] for r in multi)),
                instructions=sum(r['submitted']>0 for r in rows),
                all_blocked=sum(not r['submitted'] for r in rows),
                blocked_legs=dict(Counter(reason for t in traces for reason in t['blocked'].values())),
                unresolved=sum(not r['flat'] for r in rows),
                worst_residual=str(max(D(r['residual']) for r in rows)),
                closed=len(closed), first_cover=sum(r['last']==1 for r in closed),
                later_cover=sum(r['last']>1 for r in closed),
                full_closed=sum(r['entry']=='full' for r in closed),
                first_cover_incomplete=sum(r['first_cover_incomplete'] for r in rows),
                max_confirmed_sale_notional=str(max(D(r['sold']) for r in rows)),
                max_possible_entry_at_initial_mid=str(max(D(r['max_possible_entry']) for r in rows)),
                closed_cost=dict(sold=str(basis), roundtrip=str(-net),
                    bp=float(-net*10000/basis) if basis else None,
                    **{k:str(total(closed,k)) for k in ('fees','entry_shortfall','exit_shortfall','drift')}),
                **summaries)


def compare(sets):
    """Paired counts always use the identical window, original dollar sizes and depth shock."""
    first,second,third=(sets[k] for k in source.RULES)
    def pair(a,b):
        changes=Counter()
        for x,y in zip(a,b,strict=True):
            require(x['rule']!=y['rule'] and x['pct']==y['pct'],'misaligned comparison')
            # For all common submissions prices, quantities and outcomes must be identical.
            if y['orders']:
                require(x['orders']==y['orders'] and x['positions']==y['positions'] and
                        x['net']==y['net'], 'inconsistent common orders')
                changes['same_attempt']+=1
            elif x['orders']:
                changes[x['entry']+'_skipped']+=1
            else:
                changes['both_abstain']+=1
        return dict(changes)
    return dict(together_vs_separate=pair(first,second), reserve_vs_together=pair(second,third))


def evaluate(tape):
    code=implementation(tape)
    inputs=source.sizing()
    traces={str(p):{r:[] for r in source.RULES} for p in source.DEPTHS}
    unscored=[]
    timing=[]
    audited=Counter()
    for i,frames in enumerate(tape['windows']):
        if frames[0]['started']//HOUR!=frames[-1]['received']//HOUR:
            unscored.append(i)
            continue
        parsed=[{c:ioc_check.ladder(frame,c) for c in source.LOTS} for frame in frames]
        timing.append(dict(index=i,start=frames[0]['started'],end=frames[-1]['received'],
                           failures=sum('failure' in f for f in frames),
                           unusable=sum(b is None for row in parsed for b in row.values())))
        for basket in inputs:
            amounts=basket['amounts']
            for rule in source.RULES:
                requests=None
                for pct in source.DEPTHS:
                    trace=basket_ioc.run(amounts,frames,rule,pct)
                    audit=ioc_check.check_path(amounts,frames,trace,rule,pct,parsed)
                    audited.update(audit)
                    attempted=[(o['coin'],o['qty'],o['limit']) for o in trace['orders'] if not o['frame']]
                    require(requests is None or attempted==requests,'stress influenced initial instructions')
                    requests=attempted
                    traces[str(pct)][rule].append(dict(trace,window=i,t=basket['t']))
    require(timing,'no eligible windows')
    summaries={k:{r:rollup(v) for r,v in policies.items()} for k,policies in traces.items()}
    pairs={k:compare(sets) for k,sets in traces.items()}
    expected=len(timing)*len(inputs)
    require(all(s['paths']==expected for policies in summaries.values() for s in policies.values()),
            'wrong comparison count')
    report=dict(implementation=code,design=tape['id'],tape=digest(tape),traces=digest(traces),
                audit=dict(audited,paths=expected*len(source.DEPTHS)*len(source.RULES)),
                timing=timing,excluded_hour_boundaries=unscored,policies=summaries,paired=pairs,
                approved_for_trading=False,paper_hours=0,
                interpretation='Independent simulations on reused public books. Costs include only confirmed round trips. No inference on exchange fills, market impact or alpha.')
    return report,traces


def main():
    report,traces=evaluate(source.checked())
    if EVENTS.exists():
        require(canonical(traces)==canonical(load(EVENTS)),'order archive changed')
    else:
        save(EVENTS,traces)
    if REPORT.exists():
        require(canonical(report)==REPORT.read_text(),'execution comparison changed')
    else:
        source.publish(REPORT,report)
    print('Independent replay',report['audit'])
    for pct,sets in report['policies'].items():
        for rule,r in sets.items():
            print(pct,rule,r['outcomes'],'subsequent recovery',r['later_cover'],'unresolved',r['unresolved'])
    return report,traces


if __name__=='__main__':
    main()

