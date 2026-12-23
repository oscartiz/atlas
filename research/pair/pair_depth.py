"""Public L2 measurement only. No trading accounts or order methods."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import floor,isfinite
from statistics import median
import sys
import time

from history import EVIDENCE, now, save, load, canonical, digest, write
from market import _info, _side
from pair_history import SPOT,PERP
from pair_sim import SPOT_FEE,FEE

SAMPLES=EVIDENCE/'pair-books.json.gz'
SUMMARY=EVIDENCE/'pair-depth.json'


def read(asset):
    t=now()
    b=_info(dict(type='l2Book',coin=asset))
    end=now()
    bids,asks=b['levels']
    bids=_side(bids,bids=True)
    asks=_side(asks,bids=False)
    if b['coin']!=asset or not -1000<=end-b['time']<=5000 or bids[0][0]>=asks[0][0]:
        raise ValueError('stale or invalid order book')
    return dict(asset=asset,bids=bids,asks=asks,t=b['time'],received=end,latency=end-t)


def mid(b):
    return (b['asks'][0][0]+b['bids'][0][0])/2


def price(b,delta,reference):
    """Bounded depth on each leg, no assumed execution beyond the public book."""
    if not delta or not isfinite(delta) or not reference>0:
        raise ValueError('invalid request')
    sign=1 if delta>0 else -1
    amount=0.
    cost=0.
    for px,size in b['asks' if sign>0 else 'bids']:
        if min(px,size)<=0 or not isfinite(px+size):
            raise ValueError('invalid level')
        if sign*(px/reference-1)>.0012:
            break
        take=min(abs(delta)-amount,size)
        amount+=take
        cost+=px*take
        if amount>=abs(delta)-1e-9:
            return cost/amount
    return None


def measure(row,notional=1700.):
    initial,spot,later=(row[k] for k in ('initial','spot','later'))
    if (spot['asset'],initial['asset'],later['asset'])!=(SPOT,PERP,PERP):
        raise ValueError('wrong symbols')
    start,smid=mid(initial),mid(spot)
    qty=floor(notional/max(start,smid)*100)/100
    latency=later['t']-spot['t']
    result=dict(t=spot['t'],qty=qty,lag_ms=latency,basis_bps=10000*(start/smid-1),
                movement_bps=10000*(mid(later)/start-1))
    if not -500<=spot['t']-initial['t']<=5000 or not 500<=latency<=10000:
        return dict(result,usable=False,reason='sampling skew')
    a=price(spot,qty,smid)
    b=price(spot,-qty,smid)
    initial_bid=price(initial,-qty,start)
    initial_ask=price(initial,qty,start)
    delayed_bid=price(later,-qty,start)
    delayed_ask=price(later,qty,start)
    if None in (a,b,initial_bid,initial_ask):
        return dict(result,usable=False,reason='initial depth')
    if None in (delayed_bid,delayed_ask):
        return dict(result,usable=False,reason='second leg outside collar')
    reference=(smid+start)/2
    gross=(a-b+initial_ask-initial_bid)
    fees=(a+b)*SPOT_FEE+(initial_bid+initial_ask)*FEE
    return dict(result,usable=True,immediate_bps=10000*(gross+fees)/reference,
                delayed_entry_bps=10000*(initial_bid-delayed_bid)/reference,
                delayed_exit_bps=10000*(delayed_ask-initial_ask)/reference,
                spread_cost_usd=gross*qty,fees_usd=fees*qty)


def collect(count=24):
    if SAMPLES.exists():
        raise ValueError('depth experiment already captured')
    rows=[]
    for _ in range(count):
        t=now()
        try:
            initial=read(PERP)
            spot=read(SPOT)
            time.sleep(2.)
            later=read(PERP)
            rows.append(dict(initial=initial,spot=spot,later=later))
        except (ValueError,OSError,KeyError) as exc:
            rows.append(dict(t=t,error=type(exc).__name__))
        time.sleep(max(0,5-(now()-t)/1000))
    save(SAMPLES,rows)


def run():
    rows=load(SAMPLES)
    measured=[measure(r) if 'error' not in r else dict(t=r['t'],usable=False,reason=r['error']) for r in rows]
    good=[r for r in measured if r['usable']]
    stats={}
    for key in ('lag_ms','basis_bps','immediate_bps','delayed_entry_bps','delayed_exit_bps'):
        if good:
            values=[r[key] for r in good]
            stats[key]=dict(low=min(values),median=median(values),high=max(values))
    out=dict(data=digest(rows),observations=len(rows),usable=len(good),stats=stats,samples=measured)
    if SUMMARY.exists() and SUMMARY.read_text()!=canonical(out):
        raise ValueError('depth replay mismatch')
    if not SUMMARY.exists():
        write(SUMMARY,canonical(out).encode())
    print(len(good),len(rows),stats)


if __name__=='__main__':
    if sys.argv[1:]==['collect']:
        collect()
    elif len(sys.argv)!=1:
        raise SystemExit('usage: python3 research/pair/pair_depth.py [collect]')
    run()
