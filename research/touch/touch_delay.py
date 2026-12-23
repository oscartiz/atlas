"""Scheduled forward delay challenge for simulated exits. No order transport."""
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
from contextlib import closing
from decimal import Decimal as D
import json
import sqlite3
import sys
from statistics import median

import touch_analysis as analysis
import touch_feed as f
import touch_tape as tape
import touch_proof as link
import touch_service as service
from history import ROOT,EVIDENCE,canonical,digest,save,load,STATE
from ioc_depth import bound,DIGITS
from touch_exit import position,LOTS

START=1797814560000
DURATION=240000
END=START+DURATION
STEP=10000
DELAYS=(250,1000,2000)
RULES=('At best price','Ten basis points')
FEE=D('.00045')
PLAN=EVIDENCE/'touch-delay-plan.json'
DATA=EVIDENCE/'touch-delay.json.gz'
RESULT=EVIDENCE/'touch-delay-result.json'
FILES=('touch_delay.py','touch_proof.py','touch_feed.py','touch_analysis.py','touch_exit.py',
       'touch_tape.py','ioc_depth.py','journal.py','paper_audit.py','risk.py','history.py')


def design():
    return dict(start=START,end=END,step=STEP,delays=list(DELAYS),policies=list(RULES),
        code={name:f.sha256((ROOT/name).read_bytes()).hexdigest() for name in FILES},
        source='Public BTC and ETH paired best bids and offers on the independent quote monitor. Inventory from the latest eligible primary paper checkpoint frozen at the start of the quote batch.',
        selection='At 24 ten-second boundaries take the first verified pair received in the first second with both exchange times at or after the boundary. Require a valued, nonflat inventory. No replacements or interpolation.',
        entry='Attempt to reduce every held leg simultaneously, at its observed best executable price or a limit ten basis points beyond that price rounded inward. Quantities fixed at decision. No minimum for reductions. No account write.',
        fill='After a chosen delay from the receipt, use the first pair with both exchange timestamps at or after that deadline. Require the same connection, timestamps after the reference quotes and local receipt within 1500 ms of the deadline. Exit at most the visible best size inside each limit. The entire remainder expires in this simulation. Deeper liquidity is unobserved.',
        retry='After the first observed outcome use that book to set a new ten basis point limit for each residual. One reduction attempt only, same delay. Never replace an unknown outcome. Stay within the same ten-second interval.',
        cost='Charge 4.5 bp on executed notional. Positive cost is original midpoint equity less simulated exit equity. No further impact or funding. Record costs only on completed paths and matched policy differences only when both complete.',
        scope='One short forward measurement of exit sensitivity. No statistical qualification, portfolio change, order authority or paper credit. Quotes and cases share times and positions.')


def register():
    f.require(not any(p.exists() for p in (PLAN,DATA,RESULT)),'already registered')
    worker=service.verify()
    last=tape.tail(f.ARCHIVE,1)[0]
    stamp=f.now()
    f.require(0<=stamp-last['payload']['t']<12000 and stamp<START,'registration too late')
    spec=dict(design=design(),worker=worker,seq=last['seq'],head=last['hash'],t=stamp)
    with PLAN.open('x') as out:
        out.write(canonical(dict(**spec,id=digest(spec))))
    print('Registered',registered()['id'])


def registered():
    raw=json.loads(PLAN.read_text())
    spec={k:v for k,v in raw.items() if k!='id'}
    f.require(raw['design']==design() and raw['t']<START and raw['id']==digest(spec),'experiment changed')
    return raw


def after(points,reference,delay,stop):
    cutoff=reference['t']+delay
    for p in points:
        if p['t']<=reference['t']:
            continue
        if p['t']>=stop or p['t']>cutoff+1500 or p['session']!=reference['session']:
            return None
        if min(p['times'])>=cutoff and min(p['times'])>max(reference['times']):
            return p
    return None


def attempt(ref,remaining,extended):
    limits={}
    for c,q in remaining.items():
        if q:
            touch=D(ref['books'][c][2 if q<0 else 0])
            limits[c]=bound(touch,q<0,DIGITS[c]) if extended else touch
    return limits


def execute(start,points,point,account,delay,rule):
    f.require(delay in DELAYS and rule in RULES,'unsupported policy')
    inventory={c:position(account['pos'][c],LOTS[c])[0] for c in f.COINS}
    f.require(any(inventory.values()),'already flat')
    initial=inventory.copy()
    mid={c:(D(p[0])+D(p[2]))/2 for c,p in point['books'].items()}
    cost=fee=D(0)
    orders=[]
    first=None
    status='residual'
    ref=point
    for i in range(2):
        limits=attempt(ref,inventory,i==1 or rule==RULES[1])
        p=after(points,ref,delay,start+STEP)
        for c,limit in limits.items():
            qty=inventory[c]
            row=dict(coin=c,attempt=i+1,reference=ref['t'],limit=str(limit),requested=str(-qty),
                     observed=None,price=None,filled=None,fee=None,expired=None)
            orders.append(row)
            if p is None:
                inventory[c]=None
                continue
            bid,bids,ask,asks=map(D,p['books'][c])
            price,size=(ask,asks) if qty<0 else (bid,bids)
            take=min(abs(qty),size) if (price-limit)*qty>=0 else D(0)
            delta=take if qty<0 else -take
            charge=take*price*FEE
            cost+=(price-mid[c])*delta+charge
            fee+=charge
            inventory[c]+=delta
            f.require(abs(inventory[c])<=abs(qty) and inventory[c]*qty>=0,'illegal increase')
            row.update(observed=p['t'],price=str(price),filled=str(delta),fee=str(charge),
                       expired=str(abs(qty)-take))
        if p is None:
            status='unknown'
            break
        if not i:
            first=not any(inventory.values())
        if not any(inventory.values()):
            status='flat'
            break
        ref=p
    return dict(slot=start,decision=point['t'],delay=delay,policy=rule,orders=orders,
        first=first,status=status,fees=str(fee),cost=str(cost) if status=='flat' else None,
        initial={c:str(q) for c,q in initial.items()},
        remaining={c:None if q is None else str(q) for c,q in inventory.items()})


