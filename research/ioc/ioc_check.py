"""Independent IOC replay. Price in microdollars, quantity in tenths, cash in 1e-7 USD."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal as D
from fractions import Fraction as Q

from history import HOUR
from ioc_samples import LOTS

USD = 10_000_000


def check(condition, problem):
    if not condition:
        raise ValueError(problem)


def fixed(x, unit):
    exact=Q(str(x))*unit
    check(exact.denominator==1,'not exactly representable')
    return int(exact)


def increment(micros, dp):
    # The price integer is always allowed. The lower tick bound comes from szDecimals.
    return 10**min(6,max(dp,len(str(micros))-5))


def ladder(frame, c):
    if 'failure' in frame:
        return None
    b=frame['books'][c]
    t=b['t']
    dp=LOTS[c]
    valid=(b['decimals']==dp and -2000<=frame['received']-t<=10000 and
           t//HOUR==frame['received']//HOUR and b['oracle']>0 and abs(b['funding'])<=.005
           and min(b['oi'],b['volume'])>=0)
    if not valid:
        return None
    ladders=[]
    for name in ('bids','asks'):
        rows=b[name]
        check(1<=len(rows)<=20,'invalid public depth')
        levels=[]
        for p,q in rows:
            price,units=fixed(p,1_000_000),fixed(q,10)
            check(price>0 and units>0 and price%increment(price,dp)==0
                  and units%10**(1-dp)==0,'invalid recorded tick or lot')
            levels.append((price,units))
        check([p for p,_ in levels]==sorted({p for p,_ in levels},reverse=name=='bids'),
              'bad depth order')
        ladders.append(levels)
    bid,ask=(s[0][0] for s in ladders)
    double_mid=bid+ask
    mark=Q(str(b['mark']))*2_000_000
    if ask<=bid or mark<=0 or abs(double_mid-mark)*100>double_mid:
        return None
    limits=[]
    for ratio in (9990,10010):
        raw=double_mid*ratio
        tick=increment(raw//20000,dp)
        denominator=tick*20000
        limits.append((raw//denominator if ratio>10000 else -(-raw//denominator))*tick)
    return dict(t=t,mid2=double_mid,limits=limits,levels=ladders,wide=(ask-bid)*20000>5*double_mid)


def screens(amounts, first, rule, frame):
    eligible,blocks={},{}
    for c,amount in amounts.items():
        book=first[c]
        if not book:
            if 'failure' in frame:
                blocks[c]='request failed'
            else:
                b=frame['books'][c]
                age=frame['received']-b['t']
                if b['decimals']!=LOTS[c]:
                    blocks[c]='size precision'
                elif not -2000<=age<=10000 or frame['received']//HOUR!=b['t']//HOUR:
                    blocks[c]='stale or future book'
                elif b['oracle']<=0 or abs(b['funding'])>.005 or min(b['oi'],b['volume'])<0:
                    blocks[c]='invalid public context'
                else:
                    blocks[c]='crossed or divergent book'
            continue
        if book['wide']:
            blocks[c]='wide spread'
            continue
        step=10**(1-LOTS[c])
        size=int(Q(str(amount))*2*USD//(book['mid2']*step))*step
        if size*book['limits'][0]<12*USD:
            blocks[c]='below minimum'
            continue
        needed=size*(2 if rule=='Reserve' else 1)
        if all(sum(q for p,q in book['levels'][j] if (1-2*j)*(p-book['limits'][j])>=0)>=needed
               for j in (0,1)):
            eligible[c]=-size
        else:
            blocks[c]='insufficient depth'
    if rule!='Separate' and set(eligible)!=set(amounts):
        blocks.update(dict.fromkeys(eligible,'basket veto'))
        eligible={}
    return eligible,blocks


def check_path(amounts, frames, trace, rule, pct, parsed=None):
    """Compare every action against the independently reconstructed inventory."""
    if parsed is None:
        parsed=[{c:ladder(f,c) for c in amounts} for f in frames]
    ready,blocks=screens(amounts,parsed[0],rule,frames[0])
    check(trace['rule']==rule and trace['pct']==pct and
          trace['blocked']==blocks, 'different entry screen')
    inventory=dict.fromkeys(amounts,0)
    actual=iter(trace['orders'])
    gross=turnover=fills=unobserved=0
    skipped=[]
    for i in range(4):
        for c in sorted(amounts):
            start=frames[i]['received']
            b=parsed[i][c]
            if i==0:
                qty=ready.get(c)
            elif inventory[c] is not None and inventory[c]<0:
                if not b:
                    skipped.append((i,c))
                    continue
                qty=-inventory[c]
            else:
                continue
            if not qty:
                continue
            order=next(actual,None)
            side=int(i>0)
            limit=b['limits'][side]
            check(order and order['coin']==c and order['frame']==i and order['decided']==start
                  and order['book']==b['t'] and order['reduce_only'] is bool(i)
                  and fixed(order['qty'],10)==qty and fixed(order['mid'],2_000_000)==b['mid2']
                  and fixed(order['limit'],1_000_000)==limit, 'order differs from first book')
            nxt=parsed[i+1][c]
            if not nxt or not (b['t']<nxt['t'] and start<nxt['t']<=start+15000):
                check(all(order[k] is None for k in ('observed','filled','notional','canceled',
                        'fee','shortfall','levels')) and
                      order['result'] not in ('full','partial','expired'), 'unknown booked as certain')
                inventory[c]=None
                unobserved+=1
                continue
            size=cost=levels=0
            step=10**(1-LOTS[c])
            for p,q in nxt['levels'][side]:
                if (p-limit)*qty>0 or size==abs(qty):
                    break
                used=min(abs(qty)-size,(q*pct//(step*100))*step)
                size+=used
                levels+=int(used>0)
                cost+=p*used
            sign=1 if side else -1
            filled=size*sign
            result='full' if size==abs(qty) else ('partial' if size else 'expired')
            check(order['result']==result and order['observed']==nxt['t'] and
                  fixed(order['filled'],10)==filled and order['levels']==levels and
                  fixed(order['notional'],USD)==cost and fixed(order['canceled'],10)==abs(qty)-size
                  and fixed(order['shortfall'],2*USD)==2*sign*cost-filled*b['mid2']
                  and fixed(order['fee'],USD*100_000)==45*cost, 'incorrect execution or accounting')
            inventory[c]+=filled
            check(inventory[c]<=0, 'accidental long')
            gross-=cost*sign
            turnover+=cost
            fills+=int(size>0)
        if i==0:
            status=('unknown' if None in inventory.values() else 'full' if inventory==ready else
                    'partial' if any(inventory.values()) else 'none')
            check(trace['entry']==status,'incorrect basket classification')
    check(next(actual,None) is None and skipped==[(s['frame'],s['coin']) for s in trace['skipped']],
          'extra order or missing exit reason')
    check({c:None if q is None else fixed(q,10) for c,q in trace['positions'].items()}==inventory,
          'unexplained position')
    flat=all(x==0 for x in inventory.values())
    check(trace['flat'] is flat and fixed(trace['fees'],USD*100_000)==45*turnover and
          (fixed(trace['net'],USD*100_000)==gross*100_000-45*turnover if flat
           else trace['net'] is None), 'unexplained balance')
    return dict(fills=fills,unknown=unobserved,orders=len(trace['orders']),flat=flat)

