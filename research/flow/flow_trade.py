"""Revalue a fixed forecast on later books. No external order, position or signing support."""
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

from history import COINS, HOUR, DAY, digest
import ioc_depth as depth
from flow_alpha import MINUTE, MODELS, check, validate

FEE=D('.00045')
OPEN=4*MINUTE
CLOSE=49*MINUTE
START=D('10000')
SHOCK={'Liquidation or open interest shock','Extreme funding','Oracle divergence'}


def where(frames,t):
    i=next((j for j,r in enumerate(frames) if r['t']>=t),None)
    check(i is not None and frames[i]['t']-t<=180_000 and i+1<len(frames),'missing reference quote')
    return i


def book(frame,c):
    b=frame['books'][c]
    levels=[[(D(str(p)),D(str(q))) for p,q in b[k]] for k in ('bids','asks')]
    lot=D(1).scaleb(-depth.DIGITS[c])
    for j,side in enumerate(levels):
        check(1<=len(side)<=20 and all(p>0 and q>0 and p%depth._tick(p,depth.DIGITS[c])==0 and
              q%lot==0 for p,q in side) and all((p2-p1)*(2*j-1)>0
              for (p1,_),(p2,_) in zip(side,side[1:])), 'malformed ladder')
    bid,ask=(s[0][0] for s in levels)
    check(bid<ask,'crossed book')
    return levels,(bid+ask)/2


def labels(t,frames):
    validate(t,frames)
    i=where(frames,t+OPEN)+1
    j=where(frames,t+CLOSE)+1
    check(i<j,'inverted outcome')
    y={}
    for c in COINS:
        for k in (i,j):
            ref=frames[k-1]
            check(max(ref['t'],ref['books'][c]['t'])<frames[k]['books'][c]['t'],
                  'missing delayed label book')
        check(t<frames[i]['books'][c]['t']<frames[j]['books'][c]['t']<t+HOUR,'outcome clock')
        y[c]=float(10000*(book(frames[j],c)[1]/book(frames[i],c)[1]-1))
    return dict(t=t,entry=frames[i]['t'],matured=frames[j]['t'],y=y)


def fresh():
    return dict(balance=str(START),peak=str(START),day=None,opening=str(START),daily=False,
                halt=False,unresolved=False,worst=0.,filled=0)


def watch(account,t,equity):
    if account['day']!=t//DAY:
        check(account['day'] is None or account['day']<t//DAY,'reverse day')
        account.update(day=t//DAY,opening=account['balance'],daily=False)
    peak=max(D(account['peak']),equity)
    drawdown=1-equity/peak
    account.update(peak=str(peak),worst=max(account['worst'],float(drawdown)),
                   daily=account['daily'] or equity<=D(account['opening'])*D('.98'),
                   halt=account['halt'] or drawdown>=D('.08'))
    return account['daily'] or account['halt'] or account['unresolved']


def execution(c,frames,i,q):
    a,b=frames[i:i+2]
    check(q!=0 and a['t']<b['books'][c]['t'] and a['books'][c]['t']<b['books'][c]['t']
          and b['t']-a['t']<=180_000,'missing delayed execution book')
    _,mid=book(a,c)
    limit=depth.bound(mid,q>0,depth.DIGITS[c])
    ladder,after=book(b,c)
    sweep=depth.walk(ladder,q,limit)
    units=D(sweep['covered']).copy_sign(q) or D(0)
    cost=D(sweep['notional'])
    signed=cost if units>0 else -cost
    fee=cost*FEE
    shortfall=signed-units*mid
    return dict(t=a['t'],observed=b['t'],stamp=b['books'][c]['t'],mid=str(mid),later_mid=str(after),
                qty=str(q),limit=str(limit),filled=str(units),canceled=str(abs(q-units)),
                notional=str(cost),fee=str(fee),shortfall=str(shortfall),
                cash=str(-signed-fee),stress=str(fee+max(D(0),shortfall)))


def screen(c,frames,i,action):
    check(type(action['side']) is int and action['side'] in (-1,1) and
          type(action['usd']) is int and 100<=action['usd']<=500 and action['usd']%25==0,
          'invalid forecast budget')
    frame=frames[i]
    s=frame['markets'][c]
    if frame['guard'] or s['block'] or s['spread_bps']>5:
        return None,'market veto'
    levels,mid=book(frame,c)
    lot=D(1).scaleb(-depth.DIGITS[c])
    q=(D(action['usd'])/mid).quantize(lot,rounding=ROUND_DOWN)*action['side']
    if abs(q)*mid<12:
        return None,'below minimum'
    for side in (q,-q):
        limit=depth.bound(mid,side>0,depth.DIGITS[c])
        if not depth.walk(levels,side,limit)['full']:
            return None,'thin book'
    return q,None


def run(t,frames,action,previous):
    state=previous.copy()
    opening=D(state['balance'])
    position=move=stress=fees=D(0)
    orders=[]
    def result(reason):
        flat=position==0 and not state['unresolved']
        if flat:
            state['balance']=str(opening+move)
        return dict(reason=reason,orders=orders,position=str(position) if not previous['unresolved'] else None,
                    net=str(move) if flat else None,stress_cost=str(stress),fees=str(fees),state=state)
    def trade(c,i,q):
        nonlocal position,move,stress,fees
        record=execution(c,frames,i,q)
        units=D(record['filled'])
        if position:
            check(q==-position and abs(units)<=abs(position),'position reversal')
        position+=units
        move+=D(record['cash'])
        stress+=D(record['stress'])
        fees+=D(record['fee'])
        orders.append(record)
    if watch(state,t,opening):
        return result('stopped')
    if not action:
        return result('abstain')
    c=action['coin']
    check(c in COINS,'unregistered instrument')
    i=where(frames,t+OPEN)
    q,block=screen(c,frames,i,action)
    if block:
        return result(block)
    trade(c,i,q)
    if not position:
        return result('expired')
    state['filled']+=1
    exits=0
    reason=None
    for j in range(i+1,len(frames)):
        r=frames[j]
        mark=D(str(r['books'][c]['mark']))
        equity=opening+move+position*mark
        if watch(state,r['t'],equity):
            reason='risk exit'
        if not position:
            return result(reason or 'closed')
        if r['guard'] or r['markets'][c]['block'] in SHOCK:
            reason=reason or 'market exit'
        if r['t']>=t+CLOSE:
            reason=reason or 'scheduled exit'
        if reason:
            if exits==3 or j+1==len(frames):
                break
            trade(c,j,-position)
            exits+=1
    state['unresolved']=True
    return result('unresolved')


def outcome(t,frames,forecast,previous):
    check(forecast['t']==t and forecast['id']==digest({k:v for k,v in forecast.items() if k!='id'}),
          'forecast identity')
    label=labels(t,frames)
    rows={name:run(t,frames,forecast['policies'][name]['action'],previous[name]) for name in MODELS}
    return dict(label=label,accounts=rows)

