"""Independent rational calculation of signed inventory, displayed sizes and terminal cash."""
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
from collections import Counter
import json

import touch_analysis
import touch_delay
from history import load

MARKETS=('BTC','ETH')
FEE=Q(45,100000)


def require(ok):
    if not ok:
        raise ValueError('unverified simulated exit')


def tick_limit(p,buy):
    # At most five significant figures and no more than one BTC or two ETH decimal
    # places at the recorded sizes. Caller provides the decimal-place cap separately.
    return p*(Q(1001,1000) if buy else Q(999,1000))


def collar(original,coin,buy):
    worst=tick_limit(original,buy)
    # Determine the smallest price step at this magnitude using integer division.
    scale=10 if coin=='BTC' else 100
    while scale>1 and int(worst*scale)>=100000:
        scale//=10
    p=worst*scale
    return Q(p.numerator//p.denominator if buy else -(-p.numerator//p.denominator),scale)


def check_path(record,account,sample):
    start=record['slot']
    delay=record['delay']
    require(delay in (250,1000,2000) and record['policy'] in ('At best price','Ten basis points'))
    original=next(p for p in sample if start<=p['t']<start+1000 and all(t>=start for t in p['times']))
    require(original['t']==record['decision'] and original['metrics'])
    balances={}
    basis=spent=fees=0
    for c in MARKETS:
        q=balances[c]=Q(record['initial'][c])
        require(abs(q-Q(str(account['pos'][c]['qty'])))<=Q(1,10**12))
        b=original['books'][c]
        basis+=q*(Q(b[0])+Q(b[2]))/2
    ref=original
    orders=iter(record['orders'])
    first=None
    bad=False
    for attempt in (1,2):
        if not any(balances.values()):
            break
        end=ref['t']+delay
        arrived=None
        for tick in sample:
            if tick['t']<=ref['t']:
                continue
            if tick['session']!=ref['session'] or tick['t']>=start+10000 or tick['t']-end>1500:
                break
            if all(t>=end and t>max(ref['times']) for t in tick['times']):
                arrived=tick
                break
        for c in MARKETS:
            q=balances[c]
            if not q:
                continue
            receipt=next(orders,None)
            require(receipt and receipt['coin']==c and receipt['attempt']==attempt and
                    receipt['reference']==ref['t'] and Q(receipt['requested'])==-q)
            side=2 if q<0 else 0
            limit=Q(ref['books'][c][side])
            if attempt==2 or record['policy']=='Ten basis points':
                limit=collar(limit,c,q<0)
            require(Q(receipt['limit'])==limit)
            if arrived is None:
                require(all(receipt[k] is None for k in ('observed','price','fee','filled','expired')))
                balances[c]=None
                continue
            px,depth=map(Q,arrived['books'][c][side:side+2])
            amount=min(abs(q),depth) if (px<=limit if q<0 else px>=limit) else 0
            delta=amount if q<0 else -amount
            paid=px*amount*FEE
            require(receipt['observed']==arrived['t'] and Q(receipt['price'])==px and
                    Q(receipt['filled'])==delta and Q(receipt['fee'])==paid and
                    Q(receipt['expired'])==abs(q)-amount)
            balances[c]+=delta
            spent+=px*delta
            fees+=paid
        if arrived is None:
            bad=True
            break
        if attempt==1:
            first=not any(balances.values())
        ref=arrived
    require(next(orders,None) is None and record['first'] is first and fees==Q(record['fees']))
    status='unknown' if bad else 'residual' if any(balances.values()) else 'flat'
    require(status==record['status'])
    for c,n in balances.items():
        v=record['remaining'][c]
        require(v is None if n is None else n==Q(v))
    require(basis+spent+fees==Q(record['cost']) if status=='flat' else record['cost'] is None)
    return status


def run():
    raw=load(touch_delay.DATA)
    r=json.loads(touch_delay.RESULT.read_text())
    view=touch_analysis.inspect(raw['rows'])
    points=view['points']
    keys={(t,lag,rule) for t in range(touch_delay.START,touch_delay.END,10000)
          for lag in (250,1000,2000) for rule in ('At best price','Ten basis points')}
    covered=Counter()
    for row in r['paths']:
        t=row['slot']
        sample=[p for p in points if t<=p['t']<t+10000]
        ref=next(x for x in sample if x['t']==row['decision'])
        a=view['accounts'][str(ref['seq'])]['account']
        status=check_path(row,a,sample)
        keys.remove((t,row['delay'],row['policy']))
        covered[status]+=1
    require(len(r['schedule'])==24 and
            [x['slot'] for x in r['schedule']]==list(range(touch_delay.START,touch_delay.END,10000)))
    for s in r['schedule']:
        t=s['slot']
        first=next((x for x in points if t<=x['t']<t+1000 and min(x['times'])>=t),None)
        reason='missing pair' if not first else 'no account' if not first['metrics'] else (
            'flat' if first['metrics']['gross']==0 else None)
        require(reason==s['reason'] and s['t']==(first and first['t']) and s['seq']==(first and first['seq']))
        require(sum(x[0]==t for x in keys)==(6 if reason else 0))
    print('Verified',sum(covered.values()),'simulations',dict(covered))
    return covered


if __name__=='__main__':
    run()
