"""Receipts and cost attribution for the fixed passive execution study."""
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
from statistics import fmean, median
import json

import queue_capture as source
import queue_check as audit
import queue_model as model
from history import ROOT, digest
from touch_feed import COINS, require


def average(xs):
    return fmean(xs) if xs else None


def provenance(raw):
    out=[]
    for s in raw['sessions']:
        markets={}
        for c in COINS:
            events=[e for e in s['events'] if e[2]==c]
            groups={}
            for key,kind in [('quotes','q'),('trades','p')]:
                batch=[e for e in events if e[1]==kind]
                lag=[e[0]-e[3] for e in batch]
                gaps=[b[0]-a[0] for a,b in zip(batch,batch[1:])]
                groups[key]=dict(n=len(batch),median_ms=median(lag) if lag else None,
                                 min_ms=min(lag,default=None),max_ms=max(lag,default=None),
                                 longest_gap_ms=max(gaps,default=None))
            markets[c]=groups
        out.append(dict(start=s['start'],end=s['end'],reason=s['reason'],
                        ignored=s['ignored'],markets=markets))
    return dict(start=raw['began'],end=raw['ended'],attempts=raw['attempts'],sessions=out)


def cost_change(r,policy):
    """Matched full sizes only. A positive change is a saving over immediate crossing."""
    routes=r['paths']
    early=routes['Cross']
    route=routes[policy]
    require(not D(early['left']) and not D(route['left']),'partial order in price attribution')
    mid=(D(r['initial'][4])+D(r['initial'][6]))/2
    size=model.SIZE[r['coin']]
    scale=10000/(mid*size)
    sign=1 if r['side']=='buy' else -1
    opposite=6 if sign==1 else 4
    reference=D(r['arrival'][opposite])
    passive=D(r['initial'][10-opposite])
    later=reference if policy=='Cross' else D(r['fallback'][opposite])
    fee=(D(early['fees'])-D(route['fees']))*scale
    maker=sign*D(route['maker'])*(reference-passive)*scale
    wait=sign*D(route['taker'])*(reference-later)*scale
    total=(D(early['cost'])-D(route['cost']))*scale
    require(abs(total-(fee+maker+wait))<D('1e-14'),'unbalanced execution cost')
    return dict(fees=float(fee),passive_price=float(maker),delayed_price=float(wait),
                net=float(total))


def shortfall(row,policy):
    """Separate the displayed quantity constraint from a price outside the collar."""
    path=row['paths'][policy]
    if not D(path['left']):
        return None
    book=row['arrival' if policy=='Cross' else 'fallback']
    sign,index=(1,6) if row['side']=='buy' else (-1,4)
    far=D(row['initial'][index])
    outside=sign*(D(book[index])-far)*2000>far
    if outside:
        require(not D(path['taker']),'outside simulated price guard')
        return 'price'
    require(D(path['taker'])==D(book[index+1]),'size not exhausted')
    return 'depth'


def post_fill(row,policy):
    """Signed midpoint change vs the simulated passive price, before fees."""
    if D(row['paths'][policy]['maker'])==0:
        return None
    s=1 if row['side']=='buy' else -1
    price=D(row['initial'][4 if s>0 else 6])
    later=(D(row['fallback'][4])+D(row['fallback'][6]))/2
    return float(s*(later/price-1)*10000)


def diagnostics(rows,summary):
    complete=[r for r in rows if r['reason'] is None]
    routes={}
    for k in model.PATHS:
        counts=Counter(shortfall(r,k) for r in complete)
        misses={x:counts[x] for x in ('price','depth')}
        paired=[r for r in complete if all(not D(r['paths'][x]['left']) for x in (k,'Cross'))]
        changes=[cost_change(r,k) for r in paired]
        parts={u:average([x[u] for x in changes]) for u in
               ('fees','passive_price','delayed_price','net')}
        observed=summary['total']['paths'][k]
        require(len(paired)==observed['comparable'] and
                sum(misses.values())==observed['incomplete'] and
                (not changes or abs(parts['net']-observed['savings_bp'])<1e-9),
                'mismatched price changes or completion')
        moves=[move for r in complete if (move:=post_fill(r,k)) is not None]
        require(len(moves)==observed['maker'],'missing passive revaluation')
        routes[k]=dict(attribution_bp=parts,misses=misses,post_fill_bp=average(moves),
                       adverse=sum(x<0 for x in moves),improved=sum(x>0 for x in moves))
    return routes


def build(raw,plan):
    rows=model.replay(raw,plan)
    counters=audit.verify(raw,plan,rows)
    metrics=model.summarize(rows)
    require(counters['valid']==metrics['total']['usable'] and counters['joined']==metrics['total']['joined']
            and counters['paths']==counters['valid']*4 and
            counters['rows']==counters['skipped']+counters['valid']==model.COUNT*4,'audit mismatch')
    return dict(plan=plan['id'],start=plan['start'],tape=raw['hash'],capture=provenance(raw),
                audit=counters,rows=rows,metrics=metrics,diagnostics=diagnostics(rows,metrics),
                checksums={f:sha256((ROOT/f).read_bytes()).hexdigest() for f in
                           ('queue_check.py','queue_score.py')})


def report():
    doc=build(*source.read())
    return dict(id=digest(doc),**doc)


def run():
    result=report()
    if source.PROOF.exists():
        require(json.loads(source.PROOF.read_text())==result,'changed execution results')
    else:
        source.once(source.PROOF,result)
    print('Independent audit',result['audit'])
    print('Execution screen',result['metrics']['checks'])


if __name__=='__main__':
    run()
