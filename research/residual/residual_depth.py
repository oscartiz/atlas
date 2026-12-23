"""Public book feasibility diagnostic. Cannot issue or alter a forecast or order."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import json
from math import floor,isfinite
from statistics import median
import sys
import time

import market
import risk
import residual_search as search
import residual_transfer as study
from residual_model import check
from history import EVIDENCE,ROOT,now,load,save,digest,canonical,write

ROUNDS=6
EVERY=90
SIZES=(150,600)
SAMPLES=EVIDENCE/'residual-books.json.gz'
RESULT=EVIDENCE/'residual-depth.json'
WORK=ROOT.parents[1]/'work'/'residual-probe'


def design():
    return dict(transfer=study.registered()['id'],rounds=ROUNDS,every=EVERY,sizes=list(SIZES),
                assets=study.FRESH,delay_seconds=2,code=search.fingerprint(['residual_depth.py']),
                intended_use='Diagnostic only. Independent current quotes, no change to the historical data or testing rules.')


def take():
    row=dict(started=now())
    try:
        row['books']=market.snapshots(study.FRESH)
    except (ValueError,TimeoutError,KeyError,OSError,IndexError,TypeError) as exc:
        row['failure']=type(exc).__name__
    row['received']=now()
    return row


def collect():
    check(not any(p.exists() for p in (WORK,SAMPLES,RESULT)),'already attempted')
    WORK.mkdir()
    raw=dict(spec=design(),started=now(),rounds=[])
    write(WORK/'start.json',canonical(raw).encode())
    for i in range(ROUNDS):
        due=raw['started']+i*EVERY*1000
        time.sleep(max(0,(due-now())/1000))
        write(WORK/f'{i}.intent',str(now()).encode())
        initial=take()
        time.sleep(2)
        follow=take()
        record=dict(first=initial,next=follow)
        write(WORK/f'{i}.json',canonical(record).encode())
        raw['rounds'].append(record)
        print('Completed paired book sample',i+1,'of',ROUNDS,flush=True)
    raw['finished']=now()
    save(SAMPLES,raw)


def inspect(book,c,received):
    check(book['decimals']==study.FRESH[c] and type(book['t']) is int and
          all(isfinite(book[k]) for k in ('oi','volume','funding','oracle','mark'))
          and min(book['oi'],book['volume'])>=0 and abs(book['funding'])<=.005
          and min(book['oracle'],book['mark'])>0,'unexpected public snapshot')
    for side,order in (('bids',1),('asks',-1)):
        rows=book[side]
        check(rows and all(isfinite(p+q) and min(p,q)>0 for p,q in rows) and
              all(order*(x[0]-y[0])>0 for x,y in zip(rows,rows[1:])),'unordered level')
    try:
        mid,spread=risk.check_book(book,received)
    except ValueError:
        return 'stale or divergent'
    if received-book['t']>10000:
        return 'stale or divergent'
    if spread>risk.LIMITS.max_spread_bps:
        return 'wide spread'
    return None


def probe(record,c,size):
    first,after=record['first'],record['next']
    if any('failure' in x for x in (first,after)):
        return dict(usable=False,reason='request failure')
    a,b=(x['books'][c] for x in (first,after))
    for book,stamp in ((a,first['received']),(b,after['received'])):
        problem=inspect(book,c,stamp)
        if problem:
            return dict(usable=False,reason=problem)
    lag=b['t']-a['t']
    if not 500<=lag<=15000:
        return dict(usable=False,reason='quote skew')
    mid,spread=risk.check_book(a,first['received'])
    unit=10**a['decimals']
    quantity=floor(size*unit/mid)/unit
    if quantity*mid<risk.LIMITS.min_order:
        return dict(usable=False,reason='minimum lot')
    prices=[]
    for row,book in ((first,a),(after,b)):
        for q in (-quantity,quantity):
            fill=risk.sweep(book,row['received'],q)
            if fill is None or abs(fill[0]-q)>1e-10:
                return dict(usable=False,reason='insufficient depth')
            prices.append(fill[1])
    bid,ask,later_bid,later_ask=prices
    return dict(usable=True,quantity=quantity,spread_bp=spread,lag=lag,
                sell_bp=(1-bid/mid)*10000,cover_bp=(ask/mid-1)*10000,
                delayed_sell_bp=(1-later_bid/mid)*10000,delayed_cover_bp=(later_ask/mid-1)*10000,
                round_trip_bp=10000*(ask-bid+risk.FEE*(ask+bid))/mid)


def summarize(raw):
    check(raw['spec']==design() and len(raw['rounds'])==ROUNDS and
          raw['started']>=study.registered()['time'],'bad probe binding')
    last=raw['started']
    for i,r in enumerate(raw['rounds']):
        x,y=r['first'],r['next']
        check(last<=x['started']<=x['received'] and x['started']>=raw['started']+i*EVERY*1000-5
              and x['received']+1995<=y['started']<=y['received']<=raw['finished'],'invalid sample times')
        for snapshot in (x,y):
            check(('books' in snapshot)!=('failure' in snapshot),'bad snapshot')
            if 'books' in snapshot:
                check(set(snapshot['books'])==set(study.FRESH),'bad market list')
        last=y['received']
    out={}
    for size in SIZES:
        rows=out[str(size)]={}
        for c in study.FRESH:
            measurements=[probe(r,c,size) for r in raw['rounds']]
            good=[r for r in measurements if r['usable']]
            rows[c]=dict(samples=measurements,usable=len(good),within_both=sum(
                max(x['sell_bp'],x['cover_bp'])<=10+1e-8 for x in good),
                within_delay=sum(max(x['delayed_sell_bp'],x['delayed_cover_bp'])<=10+1e-8 for x in good),
                median_round_trip_bp=median(x['round_trip_bp'] for x in good) if good else None)
    return dict(source=digest(raw),rounds=ROUNDS,started=raw['started'],finished=raw['finished'],
                approved_for_trading=False,observations=out)


def run():
    summary=summarize(load(SAMPLES))
    if RESULT.exists():
        check(summary==json.loads(RESULT.read_text()),'replay differs')
    else:
        write(RESULT,canonical(summary).encode())
    for size,coins in summary['observations'].items():
        print(size,'USD',*[sum(x[key] for x in coins.values()) for key in
              ('usable','within_both','within_delay')],'out of',ROUNDS*len(coins))


if __name__=='__main__':
    if sys.argv[1:]==['collect']:
        collect()
    elif sys.argv[1:]:
        raise SystemExit('usage: python3 research/residual/residual_depth.py [collect]')
    run()
