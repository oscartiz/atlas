"""Validate public BBO events and evaluate a frozen paper checkpoint. No order transport."""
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
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
import json
import math
import re
import sqlite3
import time

COINS=('BTC','ETH')
HOUR=3600000
AGE=1500
SKEW=400
PAPER_AGE=90000
PAIR_TIMEOUT=6000
PERIOD=5000
LIMIT=256
TRIAL=1797788760975
POLICY='224c56f10798689d5759e0e6f2f412e2d5619e74e54046207b16a6dcc68e50b0'
APP=Path.home()/'Library'/'Application Support'/'AtlasPaper'
HOME=APP/'touch'
WORKER=HOME/'worker'
SOURCE=APP/'state'
ARCHIVE=HOME/'public.sqlite3'
from history import ROOT
ENDPOINT='wss://api.hyperliquid.xyz/ws'
NUM=re.compile(r'(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,12})?')


def require(ok,reason):
    if not ok:
        raise ValueError(reason)


def now():
    return time.time_ns()//1000000


def elapsed():
    return time.monotonic_ns()//1000000


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)


def digest(value):
    return sha256(canonical(value).encode()).hexdigest()


def integer(x):
    return type(x) is int and 0<x<2**63


def exact(s):
    require(type(s) is str and NUM.fullmatch(s) and D(s)>0,'bad decimal')
    return D(s)


def ladder(coin,values,counts):
    require(coin in COINS and type(values) is list and len(values)==4 and
            type(counts) is list and len(counts)==2 and all(map(integer,counts)),'bad quote')
    bid,bq,ask,aq=map(exact,values)
    dp=5 if coin=='BTC' else 4
    require(bid<ask,'crossed quote')
    for price in (bid,ask):
        require(price==int(price) or (price*10**(6-dp)==int(price*10**(6-dp)) and
                len(price.normalize().as_tuple().digits)<=5),'bad tick')
    for size in (bq,aq):
        require(size*10**dp==int(size*10**dp),'bad lot')


def unique(rows):
    require(len(dict(rows))==len(rows),'duplicate field')
    return dict(rows)


def message(raw):
    """Only public bid/ask messages, subscription receipts and heartbeats are accepted."""
    require(type(raw) is str and 0<len(raw)<=4096,'bad frame')
    try:
        obj=json.loads(raw,object_pairs_hook=unique)
        k=obj['channel']
        if k=='pong':
            return ['pong']
        d=obj['data']
        if k=='subscriptionResponse':
            s=d['subscription']
            require(d['method']=='subscribe' and s['type']=='bbo' and
                    s['coin'] in COINS,'unexpected subscription')
            return ['ack',s['coin']]
        require(k=='bbo' and type(d['bbo']) is list and len(d['bbo'])==2 and
                integer(d['time']),'not a BBO')
        bid,ask=d['bbo']
        values=[bid['px'],bid['sz'],ask['px'],ask['sz']]
        counts=[bid['n'],ask['n']]
        ladder(d['coin'],values,counts)
        return ['quote',d['coin'],d['time'],values,counts]
    except (KeyError,TypeError,RecursionError,IndexError) as exc:
        raise ValueError('malformed quote') from exc