def simulate(view):
    schedules=[]
    paths=[]
    points=view['points']
    for t in range(START,END,STEP):
        p=next((x for x in points if t<=x['t']<t+1000 and min(x['times'])>=t),None)
        problem='missing pair' if not p else 'no account' if not p['metrics'] else None
        if not problem:
            account=view['accounts'][str(p['seq'])]['account']
            if not any(leg['qty'] for leg in account['pos'].values()):
                problem='flat'
        schedules.append(dict(slot=t,t=p and p['t'],seq=p and p['seq'],reason=problem))
        if problem:
            continue
        for delay in DELAYS:
            for rule in RULES:
                paths.append(execute(t,points,p,account,delay,rule))
    return schedules,paths


def describe(paths):
    scores=[]
    for delay in DELAYS:
        by_rule={}
        for name in RULES:
            items=[x for x in paths if x['policy']==name and x['delay']==delay]
            costs={x['slot']:D(x['cost']) for x in items if x['status']=='flat'}
            by_rule[name]=costs
            states=Counter(x['status'] for x in items)
            scores.append(dict(delay=delay,rule=name,trials=len(items),
                immediate=sum(x['first'] is True for x in items),
                retries=sum(x['first'] is False for x in items),flat=states['flat'],
                residual=states['residual'],unknown=states['unknown'],
                median_cost=float(median(costs.values())) if costs else None,
                worst_cost=float(max(costs.values())) if costs else None))
        a,b=map(by_rule.get,RULES)
        diffs=[b[k]-a[k] for k in sorted(a.keys()&b.keys())]
        for row in scores[-2:]:
            row.update(paired=len(diffs),mean_wider_delta=float(sum(diffs)/len(diffs)) if diffs else None)
    return scores


def collect():
    plan=registered()
    f.require(service.verify()==plan['worker'] and not DATA.exists() and not RESULT.exists()
              and f.now()>=END,'unexpected collection')
    rows=tape.tail(f.ARCHIVE,18000)
    left=next(i for i,x in enumerate(rows) if x['seq']==plan['seq'])
    right=next(i for i,x in enumerate(rows) if x['payload']['t']>=END)
    with closing(sqlite3.connect((STATE/'paper.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=.1)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        tables={k:[list(r) for r in db.execute(f'SELECT * FROM {k} ORDER BY 1')] for k in link.SCHEMA}
    return dict(plan=plan['id'],paper=tables,rows=rows[left:right+1])


def run(new=False):
    plan=registered()
    data=collect() if new else load(DATA)
    rows=data['rows']
    f.require(data['plan']==plan['id'] and rows[0]['seq']==plan['seq'] and
              rows[0]['hash']==plan['head'] and rows[0]['payload']['t']<=plan['t'] and
              rows[-2]['payload']['t']<END<=rows[-1]['payload']['t'],'wrong timeline')
    view=analysis.inspect(rows)
    with closing(sqlite3.connect(':memory:')) as db:
        with db:
            for name,schema in link.SCHEMA.items():
                db.execute(f'CREATE TABLE {name}({schema})')
                marks=','.join('?' for _ in schema.split(','))
                db.executemany(f'INSERT INTO {name} VALUES({marks})',data['paper'][name])
        db.execute('PRAGMA query_only=ON')
        check=link.journal.verify(db)
        f.require(link.journal.read(db)['started']==f.TRIAL,'unrelated account')
        review=link.link(db,view['accounts'])
        f.require(review['head']==check['hash'],'unlinked audit')
    schedule,paths=simulate(view)
    out=dict(plan=plan['id'],data=digest(data),ledger=check['hash'],schedule=schedule,
             paths=paths,summary=describe(paths),paper_hours=0,approved_for_trading=False,orders_sent=0)
    if new:
        save(DATA,data)
        with RESULT.open('x') as file:
            file.write(canonical(out))
    else:
        f.require(out==json.loads(RESULT.read_text()),'changed simulated exits')
    return out


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif sys.argv[1:] in ([],['capture']):
        print(canonical(run(len(sys.argv)>1)['summary']))
    else:
        raise SystemExit('usage: python3 research/touch/touch_delay.py [register | capture]')

