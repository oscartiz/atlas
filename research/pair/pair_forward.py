"""Independent HYPE hedge paper observer. Public data only, no account transport."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import closing
import fcntl
import json
from math import floor
import os
from pathlib import Path
import sqlite3
import sys
import time

from history import (ROOT,APP,DEPLOYED,STATE,BAR,HOUR,DAY,canonical,digest,now,load,save,write,
                     require_grid)
import journal
import continuity
import market
import pair_model as strategy
from pair_depth import read,price,mid
from pair_history import DATA,SPOT,PERP,END
from pair_sim import FEE,SPOT_FEE


DIR=APP/'hedge-state'
MAIN=APP/'state'/'paper.sqlite3'
NAMES=(strategy.MODEL,strategy.ALWAYS,strategy.TRAIL)
# One integer unit = 0.01 HYPE. Positive spot inventory, positive short magnitude.
SCALE=100


def account():
    return dict(spot_cash=3500.,perp_balance=6500.,long=0,short=0,fees=0.,funding=0.,
                peak=10000.,equity=10000.,day=None,opening=10000.,daily_stop=False,
                halt=None,decision=None,fills=0,episodes=0,worst=0.,orphan_since=None)


def view(a,sm,pm,t):
    spot=a['long']/SCALE*sm
    perp=a['short']/SCALE*pm
    collateral=a['perp_balance']-perp
    eq=collateral+a['spot_cash']+spot
    if a['day']!=t//DAY:
        a.update(day=t//DAY,opening=a['equity'],daily_stop=False)
    a.update(equity=eq,peak=max(eq,a['peak']),gross=spot+perp,collateral=collateral,
             unhedged=(a['long']-a['short'])/SCALE,drawdown=1-eq/max(eq,a['peak']))
    a['worst']=max(a['drawdown'],a['worst'])
    a['daily_stop'] |= eq<=.98*a['opening']
    if (a['drawdown']>=.08 or collateral<perp or a['spot_cash']<0 or a['gross']>4600
            or a['gross']>.5*eq or max(spot,perp)>.25*eq or abs(pm/sm-1)>.015):
        a['halt']=a['halt'] or 'Exposure, collateral, basis or drawdown limit'


def execute(a,leg,change,px,ts,log):
    """Independent ledger entries. No fills credited for unavailable quotes."""
    if not change or px is None:
        return
    signed=change/SCALE
    if min(a[leg]+change,px)<0 or abs(signed*px)>2400:
        raise ValueError('invalid paired leg')
    fee=abs(signed*px)*(SPOT_FEE if leg=='long' else FEE)
    if leg=='long':
        a['spot_cash']-=signed*px+fee
    else:
        a['perp_balance']+=signed*px-fee
    a['fees']+=fee
    a[leg]+=change
    a['fills']+=1
    log.append(dict(t=ts,kind='fill',leg=leg,change=change,price=px,fee=fee))


def move(a,name,point,books,t,stop=None):
    """Vintage 1 accounting. Retained only for pre-upgrade journal replay."""
    initial,spot,later=(books[k] for k in ('initial','spot','later'))
    s,p,p2=mid(spot),mid(initial),mid(later)
    before=bool(a['long'] or a['short'])
    log=[]
    if stop:
        a['halt']=a['halt'] or stop
    view(a,s,p,t)
    if a['long']!=a['short']:
        a['halt']=a['halt'] or 'Leg mismatch'
    enabled,reason=strategy.decide(name,point,before)
    current=a['long']
    desired=current
    if a['decision']!=point['id']:
        desired=floor(min(1700.,a['equity']*.17)/max(s,p)*SCALE) if enabled else 0
        if current and enabled and abs(desired-current)*max(s,p)/SCALE<.04*a['equity']:
            desired=current
    # Reduce early to leave headroom for discontinuous price moves.
    if a['gross']>4000 or a['gross']>.40*a['equity']:
        desired=min(desired,floor(.16*a['equity']/max(s,p)*SCALE))
        reason='Exposure buffer'
    if a['halt'] or a['daily_stop']:
        desired=0
        reason=a['halt'] or 'Daily loss stop'
    delta=desired-current
    max_units=floor(2300/max(s,p,p2)*SCALE)
    if delta>0 and (delta*min(s,p)/SCALE<12 or abs(s/p-1)>.005 or (a['spot_cash']-delta*s/SCALE*1.002)<250 or
                    a['collateral']<desired/SCALE*p*1.25):
        reason='Entry funding or price veto'
        delta=0
    if delta>0:
        # A capacity check uses only the initial perp snapshot. The later book
        # never influences whether the first leg was simulated as executed.
        hedge=price(initial,-delta/SCALE,p)
        first=price(spot,delta/SCALE,s)
        if hedge is not None and first is not None:
            execute(a,'long',delta,first,spot['t'],log)
            second=price(later,-delta/SCALE,p)
            if (second is not None and (a['short']+delta)/SCALE*second + a['long']/SCALE*s
                    < min(.48*a['equity'],4500)):
                execute(a,'short',delta,second,later['t'],log)
        else:
            reason='Insufficient opening depth'
    elif delta<0 or a['short']>desired:
        # Only shrink exposure on each leg. Do not assume the hedge succeeded.
        for leg,b,ref in (('long',spot,s),('short',later,p2)):
            reduction=min(max_units,max(0,a[leg]-desired))
            if reduction:
                px=price(b,(-1 if leg=='long' else 1)*reduction/SCALE,ref)
                execute(a,leg,-reduction,px,b['t'],log)
    if a['long']!=a['short']:
        a['halt']=a['halt'] or 'Leg mismatch'
        a['orphan_since']=a['orphan_since'] or t
        reason='Unhedged inventory, exit pending'
    else:
        a['orphan_since']=None
    if a['long']==a['short']==desired:
        a['decision']=point['id']
    if before and not (a['long'] or a['short']):
        a['episodes']+=1
    view(a,s,p2,t)
    a['reason']=reason
    return log


def forecast(directory,t):
    end=(t-BAR)//DAY*DAY
    path=directory/'inputs.gz'
    bars=load(path if path.exists() else DATA)
    start=bars[-1]['t']+BAR
    if start>end:
        raise ValueError('historical cache runs ahead of clock')
    if start<end:
        spot=market.candles(SPOT,start,end)
        perp=market.candles(PERP,start,end)
        events=market.funding(PERP,start+HOUR,end+HOUR)
        for arr in (spot,perp):
            require_grid(arr,start,end,BAR,'hedge candles')
        require_grid(events,start+HOUR,end+HOUR,HOUR,'hedge funding')
        bars.extend(dict(t=x['t'],spot=x,perp=perp[i],rates=[y['rate'] for y in events[i*4:i*4+4]])
                    for i,x in enumerate(spot))
        save(path,bars)
    d=len(bars)//6
    point=next(strategy.generate(bars,d,d+1))[1]
    if point['asof']!=end:
        raise ValueError('misaligned model clock')
    return point


def primary_veto(t):
    """Follow the primary halt. Stale health can never increase exposure."""
    try:
        with closing(sqlite3.connect(MAIN.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            db.execute('BEGIN')
            s=journal.read(db)
        if s['a']['halt']:
            return 'Primary halt'
        if s['a']['daily_stop'] or s['error'] or s.get('obligations') or not -3000<=t-s['last_ok']<=180000:
            return 'Primary health veto'
    except Exception:
        return 'Primary unavailable'
    return None


def blank():
    return dict(started=None,last=None,covered=0,hour=None,obligations=[],error=None,
                books={n:account() for n in NAMES},gaps=0)


def cycle(s,point,quotes,rates,t,stop):
    """Legacy single-transaction replay. New observations use pair_recovery."""
    veto=stop
    prev=s['last']
    if prev and t<=prev:
        raise ValueError('time reversal')
    if not prev:
        s['started']=t
    elif t-prev>180000:
        s['gaps']+=1
    elif not (s['error'] or stop or s['obligations'] or s['books'][strategy.MODEL]['halt']):
        s['covered']+=t-prev
    boundary=t//HOUR*HOUR
    # Retain the actual sizes on the boundary so late settlement after exit is correct.
    for h in range((s['hour'] if prev else boundary)+HOUR,boundary+1,HOUR):
        for name,a in sorted(s['books'].items()):
            if a['short']:
                s['obligations'].append(dict(t=h,name=name,units=a['short'],proxy=mid(quotes['spot'])))
    s['hour']=boundary
    remaining=[]
    flows=[]
    for item in s['obligations']:
        rate=rates.get(item['t'])
        if rate is None:
            remaining.append(item)
            continue
        if not -.005<=rate<=.005:
            raise ValueError('bad hourly rate')
        value=item['units']/SCALE*item['proxy']*rate
        a=s['books'][item['name']]
        a['funding']+=value
        a['perp_balance']+=value
        flows.append(dict(item,usd=value,rate=rate))
    s['obligations']=remaining
    if remaining:
        stop=stop or 'Missing funding'
    if point['asof']!=(t-BAR)//DAY*DAY:
        stop=stop or 'Expired forecast'
    if s.get('operator'):
        stop='Operator halt'
    events={name:move(a,name,point,quotes,t,stop) for name,a in s['books'].items()}
    s.update(last=t,point=point,error=None,stop=stop)
    return dict(t=t,point=point,books=quotes,rates=sorted(rates.items()),stop=stop,veto=veto,
                settlement=flows,fills=events)


def connect(directory):
    db=sqlite3.connect(directory/'lab.sqlite3',timeout=8)
    db.execute('PRAGMA synchronous=FULL')
    db.execute("""CREATE TABLE IF NOT EXISTS history(
       id INTEGER PRIMARY KEY, payload TEXT NOT NULL,state TEXT NOT NULL,hash TEXT NOT NULL UNIQUE)""")
    return db


def last(db):
    rows=db.execute('SELECT payload,state,hash FROM history ORDER BY id DESC LIMIT 2').fetchall()
    if not rows:
        return blank(),'0'*64
    raw,state,h=rows[0]
    prev=rows[1][2] if len(rows)>1 else '0'*64
    if h!=digest([prev,raw,state]):
        raise ValueError('paired checkpoint integrity error')
    return json.loads(state),h


def append(db,prev,s,payload):
    record=canonical(payload)
    encoded=canonical(s)
    h=digest([prev,record,encoded])
    db.execute('INSERT INTO history(payload,state,hash) VALUES(?,?,?)',(record,encoded,h))


def replay(db):
    prev='0'*64
    s=blank()
    count=0
    for raw,encoded,h in db.execute('SELECT payload,state,hash FROM history ORDER BY id'):
        if digest([prev,raw,encoded])!=h:
            raise ValueError('broken hedge ledger')
        row=json.loads(raw)
        if 'engine' in row:
            import pair_recovery
            event=dict(row)
            event.pop('result')
            if canonical(pair_recovery.process(s,event))!=raw:
                raise ValueError('sequential hedge execution replay mismatch')
        elif 'operator' in row:
            s['operator']=True
        elif 'error' in row:
            s['error']=row['error']
        else:
            result=cycle(s,row['point'],row['books'],dict(row['rates']),row['t'],row['veto'])
            if canonical(result)!=raw:
                raise ValueError('hedge execution replay mismatch')
        if canonical(s)!=encoded:
            raise ValueError('hedge account replay mismatch')
        prev=h
        count+=1
    return dict(records=count,head=prev)


def tick(db,directory,veto=None):
    import pair_recovery
    pair_recovery.tick(db,directory,veto)


def latch(db):
    with db:
        db.execute('BEGIN IMMEDIATE')
        s,h=last(db)
        if not s.get('operator'):
            s['operator']=True
            append(db,h,s,dict(operator=True,t=now()))
    return continuity.after_commit(db,'hedge')


def run(directory,action):
    os.umask(0o077)
    source=continuity.paths('hedge')[0]
    installed=Path(directory).resolve()==source.parent.resolve()
    if installed and action in ('observe','halt') and ROOT!=APP/'hedge-worker' and (
            not DEPLOYED.exists() or DEPLOYED.read_text()!=str(ROOT)):
        raise ValueError('Use the installed hedge observer or its registered source')
    if action=='observe' and not installed:
        directory.mkdir(exist_ok=True,parents=True)
    marked=True
    if installed and action=='halt':
        try:
            continuity.set_stop('hedge')
        except OSError:
            marked=False
    with closing(continuity.existing(source,write=action in ('observe','halt'),timeout=8)
                 if installed else connect(directory)) as db:
        if installed and action in ('observe','halt'):
            db.execute('PRAGMA synchronous=FULL')
        if action=='status':
            s,h=last(db)
            print(json.dumps(dict(head=h,state=s),indent=2))
        elif action=='verify':
            print(canonical(replay(db)))
        elif action=='halt':
            if not latch(db):
                raise RuntimeError('Hedge stop saved locally. Recovery copy is unavailable.')
            if not marked:
                raise RuntimeError('Stop saved to both ledgers. Independent hedge stop marker failed.')
            print('Hedge paper stop latched')
        elif action=='observe':
            with (directory/'writer.lock').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                veto=continuity.before_cycle(db,'hedge')
                if installed and continuity.stopped('hedge') and not last(db)[0].get('operator'):
                    latch(db)
                try:
                    tick(db,directory,veto)
                except Exception as exc:
                    with db:
                        db.execute('BEGIN IMMEDIATE')
                        s,h=last(db)
                        s['error']=type(exc).__name__+' | '+str(exc)[:120]
                        append(db,h,s,dict(error=s['error'],t=now()))
                    continuity.after_commit(db,'hedge')
                    raise
        else:
            raise ValueError('unsupported action')


if __name__=='__main__':
    if sys.argv[1:] not in (['observe'],['verify'],['status'],['halt']):
        raise SystemExit('usage: python3 research/pair/pair_forward.py observe | verify | status | halt')
    run(DIR,sys.argv[1])
