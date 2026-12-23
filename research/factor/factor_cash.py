"""Independent joint IOC audit. Integer microdollar ticks and native lot counts.

Only the supplied four-frame window is used. No simulator, data or account imports.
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
from fractions import Fraction as Q
import re


MICRO = 1_000_000
HOUR = 3_600_000
FEE = Q(45,100_000)
DECIMAL = re.compile(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d{1,3})?')
OUTCOME = ('observed','filled','notional','fee','canceled','levels','shortfall')


def check(ok, message):
    if not ok:
        raise ValueError(message)


def amount(value, expected, field, tolerance=0):
    if expected is None:
        check(value is None, 'unexpected '+field)
    else:
        check(type(value) is str and DECIMAL.fullmatch(value) and
              abs(Q(value)-expected)<=tolerance, 'incorrect '+field)


def tick(micros, dp):
    # An integer price is always valid, otherwise retain at most five significant digits.
    return 10**min(6,max(dp,len(str(micros))-5))


def number(value):
    check(type(value) in (int,float), 'non-numeric input')
    check(abs(value)<10**14, 'nonfinite or excessive input')
    return Q(str(value))


def snapshot(frame, coin, dp):
    """Return the quote, or the reason its fills cannot be established."""
    try:
        check('books' in frame, 'request failed')
        book=frame['books'][coin]
        t=book['t']
        check(type(book['decimals']) is int and book['decimals']==dp, 'size precision')
        check(type(t) is int and -2000<=frame['received']-t<=10000 and
              t//HOUR==frame['received']//HOUR, 'stale or future book')
        check(number(book['oracle'])>0 and number(book['oi'])>=0 and number(book['volume'])>=0
              and abs(number(book['funding']))<=Q(1,200), 'invalid public context')
        sides=[]
        for key in ('bids','asks'):
            rows=book[key]
            check(type(rows) is list and 1<=len(rows)<=20, 'empty or excessive depth')
            levels=[]
            for row in rows:
                check(type(row) in (list,tuple) and len(row)==2, 'invalid level')
                p=number(row[0])*MICRO
                n=number(row[1])*10**dp
                check(p>0 and n>0 and n.denominator==1 and p.denominator==1
                      and int(p)%tick(int(p),dp)==0, 'invalid tick or lot')
                levels.append((int(p),int(n)))
            check([p for p,_ in levels]==sorted({p for p,_ in levels},reverse=key=='bids'),
                  'unordered levels')
            sides.append(levels)
        bid,ask=(side[0][0] for side in sides)
        mid2=bid+ask
        mark2=number(book['mark'])*2*MICRO
        check(bid<ask and mark2>0 and abs(mark2-mid2)*100<=mid2, 'crossed or divergent book')
        limits=[]
        for multiplier in (999,1001):
            target=mid2*multiplier
            step=tick(target//2000,dp)
            count,excess=divmod(target,2000*step)
            limits.append((count+int(multiplier==999 and excess>0))*step)
        return dict(t=t,mid2=mid2,wide=(ask-bid)*4000>mid2,limits=limits,sides=sides),None
    except ValueError as error:
        return None,str(error)
    except (KeyError,TypeError,ArithmeticError,IndexError):
        return None,'malformed book'


def screen(weights, books, lots):
    plan,blocked={},{}
    for c,w in weights.items():
        b,issue=books[c]
        if not b or b['wide']:
            blocked[c]=issue or 'wide spread'
            continue
        unit=10**lots[c]
        # int(Fraction) truncates toward zero, including for short legs.
        qty=int(Q(str(w))*9950*2*MICRO*unit/b['mid2'])
        if abs(qty)*b['limits'][qty>0]<12*MICRO*unit:
            blocked[c]='below minimum'
            continue
        for side,limit,sign in zip(b['sides'],b['limits'],(1,-1)):
            if sum(n for p,n in side if (p-limit)*sign>=0)<abs(qty):
                blocked[c]='insufficient depth'
        plan[c]=qty
    return ({} if blocked else plan),blocked


def execution(order, c, i, start, qty, unit, book, following, pct):
    buy=qty>0
    limit=book['limits'][buy]
    expected=dict(coin=c,frame=i,decided=start,book=book['t'],reduce_only=i>0)
    check(type(order) is dict and order.keys()==expected.keys()|set(OUTCOME)|{'qty','mid','limit','result'},
          'missing order or wrong order fields')
    check(all(type(order[k]) is type(v) and order[k]==v for k,v in expected.items()),
          'order identity or timing')
    mid=Q(book['mid2'],2*MICRO)
    amount(order['qty'],Q(qty,unit),'quantity')
    amount(order['mid'],mid,'midpoint')
    amount(order['limit'],Q(limit,MICRO),'limit')
    nxt,issue=following
    if nxt and not (max(start,book['t'])<nxt['t']<=start+15000):
        issue='no timely later book'
    if issue:
        check(order['result']==issue and all(order[k] is None for k in OUTCOME),
              'unknown fill recorded as known')
        return None,0,0
    sign=1 if buy else -1
    taken=spent=levels=0
    for p,n in nxt['sides'][buy]:
        if sign*(p-limit)>0 or taken==abs(qty):
            break
        size=min(n*pct//100,abs(qty)-taken)
        taken+=size
        spent+=p*size
        levels+=int(size>0)
    status='full' if taken==abs(qty) else 'partial' if taken else 'expired'
    check(order['result']==status and type(order['observed']) is int and order['observed']==nxt['t']
          and type(order['levels']) is int and order['levels']==levels, 'incorrect fill status')
    value=Q(spent,unit*MICRO)
    filled=Q(sign*taken,unit)
    amount(order['filled'],filled,'filled quantity')
    amount(order['canceled'],Q(abs(qty)-taken,unit),'canceled quantity')
    amount(order['notional'],value,'notional')
    amount(order['fee'],value*FEE,'fee')
    amount(order['shortfall'],sign*value-filled*mid,'shortfall')
    return sign*taken,-sign*value,value*FEE


def verify(weights, beta, frames, lots, pct, result):
    """Reconstruct every action from flat. A missing fill freezes only its own leg."""
    try:
        check(type(pct) is int and pct in (100,10,1) and len(frames)==4, 'wrong treatment')
        check(type(weights) is dict and weights and weights.keys()<=lots.keys() and
              all(type(lots[c]) is int and lots[c] in ((5,) if c=='BTC' else (0,1))
                  for c in weights), 'unknown contract or lot')
        check(all(type(w) in (float,int) and (w>0 if c=='BTC' else w<0) for c,w in weights.items())
              and sum(map(abs,weights.values()))<=.24+1e-12 and type(beta) in (int,float)
              and 0<=beta<=2, 'invalid allocation')
        check(type(result['orders']) is list and result['positions'].keys()==weights.keys(),
              'invalid order list or position names')
        beta=Q(str(beta))
        names=sorted(weights)
        books=[{c:snapshot(f,c,lots[c]) for c in names} for f in frames]
        plan,blocked=screen(weights,books[0],lots)
        check(result.get('blocked',blocked)==blocked and result.get('skipped',[])==[],
              'unexplained preflight or skipped exit')
        inventory=dict.fromkeys(names,0)
        orders=iter(result['orders'])
        gross=fees=0
        for i in range(3):
            for c in names:
                qty=plan.get(c) if i==0 else (-inventory[c] if inventory[c] else 0)
                if not qty:
                    continue
                b,_=books[i][c]
                fill,cash,fee=execution(next(orders,None),c,i,frames[i]['received'],qty,
                                        10**lots[c],b,books[i+1][c],pct)
                inventory[c]=None if fill is None else inventory[c]+fill
                gross+=cash
                fees+=fee
            if i==0:
                entry=('unknown' if None in inventory.values() else 'full' if inventory==plan
                       else 'partial' if any(inventory.values()) else 'none')
                check(result['entry']==entry, 'incorrect entry classification')
                values={c:Q(n*books[0][c][0]['mid2'],2*MICRO*10**lots[c])
                        for c,n in inventory.items() if n}
                mismatch=None if entry=='unknown' else sum(
                    value*(1 if c=='BTC' else beta) for c,value in values.items())
                # The simulator may round the product of beta and short notional.
                amount(result['mismatch'],mismatch,'initial hedge mismatch',Q(1,10**12))
                if 'entry_value' in result:
                    total=None if entry=='unknown' else sum(map(abs,values.values()))
                    amount(result['entry_value'],total,'initial gross')
            if i==1 and 'retry_needed' in result:
                retry=None if None in inventory.values() else any(inventory.values())
                check(result['retry_needed'] is retry, 'incorrect first exit status')
        check(list(orders)==[], 'unexpected extra order')
        for c,n in inventory.items():
            amount(result['positions'][c],None if n is None else Q(n,10**lots[c]),'position')
        flat=all(n==0 for n in inventory.values())
        check(result['flat'] is flat, 'incorrect reconciliation status')
        amount(result['fees'],fees,'fees')
        amount(result['cash'],gross-fees if flat else None,'net cash')
        return True
    except (KeyError,TypeError,IndexError,ArithmeticError,AttributeError) as error:
        raise ValueError('malformed replay') from error
