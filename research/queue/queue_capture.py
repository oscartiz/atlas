"""One scheduled observation window. Only public BBO and trades subscriptions plus ping."""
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
from datetime import datetime, UTC
from decimal import Decimal as D
from hashlib import sha256
import json
import sys
import time

from history import ROOT, EVIDENCE, HOUR, canonical, digest, load, now, save
from queue_model import COUNT, STEP, SIZE
import touch_feed as f
from touch_feed import COINS, require
from touch_stream import Public

PLAN=EVIDENCE/'queue-protocol.json'
TAPE=EVIDENCE/'queue-public.json.gz'
PROOF=EVIDENCE/'queue-results.json'
FILES=('queue_capture.py','queue_model.py','touch_feed.py','touch_stream.py','touch_exit.py',
       'touch_tape.py','history.py','market.py')
SUBS={(k,c) for c in COINS for k in ('bbo','trades')}


def spec():
    return dict(files={n:sha256((ROOT/n).read_bytes()).hexdigest() for n in FILES},
        scope='Single prospective public execution study. No account, order transport, strategy change, approval or paper hours.',
        endpoint=f.ENDPOINT,streams=['bbo','trades'],count=COUNT,step=STEP,
        sizes={c:str(q) for c,q in SIZE.items()},sides=['buy','sell'],
        question='Does a three-second passive attempt improve execution cost over immediate crossing for a discretionary rebalance without losing completion?',
        clock='One session must span -1500 through +9000 ms around the scheduled decision. Last BBO known at decision, venue age up to 1500 ms. Arrival and fallback use first BBO timestamp at or after decision +400 ms and arrival timestamp +4400 ms respectively. Both local and venue timestamps must be at most 1500 ms beyond their respective deadlines. Missing stages exclude all policies and are counted.',
        route='Cross the displayed opposite side on arrival. Delayed routes join only when the original same-side best price is unchanged at arrival. Otherwise wait for fallback without assigning any maker fill. Credit opposite aggressor prints strictly after arrival and strictly before arrival plus 3400 ms, received by decision plus 9000 ms. Count the last 400 ms as potential cancellation races.',
        cases='Through counts only volume traded beyond the passive limit. Queue adds volume at that price after exhausting all displayed size ahead at arrival. Front credits all at-price volume. Cap by requested size. All delayed routes cross the remainder at fallback. Each crossing can consume at most displayed size and must lie within five adverse basis points of the original opposite price.',
        scoring='Cost in basis points against the initial midpoint including 1.5 bp maker and 4.5 bp taker fees. Exclude unfinished pairs from cost comparisons, never from coverage. Report shared full sample costs and pairwise savings versus immediate, including per asset and direction.',
        screens='At least 90% usable, 80% complete under all routes, no new queue-model completion failures versus immediate, positive paired savings in Queue and Through and positive Queue savings for each instrument and side. Only for deciding whether to study longer. Sides share the same observations and are not independent trades.')


def once(path,obj):
    with path.open('x') as out:
        out.write(canonical(obj))


