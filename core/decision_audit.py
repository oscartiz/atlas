"""Point-in-time replay of forecasts, vetoes, orders and decisions to stay flat."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from collections import Counter,defaultdict
from contextlib import closing
import json
import math
import sqlite3

import cohort
from decision_path import Trader,check_features,check_snapshot
import discovery
import forecast_math
from history import BAR,COINS,DAY,STATE,canonical,digest,load,require_grid
import journal
import lab
import model
import paper
import paper_audit
from paper_audit import check
import shadowbreak

# Prior to enrollment in the fixed comparison, marks omitted the policy field.
EARLY_LAST=(135,1797790233364,'c2c4e8bb4711b89706e8abbeab9b30b9d3cf0af582ed91fc657c3ae453b4fe60')
NAMES=set(cohort.MODELS+cohort.CONTROLS)


def validate_history(data):
    base=load()
    evidence=paper.evidence()
    check(set(data)==set(COINS) and evidence['selected']==cohort.PRIMARY
          and digest(base)==evidence['data_sha256'],'wrong frozen corpus')
    check(len({len(data[c]) for c in COINS})==1,'unequal rolling histories')
    for c in COINS:
        rows=data[c]
        check(rows[:len(base[c])]==base[c],'frozen corpus changed')
        require_grid(rows,base[c][0]['t'],rows[-1]['t']+BAR,BAR,c)
        for x in rows[len(base[c]):]:
            check(type(x['t']) is int and x['v']>=0 and 0<x['l']<=min(x['o'],x['c'])
                  <=max(x['o'],x['c'])<=x['h'] and math.isfinite(x['h']) and math.isfinite(x['v'])
                  and len(x['rates'])==4 and all(type(y) in (float,int) and abs(y)<=.005
                  for y in x['rates']),'invalid extended input')


def locked_models(data,day):
    # One final embargo bar is required by the paper clock. Its market values
    # are excluded from the independent math check.
    end=(day-data[COINS[0]][0]['t'])//BAR+1
    check(end>0 and day%DAY==0,'invalid forecast date')
    part={c:data[c][:end] for c in COINS}
    check(all(len(v)==end and v[-1]['t']==day for v in part.values()),'incomplete daily source')
    fc=lab.forecasts(part,cohort.PRIMARY)
    shadowbreak.attach(fc,part,day)
    check(fc[shadowbreak.NAME].get('version')!='unavailable','breakout replay unavailable')
    fc[cohort.LONG]=cohort.signal(day)
    return part,fc


def protective(name,day,reason='Protective exit'):
    ident='protect-' if reason=='Protective exit' else 'discovery-unavailable-'
    return dict(name=name,asof=day,id=ident+str(day),legs={c:dict(fraction=0.,
                confidence=0.,regime='Unavailable',reason=reason) for c in COINS})


class Replay:
    def __init__(self,db,state,data,tape,policy):
        self.state=state
        self.data=data
        self.policy=policy
        self.db=db
        self.marks=iter(db.execute("SELECT id,t,hash FROM ledger WHERE kind='mark' ORDER BY id"))
        self.stream=iter(tape)
        self.current=None
        self.policy_enrolled=False
        self.last=None
        self.previous={}
        self.liq=None
        self.day=self.trial=None
        self.feedback=None
        self.traders={}
        self.models={}
        self.counts=Counter()
        self.days=[]
        self.first_book=None
        self.last_book=None
        self.last_gap=None
        self.source='0'*64

    def predict(self,day,new,trial,t,degraded):
        if degraded:
            check(trial is None,'discovery during protective operation')
            self.counts['degraded']+=1
            for name,item in new.items():
                check(item==protective(name,day),'nonprotective fallback')
            return
        if self.day!=day:
            self.part,self.daily=locked_models(self.data,day)
            self.day=day
            self.days.append(dict(day=day,source=digest(self.part),issued=t,models={},
                                  observed_through=day,math=None))
        if trial is not None:
            week=day-((day//DAY+3)%7)*DAY
            check(trial['week']==week,'weekly selection clock')
            expected=discovery.run(self.part,self.feedback)
            check(canonical(trial)==canonical(expected),'weekly strategy selection differs')
            self.trial=expected
            self.counts['searches']+=1
            self.counts['variants']+=len(expected['ranking'])
        if discovery.NAME in new:
            value=new[discovery.NAME]
            if value==protective(discovery.NAME,day,'Shadow model offline'):
                self.counts['unavailable']+=1
            else:
                check(self.trial and self.trial['week']==day-((day//DAY+3)%7)*DAY,
                      'missing current weekly selection')
                discovery.attach(self.daily,self.trial,self.feedback)
        for name,value in new.items():
            if name==discovery.NAME and value==protective(name,day,'Shadow model offline'):
                continue
            expected=self.daily[name]
            check(canonical(value)==canonical(expected),f'{name} model mismatch at {day}')
            self.days[-1]['models'][name]=value['id']
            self.counts['forecasts']+=1
        learned={n:m for n,m in new.items() if n in model.PRIORS}
        if learned:
            proof=forecast_math.verify(self.part,day,learned)
            self.days[-1]['math']=proof
            self.counts['learned']+=len(learned)

    def quote(self,t,mark_hash,metrics):
        if self.current is None:
            self.current=next(self.stream,None)
        prior=self.previous if self.last is not None and t-self.last<=paper.FRESH else {}
        check_features(metrics,t,prior,self.liq)
        if self.current:
            check(self.current[0]>=t,'orphaned quote')
            if self.current[0]==t:
                _,anchor,snap=self.current
                check(anchor==mark_hash,'quote and ledger are from different observations')
                check_snapshot(snap,t,prior,self.liq,metrics)
                self.current=None
                self.source=digest([self.source,t,anchor,snap])
                self.first_book=self.first_book or t
                self.last_book=t
                self.counts['two_sided']+=1
                return snap
        if self.first_book:
            self.counts['missing_books']+=1
            self.last_gap=t
        else:
            self.counts['legacy']+=1
        return None

    def observe(self,rows,cash):
        actions=defaultdict(list)
        new={}
        trial=None
        funds=[]
        t=None
        for stamp,kind,c,msg,p in rows:
            name=cohort.PRIMARY
            if kind=='control':
                a=self.traders[name].account
                if msg.startswith('Halt latched'):
                    a['halt']=a['halt'] or 'operator halt'
                elif msg.startswith('Manual halt released'):
                    a['halt']=None
            elif kind=='liquidations':
                self.liq=p
            elif kind=='warning' and msg.startswith('Liquidation aggregate unavailable'):
                self.liq=None
            elif kind=='discovery':
                check(trial is None,'repeated selection event')
                trial=p
            elif kind=='mark':
                t=stamp
                mark=p
            if kind.startswith('shadow.'):
                name,kind,p=p['name'],kind[7:],p['data']
            if kind=='model':
                check(name in NAMES and name not in new and name==p['name'] and
                      (name not in self.models or p['id']!=self.models[name]['id']),
                      'wrong or duplicate model')
                new[name]=p
            elif kind=='funding':
                funds.append((name,p))
            elif kind in paper_audit.ACTIONS:
                actions[name].append((kind,c,msg,p))
        if t is None:
            check(trial is None and not actions and not new and not funds,'decision outside a mark')
            return
        idx,when,mark_hash=next(self.marks)
        check(when==t,'ledger clock mismatch')
        if mark.get('policy') is None:
            check(not self.policy_enrolled and idx<=EARLY_LAST[0] and t<=EARLY_LAST[1],
                  'missing enrolled policy')
            self.counts['before_policy']+=1
        else:
            check(mark['policy']==self.policy,'different registered policy')
            self.policy_enrolled=True
        members=set(mark.get('shadow_net') or mark['shadow_equity'])
        check(cohort.PRIMARY in members and members<=NAMES and set(new)<=members
              and set(self.traders)<=members,'unknown account or changed participant')
        if self.policy_enrolled:
            check(members==NAMES,'incomplete registered comparison')
        metrics=mark['markets']
        snapshot=self.quote(t,mark_hash,metrics)
        day=(t-BAR)//DAY*DAY
        degraded=bool(mark.get('degraded'))
        self.predict(day,new,trial,t,degraded)
        self.models.update(new)
        check(set(self.models)==members,'missing participant forecast')
        for name in members:
            item=self.models[name]
            check(item['asof']==day and (item==protective(name,day))==degraded,
                  'stale or inconsistent protective forecast')
            if name not in self.traders:
                self.traders[name]=Trader(name)
        for name,p in funds:
            a=self.traders[name].account
            a['cash']+=p['usd']
            a['funding']+=p['usd']
        blocked='Funding incomplete' if cash.due else None
        if degraded:
            blocked=next(msg for _,k,_,msg,_ in reversed(rows) if k=='error')
        primary=self.traders[cohort.PRIMARY]
        for name in [cohort.PRIMARY,*sorted(members-{cohort.PRIMARY})]:
            trader=self.traders[name]
            trader.apply(t,self.models[name],metrics,snapshot,actions[name],
                         blocked or primary.account['halt'])
        prices={c:v['mark'] for c,v in metrics.items()}
        self.feedback=dict(t=t,rows=[x.feedback(prices) for x in self.traders.values()])
        self.previous,self.last=metrics,t

    def finish(self,verified,money):
        s=self.state
        check(self.current is None and next(self.stream,None) is None and next(self.marks,None) is None,
              'unmatched market inputs')
        check(verified['hash']==money['head'] and self.last==s['last_ok'] and
              self.models[cohort.PRIMARY]==s['model'],'different final forecast')
        if self.counts['before_policy']:
            actual=self.db.execute("SELECT id,t,hash FROM ledger WHERE id=?",(EARLY_LAST[0],)).fetchone()
            check(actual and tuple(actual)==EARLY_LAST,'unknown pre-enrollment history')
        if self.trial and 'error' not in (s.get('trial') or {}):
            check(s['trial']==self.trial,'wrong final strategy selection')
        accounts=[]
        for name,obj in sorted(self.traders.items()):
            accounts.append(obj.final(s if name==cohort.PRIMARY else s['shadows'][name]))
        totals=Counter()
        for trader in self.traders.values():
            totals.update(trader.counts)
        check(totals['orders']==money['orders'] and sum(x['fills'] for x in accounts)==money['fills'],
              'order counts differ from cash audit')
        return dict(head=money['head'],tip=verified['records'],started=s['started'],through=self.last,
            policy=self.policy,primary=cohort.PRIMARY,marks=money['marks'],accounts=accounts,
            daily=self.days,counts=dict(self.counts+totals),fills=money['fills'],
            before_capture=self.counts['legacy'],book_count=self.counts['two_sided'],
            book_gaps=self.counts['missing_books'],last_gap=self.last_gap,first_book=self.first_book,
            last_book=self.last_book,book_digest=self.source,approved_for_trading=False)


def replay(db,data,books=()):
    """The caller supplies a static SQLite snapshot and matching immutable inputs."""
    policy=cohort.protocol()['code']
    check(policy==cohort.fingerprint()==paper.POLICY_ID,'active risk or forecast source changed')
    validate_history(data)
    verified=journal.verify(db)
    observer=Replay(db,journal.read(db),data,books,policy)
    money=paper_audit.audit(db,observer=observer.observe)
    return observer.finish(verified,money)


def live(directory=STATE):
    import book_tape,continuity
    with closing(continuity.existing(directory/'paper.sqlite3')) as src,closing(sqlite3.connect('')) as db:
        src.backup(db,pages=256,sleep=.05)
        db.execute('PRAGMA query_only=ON')
        return replay(db,load(directory/'rolling.gz'),book_tape.rows(directory,db,allow_gaps=True))


if __name__=='__main__':
    print(json.dumps(live(),indent=2,allow_nan=False))