def checkpoint(directory=SOURCE):
    """Read the linked account and its own market mark in one short read-only transaction."""
    path=directory/'paper.sqlite3'
    require(path.is_file() and not path.is_symlink(),'missing paper database')
    with closing(sqlite3.connect(path.absolute().as_uri()+'?mode=ro',uri=True,timeout=.08)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        raw,=db.execute('SELECT state FROM checkpoint WHERE id=1').fetchone()
        last=db.execute('SELECT id,t,kind,coin,message,body,prev,hash FROM ledger '
                        'ORDER BY id DESC LIMIT 2').fetchall()
    return extract(json.loads(raw),last,directory)


def extract(state,last,directory):
    commit,mark=last
    for row in last:
        i,t,k,c,msg,body,prev,h=row
        require(digest([prev,t,k,c,msg,body])==h,'changed paper record')
    require(commit[2]=='commit' and commit[0]==mark[0]+1 and commit[6]==mark[7] and
            mark[2]=='mark' and mark[1]==commit[1]==state['last_ok'] and
            json.loads(commit[5])['state']==digest(state),'unlinked account')
    body=json.loads(mark[5])
    require(state['started']==TRIAL and body['policy']==POLICY and
            body['model']==state['model']['id'],'different trial')
    require(not any((state['error'],state['obligations'],body.get('unsettled'),
                     body.get('degraded'))),'paper inputs unavailable')
    stop=directory/'operator-stop'
    require(not stop.is_symlink() and (not stop.exists() or stop.read_bytes()==b'clear'),
            'paper stop marker')
    snap=dict(seq=commit[0],head=commit[7],through=mark[1],model=state['model']['id'],
              account=state['a'],marks={c:body['markets'][c]['mark'] for c in COINS},
              equity=body['stats']['equity'])
    verify_account(snap)
    return snap


def verify_account(snap):
    from touch_exit import position, amount, LOTS
    a=snap['account']
    require(integer(snap['seq']) and integer(snap['through']) and
            type(snap['model']) is str and 0<len(snap['model'])<=128 and
            re.fullmatch('[a-f0-9]{64}',snap['head']) and
            a['day']==snap['through']//(24*HOUR) and
            type(snap['equity']) in (int,float) and math.isfinite(snap['equity']) and
            set(snap['marks'])==set(COINS),'bad paper header')
    for x in snap['marks'].values():
        require(type(x) in (int,float) and math.isfinite(x) and x>0,'bad mark')
    p=a['pos']
    eq=a['cash']+sum((snap['marks'][c]-p[c]['entry'])*p[c]['qty'] for c in COINS)
    require(abs(eq-snap['equity'])<1e-6 and abs(eq-a['last_equity'])<1e-6,'bad paper equity')
    require(set(p)==set(COINS) and type(a['daily_stop']) is bool and
            amount(a['peak'])>0 and amount(a['day_open'])>0 and
            math.isfinite(amount(a['cash'])),'bad balance')
    for c in COINS:
        position(p[c],LOTS[c])


def blank(water=None):
    return dict(session=None,ack=[],water=dict(water or dict.fromkeys(COINS,0)),
                outstanding=None)


def advance(state,t,action,pending):
    """Require a fresh update from both markets per observation. Never reuse a quote."""
    kind,*v=action
    require(integer(t),'bad receipt time')
    if kind=='join':
        require(state['session'] is None and len(v)==1 and type(v[0]) is str and
                re.fullmatch('[0-9a-f]{24}',v[0]),'bad connection')
        state['session']=v[0]
    elif kind=='lost':
        require(len(v)==1 and v[0] in ('connect','transport','timeout','invalid','clock',
                'planned','stop','restart','heartbeat'),'bad interruption')
        state.update(blank(state['water']))
        pending.clear()
    else:
        require(state['session'] is not None,'unconnected')
        if kind=='ack':
            require(len(v)==1 and v[0] in COINS and v[0] not in state['ack'],'bad acknowledgement')
            state['ack'].append(v[0])
        elif kind=='ping':
            require(not v and state['outstanding'] is None,'double ping')
            state['outstanding']=t
        elif kind=='pong':
            stamp=state['outstanding']
            require(not v and stamp is not None and 0<=t-stamp<=5000,'invalid heartbeat')
            state['outstanding']=None
        else:
            require(kind=='quote' and len(v)==4,'unexpected event')
            coin,stamp,values,counts=v
            require(coin in state['ack'] and integer(stamp) and 0<=t-stamp<=AGE and
                    stamp>state['water'][coin],'unacknowledged, stale or regressed quote')
            ladder(coin,values,counts)
            state['water'][coin]=stamp
            pending[coin]=[stamp,values]
            if len(pending)==2:
                stamps=[pending[k][0] for k in COINS]
                if t-min(stamps)<=AGE and max(stamps)-min(stamps)<=SKEW:
                    books={c:pending[c][1] for c in COINS}
                    pending.clear()
                    return stamps,books
                del pending[COINS[stamps.index(min(stamps))]]
    return None


def account_ok(base,t,stamps):
    return bool(base and 0<=t-base['through']<=PAPER_AGE and
                min(stamps)>=base['through'] and base['through']//HOUR==t//HOUR)


def replay(payload):
    """The paper checkpoint is fixed before a segment. Quotes never bridge segment boundaries."""
    from touch_exit import evaluate
    start,t,base=payload['start'],payload['t'],payload['base']
    require(integer(start) and integer(t) and start<=t and type(payload['events']) is list and
            0<len(payload['events'])<=LIMIT and payload['version']==1,'bad segment')
    if base is not None:
        verify_account(base)
        require(base['through']<=start,'future paper account')
    state=json.loads(canonical(payload['before']))
    require(set(state)==set(blank()) and set(state['water'])==set(COINS) and
            all(type(x) is int and 0<=x<=start for x in state['water'].values()) and
            type(state['ack']) is list and set(state['ack'])<=set(COINS) and
            len(set(state['ack']))==len(state['ack']) and
            (state==blank(state['water']) if state['session'] is None else
             re.fullmatch('[0-9a-f]{24}',state['session'])),'invalid opening cursor')
    pending={}
    paths=[]
    previous=start
    for event in payload['events']:
        stamp,*row=event
        require(previous<=stamp<=t,'event outside segment')
        previous=stamp
        pair=advance(state,stamp,row,pending)
        if pair is not None:
            stamps,books=pair
            metrics=evaluate(base['account'],books) if account_ok(base,stamp,stamps) else None
            paths.append(dict(t=stamp,times=stamps,books=books,metrics=metrics,session=state['session']))
    require(payload['after']==state and payload['pairs']==len(paths) and
            payload['result']==digest(paths),'public quote replay changed')
    return paths
