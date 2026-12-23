"""Causal, short-only basket execution simulator. No transport or account connection.

An order's collar and quantity are final before observing the following frame.
None in positions denotes an unobserved order outcome, never an assumed cancel.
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
from decimal import Decimal as D, ROUND_DOWN

import ioc_depth as depth
from ioc_depth import require
from ioc_samples import LOTS, RULES, DEPTHS, FRAMES, PAUSE
from history import HOUR

FEE = D('0.00045')
ZERO = D(0)


def number(x):
    require(type(x) in (int,float,D), 'non-numeric input')
    n = D(str(x))
    require(n.is_finite() and abs(n) < D('1e14'), 'nonfinite or excessive input')
    return n


def parse(frame, coin):
    """Return two validated Decimal ladders, midpoint and exchange time."""
    require('books' in frame, 'request failed')
    book = frame['books'][coin]
    dp = LOTS[coin]
    require(type(book['decimals']) is int and book['decimals']==dp, 'size precision')
    stamp = book['t']
    require(type(stamp) is int and -2000<=frame['received']-stamp<=10000 and
            frame['received']//HOUR==stamp//HOUR, 'stale or future book')
    require(number(book['oracle'])>0 and number(book['oi'])>=0 and number(book['volume'])>=0
            and abs(number(book['funding']))<=D('.005'), 'invalid public context')
    sides = []
    for key, direction in (('bids',-1),('asks',1)):
        levels = book[key]
        require(type(levels) is list and 1<=len(levels)<=20, 'empty or excessive depth')
        side=[]
        for row in levels:
            require(type(row) in (list,tuple) and len(row)==2, 'invalid level')
            p, q = map(number, row)
            require(p>0 and q>0 and p%depth._tick(p,dp)==0 and q%D(1).scaleb(-dp)==0,
                    'invalid tick or lot')
            require(not side or direction*(p-side[-1][0])>0, 'unordered levels')
            side.append((p,q))
        sides.append(side)
    bid,ask=(s[0][0] for s in sides)
    mid=(bid+ask)/2
    mark=number(book['mark'])
    require(0<bid<ask and mark>0 and abs(mid-mark)<=mid*D('.01'), 'crossed or divergent book')
    return sides,mid,stamp


def quote(frame, coin):
    try:
        return parse(frame,coin), None
    except depth.GuardError as e:
        return None, str(e)
    except (KeyError, TypeError, ValueError, ArithmeticError, IndexError):
        return None, 'malformed book'


def validate(amounts, frames, rule, pct):
    require(rule in RULES and type(pct) is int and pct in DEPTHS, 'unknown experiment')
    require(type(amounts) is dict and amounts and amounts.keys()<=LOTS.keys(), 'invalid markets')
    sizes = {c:number(v) for c,v in amounts.items()}
    require(all(0<n<=650 for n in sizes.values()) and sum(sizes.values())<=1300,
            'requested risk budget')
    require(type(frames) is list and len(frames)==FRAMES, 'five frames required')
    prior = None
    for f in frames:
        require(type(f) is dict and type(f.get('started')) is type(f.get('received')) is int and
                0<=f['started']<=f['received'] and
                (prior is None or prior+PAUSE-5<=f['started']) and
                ('books' in f)!=('failure' in f), 'bad frame or clock')
        prior=f['received']
    require(frames[0]['started']//HOUR==prior//HOUR,'funding boundary')
    return sizes


def request(coin, frame, i, qty, observation):
    _,mid,stamp=observation
    return dict(coin=coin, frame=i, decided=frame['received'], book=stamp, qty=str(qty),
                limit=str(depth.bound(mid,qty>0,LOTS[coin])), mid=str(mid), reduce_only=qty>0)


def plan(amounts, initial, rule):
    """Form all entry instructions exclusively from the first observation."""
    orders,blocked={},{}
    for c in sorted(amounts):
        observation,issue=quote(initial,c)
        if issue:
            blocked[c]=issue
            continue
        levels,mid,_=observation
        if (levels[1][0][0]-levels[0][0][0])*10000>5*mid:
            blocked[c]='wide spread'
            continue
        q=(amounts[c]/mid).quantize(D(1).scaleb(-LOTS[c]),rounding=ROUND_DOWN)
        order=request(c,initial,0,-q,observation)
        if q*D(order['limit'])<12:
            blocked[c]='below minimum'
            continue
        factor=2 if rule=='Reserve' else 1
        if any(not depth.walk(levels,v,depth.bound(mid,v>0,LOTS[c]))['full']
               for v in (-factor*q,factor*q)):
            blocked[c]='insufficient depth'
            continue
        orders[c]=order
    if rule!='Separate' and blocked:
        for c in orders:
            blocked[c]='basket veto'
        orders.clear()
    require(sum(abs(D(o['qty']))*D(o['mid']) for o in orders.values())<=1300,'planned gross')
    return orders,blocked


def resolve(order, following, pct):
    """A missing or noncausal later book supplies no execution evidence."""
    c=order['coin']
    observation,issue=quote(following,c)
    if not issue:
        sides,_,t=observation
        if not (order['book']<t and 0<t-order['decided']<=15000):
            issue='no timely later book'
    if issue:
        return dict(order, result=issue, observed=None, filled=None, notional=None, fee=None,
                    canceled=None, levels=None, shortfall=None)
    qty=D(order['qty'])
    if pct!=100:
        lot=D(1).scaleb(-LOTS[c])
        sides=[[(p,b) for p,q in side if (b:=(q*pct/100).quantize(lot,rounding=ROUND_DOWN))]
               for side in sides]
    trade=depth.walk(sides,qty,D(order['limit']))
    filled=D(trade['covered']).copy_sign(qty) or ZERO
    value=D(trade['notional'])
    signed=value if qty>0 else -value
    return dict(order, result='full' if trade['full'] else ('partial' if filled else 'expired'),
                observed=t, filled=str(filled), notional=str(value), fee=str(value*FEE),
                canceled=str(abs(qty-filled)), levels=trade['levels'],
                shortfall=str(signed-filled*D(order['mid'])))


def run(amounts, frames, rule='Together', pct=100):
    sizes=validate(amounts,frames,rule,pct)
    pending,blocked=plan(sizes,frames[0],rule)
    positions=dict.fromkeys(sorted(sizes),ZERO)
    orders,skipped=[],[]
    cash=fees=ZERO
    entry='none'
    for i,following in enumerate(frames[1:]):
        for c,order in pending.items():
            require(order['frame']==i and positions[c] is not None and
                    (i==0 and D(order['qty'])<0 or i>0 and D(order['qty'])==-positions[c]>0),
                    'invalid order sequence')
            fill=resolve(order,following,pct)
            orders.append(fill)
            if fill['filled'] is None:
                positions[c]=None
                continue
            q=D(fill['filled'])
            value=D(fill['notional'])
            fees+=D(fill['fee'])
            cash+=value if q<0 else -value
            positions[c]+=q
            require(positions[c]<=0, 'cover exceeded short')
        if i==0:
            if None in positions.values():
                entry='unknown'
            elif len(orders)==len(sizes) and all(o['result']=='full' for o in orders):
                entry='full'
            elif any(positions.values()):
                entry='partial'
        pending={}
        if i+2==len(frames):
            break
        # Always reduce known shorts, even if a different leg cannot be confirmed.
        for c,q in positions.items():
            if q is None or q==0:
                continue
            obs,problem=quote(following,c)
            if problem:
                skipped.append(dict(frame=i+1,coin=c,reason=problem))
            else:
                pending[c]=request(c,following,i+1,-q,obs)
    flat=all(q==0 for q in positions.values())
    return dict(rule=rule,pct=pct,blocked=blocked,entry=entry,positions={
                c:str(q) if q is not None else None for c,q in positions.items()},
                flat=flat,fees=str(fees),net=str(cash-fees) if flat else None,
                orders=orders,skipped=skipped)