def register():
    require(not any(p.exists() for p in [PLAN,TAPE,PROOF]),'study already started')
    rule=spec()
    t=now()
    start=((t+45000+9999)//10000)*10000
    # Do not straddle funding. Leave a minute for end-of-window checks.
    if (start-5000)//HOUR!=(start+COUNT*STEP+60000)//HOUR:
        start=(start//HOUR+1)*HOUR+60000
    doc=dict(t=t,start=start,design=rule)
    once(PLAN,dict(**doc,id=digest(doc)))
    print(registered()['id'],datetime.fromtimestamp(start/1000,UTC),flush=True)


def registered():
    obj=json.loads(PLAN.read_text())
    t=obj['t']
    first=((t+54999)//10000)*10000
    if (first-5000)//HOUR!=(first+COUNT*STEP+60000)//HOUR:
        first=(first//HOUR+1)*HOUR+60000
    doc=dict(t=t,start=first,design=spec())
    require(obj==dict(**doc,id=digest(doc)),'changed observation protocol')
    return obj


def valid(event):
    local,kind,c,venue,*rest=event
    require(f.integer(local) and f.integer(venue) and -400<=local-venue<=1500
            and c in COINS,'clock or market mismatch')
    if kind=='q':
        f.ladder(c,rest,[1,1])
        return
    require(kind=='p' and len(rest)==4,'unexpected market event')
    side,px,qty,tid=rest
    require(side in ('A','B') and type(tid) is int and 0<=tid<2**63,'invalid trade identity')
    price=f.exact(px)
    units=f.exact(qty)
    dp=5 if c=='BTC' else 4
    require((price==int(price) or (price*10**(6-dp)==int(price*10**(6-dp))
            and len(price.normalize().as_tuple().digits)<=5)) and units*10**dp==int(units*10**dp),
            'bad print precision')


class Parse:
    def __init__(self,start):
        self.start=start
        self.subscribed=set()
        self.books={}
        self.seen={}
        self.ignored=Counter()

    def parse(self,t,raw):
        require(type(raw) is str and 0<len(raw)<=2_000_000,'frame length')
        x=json.loads(raw,object_pairs_hook=f.unique)
        ch=x['channel']
        if ch=='pong':
            return []
        data=x['data']
        if ch=='subscriptionResponse':
            v=data['subscription']
            key=(v['type'],v['coin'])
            require(data['method']=='subscribe' and key in SUBS and key not in self.subscribed,
                    'unexpected acknowledgement')
            self.subscribed.add(key)
            return []
        events=[]
        if ch=='bbo':
            _,c,stamp,book,_=f.message(raw)
            q=[t,'q',c,stamp,*book]
            valid(q)
            prior=self.books.get(c)
            if prior and q[3:]==prior[3:]:
                self.ignored['identical_quote']+=1
                return []
            require(not prior or stamp>prior[3],'conflicting quote')
            self.books[c]=q
            events.append(q)
        else:
            require(ch=='trades' and type(data) is list,'unknown channel')
            for r in data:
                c,stamp=r['coin'],r['time']
                require(c in COINS and f.integer(stamp),'bad trade')
                if stamp<self.start-1500:
                    self.ignored['preconnection']+=1
                    continue
                # Discard addresses and transaction hashes before anything is persisted.
                e=[t,'p',c,stamp,r['side'],r['px'],r['sz'],r['tid']]
                valid(e)
                key=c,stamp,e[-1]
                old=self.seen.get(key)
                if old is not None:
                    require(old==e[4:7],'conflicting print')
                    self.ignored['duplicate']+=1
                    continue
                self.seen[key]=e[4:7]
                events.append(e)
        return events


class Stream(Public):
    def __init__(self):
        super().__init__()
        try:
            for c in COINS:
                self.s.send(canonical(dict(method='subscribe',subscription=dict(type='trades',coin=c))))
        except BaseException:
            self.close()
            raise


def observe(client,deadline):
    initial=now()
    mono=f.elapsed()
    state=Parse(initial)
    started=None
    events=[]
    previous=latest=ping=initial
    waiting=None
    reason='complete'
    while previous<deadline:
        try:
            raw=client.read()
            t=now()
            require(t>=previous and abs(t-initial-(f.elapsed()-mono))<=250,'clock')
            require(t-latest<=5000 and (waiting is None or t-waiting<=5000),'timeout')
            if raw is not None:
                batch=state.parse(t,raw)
                if raw and 'pong' in raw and json.loads(raw)['channel']=='pong':
                    waiting=None
                if batch:
                    latest=t
                if state.subscribed==SUBS:
                    if started is None:
                        started=t
                    events.extend(batch)
            require(started is not None or t-initial<=5000,'subscription timeout')
            if t-ping>=15000:
                client.ping()
                ping=waiting=t
            previous=t
        except Exception as exc:
            reason=type(exc).__name__
            break
    if started is None:
        return None
    return dict(start=started,end=previous,events=events,ignored=dict(state.ignored),reason=reason)


def probe():
    s=Stream()
    try:
        segment=observe(s,now()+7500)
        require(segment and segment['reason']=='complete','incomplete probe')
        print('Public socket only',Counter((x[1],x[2]) for x in segment['events']),segment['ignored'])
    finally:
        s.close()


def verify(raw,plan):
    require(raw['plan']==plan['id'] and plan['t']<=raw['began']<plan['start'] and
            raw['ended']>=plan['start']+COUNT*STEP and
            raw['hash']==digest({k:v for k,v in raw.items() if k!='hash'}),'bad recording')
    last=raw['began']
    for s in raw['sessions']:
        require(last<=s['start']<=s['end']<=raw['ended'],'overlapping connections')
        last=s['start']
        seen=set()
        books={}
        for e in s['events']:
            valid(e)
            require(last<=e[0]<=s['end'],'nonmonotone receipt')
            last=e[0]
            if e[1]=='p':
                key=(e[2],e[3],e[-1])
                require(key not in seen,'duplicate print')
                seen.add(key)
            else:
                require(books.get(e[2],0)<e[3],'quote time regression')
                books[e[2]]=e[3]
        last=s['end']
    return raw


def capture():
    p=registered()
    began=now()
    deadline=p['start']+COUNT*STEP
    require(not TAPE.exists() and not PROOF.exists() and began<p['start'],'window reserved')
    time.sleep(max(0,(p['start']-13000-now())/1000))
    sessions=[]
    attempts=0
    while now()<deadline:
        attempts+=1
        try:
            client=Stream()
        except Exception:
            time.sleep(2)
            continue
        try:
            segment=observe(client,deadline)
        finally:
            client.close()
        if segment is not None:
            sessions.append(segment)
            print('Session',segment['start'],segment['end'],len(segment['events']),
                  segment['reason'],flush=True)
        if now()<deadline:
            time.sleep(2)
    raw=dict(plan=p['id'],began=began,ended=now(),attempts=attempts,sessions=sessions)
    raw['hash']=digest(raw)
    verify(raw,p)
    save(TAPE,raw)
    print('Sealed',raw['hash'],attempts,'attempts')


def read():
    p=registered()
    return verify(load(TAPE),p),p


if __name__=='__main__':
    action=sys.argv[1:]
    if action==['probe']:
        probe()
    elif action==['record']:
        register()
        capture()
    elif not action:
        print('Verified',read()[0]['hash'])
    else:
        raise SystemExit('Use probe, record or no arguments for offline verification')
