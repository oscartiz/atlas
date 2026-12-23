"""Public spot/perp book feasibility probe. Does not change historical results."""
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
from math import floor,isfinite
from statistics import median
import json
import sys
import time

from history import EVIDENCE,canonical,digest,load,now,save,write
import market
from pair_depth import mid,price
from pair_sim import SPOT_FEE,FEE
from unit_data import SLOTS,check,plan

ROUNDS=3
BOOKS=EVIDENCE/'unit-books.json.gz'
SUMMARY=EVIDENCE/'unit-depth.json'
NOTIONAL=1700.


def request(symbol):
    start=now()
    obj=market._info(dict(type='l2Book',coin=symbol))
    received=now()
    if not obj:
        raise ValueError('No book returned')
    check(obj['coin']==symbol,'Wrong symbol')
    bids,asks=obj['levels']
    return dict(symbol=symbol,t=obj['time'],received=received,start=start,
                bids=[[float(x['px']),float(x['sz'])] for x in bids],
                asks=[[float(x['px']),float(x['sz'])] for x in asks])


def observe(coin):
    row=dict(coin=coin,time=now())
    for key,symbol in (('initial',coin),('spot','@'+str(SLOTS[coin][0])),('later',coin)):
        if key=='later':
            time.sleep(2)
        try:
            row[key]=request(symbol)
        except (OSError,TypeError,ValueError,KeyError,IndexError) as exc:
            row['failure']=dict(leg=key,error=type(exc).__name__,t=now())
            break
    return row


def collect():
    check(not BOOKS.exists() and not SUMMARY.exists(),'Sampling already complete')
    result=dict(start=now(),plan=plan()['id'],samples=[])
    for i in range(ROUNDS):
        for coin in SLOTS:
            row=observe(coin)
            result['samples'].append(row)
            print('Sample',i+1,coin,flush=True)
            time.sleep(max(0,5-(now()-row['time'])/1000))
    result['end']=now()
    save(BOOKS,result)


def valid(b,symbol):
    check(b['symbol']==symbol and type(b['t']) is int and b['received']>=b['start'],
          'Quote identity or time error')
    for side,direction in (('bids',-1),('asks',1)):
        levels=b[side]
        if not levels:
            return False
        check(all(isfinite(px) and isfinite(size) and min(px,size)>0 for px,size in levels)
              and all(direction*(b[0]-a[0])>0 for a,b in zip(levels,levels[1:])),'Bad market depth')
    return b['bids'][0][0]<b['asks'][0][0] and -1000<=b['received']-b['t']<=5000


def measure(row):
    coin=row['coin']
    index,_,sd,pd,_=SLOTS[coin]
    result=dict(coin=coin,t=row['time'],usable=False)
    if 'failure' in row:
        return dict(result,reason='Request failed on '+row['failure']['leg'])
    a,s,b=(row[k] for k in ('initial','spot','later'))
    for stage,book,symbol in (('initial',a,coin),('spot',s,f'@{index}'),('later',b,coin)):
        if not valid(book,symbol):
            return dict(result,reason='Empty, stale or crossed '+stage+' book')
    lag=b['t']-s['t']
    if (not -500<=s['t']-a['t']<=5000 or not 500<=lag<=10000 or
            s['start']<a['received'] or b['start']<s['received']):
        return dict(result,reason='Sampling skew')
    sm,pm=mid(s),mid(a)
    scale=10**min(sd,pd)
    q=floor(NOTIONAL*scale/max(sm,pm))/scale
    result.update(quantity=q,lag_ms=lag,basis_bp=1e4*(pm/sm-1),
        spot_spread_bp=1e4*(s['asks'][0][0]-s['bids'][0][0])/sm)
    if not q or q*min(sm,pm)<12:
        return dict(result,reason='Below minimum quantity')
    if abs(pm/sm-1)>.005:
        return dict(result,reason='Basis veto')
    buy,sell=price(s,q,sm),price(s,-q,sm)
    if None in (buy,sell):
        return dict(result,reason='Spot depth')
    entry,exit_=price(a,-q,pm),price(a,q,pm)
    if None in (entry,exit_):
        return dict(result,reason='Perpetual depth')
    short,cover=price(b,-q,pm),price(b,q,pm)
    if None in (short,cover):
        return dict(result,reason='Delayed perpetual depth')
    fee=(buy+sell)*SPOT_FEE+(entry+exit_)*FEE
    bp=1e4/((sm+pm)/2)
    result.update(usable=True,reason='Quoted',immediate_bp=bp*(buy-sell+exit_-entry+fee),
                  entry_delay_bp=bp*(entry-short),exit_delay_bp=bp*(cover-exit_))
    return result


def summarize(record):
    rows=record['samples']
    check(record['plan']==plan()['id'] and [r['coin'] for r in rows]==list(SLOTS)*ROUNDS and
          record['start']<=rows[0]['time']<=rows[-1]['time']<=record['end'] and
          all(a['time']<b['time'] for a,b in zip(rows,rows[1:])),'Wrong book series')
    results=[measure(r) for r in rows]
    stats={}
    for coin in SLOTS:
        group=[r for r in results if r['coin']==coin]
        ok=[r for r in group if r['usable']]
        stats[coin]=dict(observed=len(group),usable=len(ok),reasons=dict(Counter(r['reason'] for r in group)),
            median_bp=median(x['immediate_bp'] for x in ok) if ok else None,
            worst_delay_bp=max(max(r['entry_delay_bp'],r['exit_delay_bp']) for r in ok) if ok else None)
    return dict(source=digest(record),start=record['start'],end=record['end'],notional=NOTIONAL,
                stats=stats,samples=results,approved_for_trading=False)


def run():
    result=summarize(load(BOOKS))
    if SUMMARY.exists():
        check(json.loads(SUMMARY.read_text())==result,'Book evidence changed')
    else:
        write(SUMMARY,canonical(result).encode())
    print(json.dumps(result['stats'],indent=2))


if __name__=='__main__':
    if sys.argv[1:]==['collect']:
        collect()
    elif len(sys.argv)!=1:
        raise SystemExit('usage: python3 research/unit/unit_depth.py [collect]')
    run()
