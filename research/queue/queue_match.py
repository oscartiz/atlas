"""Compare BTC/ETH public BBO updates received by two separate sockets.

Only the explicit capture command opens the observer database, read-only.
The two subscriptions share an exchange source. This check cannot detect
a quote missed by both, establish queue position or authenticate a fill.
"""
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
from decimal import Decimal
from statistics import median
import json
import sys
import time

from history import EVIDENCE, digest, load, save
import queue_capture as source
import queue_model as model
import touch_analysis
import touch_feed as f
import touch_tape
from touch_feed import require

DATA=EVIDENCE/'queue-match.json.gz'
REPORT=EVIDENCE/'queue-match.json'


def bounds(plan):
    start=plan['start']
    return start,start+model.COUNT*model.STEP


def select(rows,plan):
    """Include an earlier sealed batch and allow for receipt after the final venue event."""
    start,end=bounds(plan)
    before=[i for i,r in enumerate(rows) if r['payload']['t']<start-model.AGE]
    after=[i for i,r in enumerate(rows) if r['payload']['t']>=end+f.AGE]
    require(before and after,'missing observer boundary')
    return rows[before[-1]:after[0]+1]


def capture(plan):
    deadline=time.monotonic()+35
    while True:
        rows=touch_tape.tail(f.ARCHIVE,512)
        if rows and rows[-1]['payload']['t']>=bounds(plan)[1]+f.AGE:
            return select(rows,plan)
        require(time.monotonic()<deadline,'observer has not sealed the closing boundary')
        time.sleep(1)


def index(events,kind,plan):
    start,end=bounds(plan)
    out={}
    for receipt,channel,*payload in events:
        if channel!=kind:
            continue
        coin,stamp,*fields=payload
        if start-model.AGE<=stamp<end:
            key=(coin,stamp)
            require(key not in out,'ambiguous quote on one socket')
            book=fields if channel=='q' else fields[0]
            out[key]=(receipt,tuple(map(Decimal,book)))
    return out


def compare(keys,queue,observer):
    common=keys & queue.keys() & observer.keys()
    conflict=sorted(k for k in common if queue[k][1]!=observer[k][1])
    shifts=[abs(queue[k][0]-observer[k][0]) for k in common]
    return dict(queue=len(keys & queue.keys()),observer=len(keys & observer.keys()),
                queue_only=len((keys & queue.keys())-observer.keys()),
                observer_only=len((keys & observer.keys())-queue.keys()),
                common=len(common),identical=len(common)-len(conflict),conflicts=len(conflict),
                conflict_keys=[list(k) for k in conflict],
                median_absolute_ms=median(shifts) if shifts else None,
                p95_absolute_ms=touch_analysis.quantile(shifts,.95),max_absolute_ms=max(shifts,default=None))


def used(rows,queue,observer):
    """One reference per opportunity and stage. Buys and sells can share a quote."""
    result={}
    for stage in ('initial','arrival','fallback'):
        counts=Counter()
        keys=set()
        for r in rows:
            if r['reason'] is not None:
                continue
            event=r[stage]
            key=(r['coin'],event[3])
            require(key in queue and event[2]==r['coin'] and
                    queue[key]==(event[0],tuple(map(Decimal,event[4:]))),'unrecognized route quote')
            keys.add(key)
            counts['references']+=1
            if key not in observer:
                counts['missing']+=1
            elif observer[key][1]!=queue[key][1]:
                counts['conflicts']+=1
            else:
                counts['identical']+=1
        result[stage]=dict(unique=len(keys),**{k:counts[k] for k in
                           ('references','identical','conflicts','missing')})
    return result


def verify(raw,plan,rows):
    source.verify(raw,plan)
    touch_analysis.audit(rows)
    require(rows==select(rows,plan),'unexpected observer boundaries')
    start,end=bounds(plan)
    queue=index((e for s in raw['sessions'] for e in s['events']),'q',plan)
    observer=index((e for r in rows for e in r['payload']['events']),'quote',plan)
    keys={k for k in queue.keys() | observer.keys() if start<=k[1]<end}
    markets={coin:compare({k for k in keys if k[0]==coin},queue,observer) for coin in f.COINS}
    windows=[]
    for t in model.stamps(start):
        subset={k for k in keys if t<=k[1]<t+model.STEP}
        windows.append(dict(t=t,**compare(subset,queue,observer)))
    total=compare(keys,queue,observer)
    for name in ('queue','observer','common','identical','conflicts','queue_only','observer_only'):
        require(total[name]==sum(x[name] for x in windows)==sum(x[name] for x in markets.values()),
                'quote count disagreement')
    references=used(model.replay(raw,plan),queue,observer)
    return dict(plan=plan['id'],queue_hash=raw['hash'],observer_hash=digest(rows),
                first=rows[0]['seq'],last=rows[-1]['seq'],parent=rows[0]['prev'],head=rows[-1]['hash'],
                venue_start=start,venue_end_exclusive=end,total=total,markets=markets,windows=windows,
                references=references,approved_for_trading=False,orders=0,paper_hours=0)


def run(record=False):
    raw,plan=source.read()
    if record:
        require(not DATA.exists() and not REPORT.exists(),'match already captured')
        rows=capture(plan)
        doc=verify(raw,plan,rows)
        save(DATA,rows)
        source.once(REPORT,doc)
    else:
        doc=verify(raw,plan,load(DATA))
        require(json.loads(REPORT.read_text())==doc,'changed quote comparison')
    print('Two sockets', {k:v for k,v in doc['total'].items() if k!='conflict_keys'})
    print('Route references',doc['references'])
    return doc


if __name__=='__main__':
    if sys.argv[1:] not in ([],['capture']):
        raise SystemExit('usage: python3 -B queue_match.py [capture]')
    run(bool(sys.argv[1:]))
