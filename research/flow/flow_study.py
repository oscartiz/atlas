"""Append-only prospective forecast receipts and replay. Reads the existing paper tape only."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from hashlib import sha256
import json
import os
import sys

import carry_records as log
import flow_alpha as alpha
import flow_feed as feed
import flow_score as score
import flow_trade as trader
from flow_alpha import check, CALIBRATION, MODELS
from history import APP, COINS, EVIDENCE, HOUR, ROOT, canonical, digest, now

BASE=APP/'state'
HOME=APP/'flow-state'
WORKER=APP/'flow-worker'
LOCK=EVIDENCE/'flow-plan.json'
START=1797811200000
DELAY=180_000
MODULES=('flow_study','flow_feed','flow_alpha','flow_score','flow_trade','flow_display',
         'book_tape','journal','risk','ioc_depth','history','market','unit_data','pair_model','model',
         'carry_records','flow_service')
FILES=tuple(k+'.py' for k in MODULES)


def design():
    return dict(start=START,scoring=START+CALIBRATION*HOUR,end=START+score.LENGTH*HOUR,
                days=score.DAYS,hours=score.LENGTH,deadline=DELAY,
                code={f:sha256((ROOT/f).read_bytes()).hexdigest() for f in FILES},
                names=list(MODELS),coins=list(COINS),primary=alpha.RICH,inputs=list(alpha.NAMES),
                price_inputs=list(alpha.PRICES),memory_hours=alpha.MEMORY,learning_hours=CALIBRATION,
                penalty=alpha.PENALTY,margin_bp=alpha.EDGE,
                fit='Pooled BTC and ETH ridge, fixed scaling, clip coordinates to 4 and training returns to 300 bp. Prior 336 clock hours with matured labels only. No other fitted hyperparameters.',
                hypothesis='The preceding hour of order book, basis, open interest, funding, volume and optional liquidation data improves predictions and returns over the same price-only learner.',
                decision='One strongest eligible leg or cash. Forecast magnitude above 15 bp plus half the estimation width. Up to $500 notional and a $2 realized-variation risk target. Identical volatility sizing across controls.',
                time='At each UTC hour seal a forecast before minute 3. Features use the preceding complete hour. First reference at minute 4, reversal from minute 49. Use the next observed book for each simulated execution. The label is the midpoint change between the two designated later books, independent of fills.',
                cost='Ten basis point limits rounded inward from the reference midpoint. Both directions must fit on opening. Charge 4.5 bp per fill and walk subsequent displayed depth. At most three reductions. Unresolved exposure vetoes comparison. Extra stress deducts repeated fees and positive order shortfalls.',
                risk='Each policy starts at $10000. Independent 2% daily loss and persistent 8% drawdown stops at observed marks. No funding crossing. Unknown or incomplete outcomes preclude a pass.',
                score='After 72 training hours, use 90 full UTC days. Interim day 30. Need complete evidence, at least 20 completed trades, positive net and stress, lower absolute forecast error than Price ridge, no risk stop, Sharpe higher than every trading control and zero. Positive lower mean daily excess return bound against all five alternatives.',
                bootstrap=dict(draws=score.DRAWS,seed=score.SEED,days=score.BLOCK,tail=.05/5),
                restrictions='Research observations only. No exchange orders or account access, paper credit, deployment or allocation.')


def register():
    check(not any(p.exists() or p.is_symlink() for p in (HOME,WORKER,LOCK)),'existing flow study')
    z=feed.anchor(BASE)
    active=feed.state(BASE)
    plan=json.loads((EVIDENCE/'prospective.json').read_text())
    created=now()
    check(plan['id']==digest({k:v for k,v in plan.items() if k!='id'}) and
          plan['start']==START and plan['code']==active['policy']==z['policy'] and not active['paused']
          and 0<=created-z['latest'][3]<=180_000 and z['latest'][1]==active['trial']
          and created<START, 'unverified paper enrollment or missed registration')
    return log.publish(LOCK,dict(design(),created=created,first=z['first'],anchor=z['latest'],
                                  trial=active['trial'],incumbent=plan['primary'],policy=z['policy']))


def config():
    cfg=log.read(LOCK)
    check(cfg['created']<START and cfg['anchor'][1]==cfg['trial'] and
          all(cfg[k]==v for k,v in design().items()),'flow study sources changed')
    return cfg


def slot(cfg,n):
    t=cfg['start']+n*HOUR
    return str(n),t,t+cfg['deadline']


def path(root,n):
    return root/f'event-{n:04d}.json'


def decode(root,cfg,n,parent,clock):
    p=path(root,n)
    key,t,deadline=slot(cfg,n)
    raw,issue,identity=log.inspect(p,parent,(key,t,deadline),clock)
    ack=p.with_suffix('.receipt')
    published=log.read(ack)['published'] if ack.exists() else None
    data=raw['data']
    if data is not None:
        check(data['source']['start']==t-HOUR and data['source']['after'][3]<=raw['created']
              and data['source']['after'][3]>=t,'unavailable hour at prediction')
        if data['source']['issue'] or data['paused']:
            issue=issue or 'paper interruption'
        if data['outcome'] and any(r['state']['unresolved'] for r in data['outcome']['accounts'].values()):
            issue=issue or 'unresolved exit'
        if n<cfg['hours']:
            prediction=data['forecast']
            check(prediction['t']==t and prediction['id']==digest({k:v for k,v in prediction.items() if k!='id'}),
                  'invalid forecast')
        else:
            check(data['forecast'] is None,'post-study prediction')
    return dict(id=identity,index=n,t=t,valid=issue is None,issue=issue,created=raw['created'],
                published=published,forecast=data['forecast'] if data else None,
                outcome=data['outcome'] if data else None,source=data['source'] if data else None,
                paused=data['paused'] if data else True)


class Ledger:
    def __init__(self,cfg):
        self.cfg=cfg
        self.head=cfg['id']
        self.accounts={k:trader.fresh() for k in MODELS}
        self.history=[]
        self.events=[]

    def example(self,label):
        previous=self.events[-1]['forecast']
        return dict(t=label['t'],matured=label['matured'],y=label['y'],
                    x={c:previous['features'][c]['x'] for c in COINS})

    def calculate(self,source,frames,paused):
        n=len(self.events)
        t=self.cfg['start']+n*HOUR
        check(source['start']==t-HOUR and source['inputs']==digest(frames),'different source hour')
        previous=self.events[-1] if n else None
        outcome=None
        training=self.history
        if previous and previous['valid'] and previous['forecast']:
            outcome=trader.outcome(t-HOUR,frames,previous['forecast'],self.accounts)
            if not source['issue'] and not paused:
                training=[*training,self.example(outcome['label'])]
        forecast=None
        if n<self.cfg['hours']:
            features=alpha.signals(t,frames)
            forecast=alpha.forecast(t,features,training,paused=paused or source['issue'])
        return dict(source=source,outcome=outcome,forecast=forecast,paused=paused)

    def append(self,event):
        n=len(self.events)
        check(event['index']==n and n<=self.cfg['hours'] and
              event['t']==self.cfg['start']+n*HOUR, 'invalid observer cursor')
        outcome=event['outcome']
        if outcome:
            check(n>0 and self.events[-1]['valid'] and outcome['label']['t']==event['t']-HOUR
                  and outcome['label']['matured']<event['t'],'unavailable label')
            if event['valid']:
                self.history.append(self.example(outcome['label']))
            for k,row in outcome['accounts'].items():
                score.reconcile(row)
                self.accounts[k]=row['state']
        self.head=event['id']
        self.events.append(event)


def enrollment(root,cfg,create=False):
    p=root/'enrollment.json'
    if create:
        t=now()
        check(cfg['created']<=t<cfg['start'],'late enrollment')
        log.publish(p,dict(study=cfg['id'],created=t,trial=cfg['trial']))
    data=log.read(p)
    check(data['study']==cfg['id'] and data['trial']==cfg['trial'] and
          cfg['created']<=data['created']<cfg['start'],'incorrect observer enrollment')
    return data


def records(root,cfg,clock,*,verify=False,reader=None):
    enrollment(root,cfg)
    ledger=Ledger(cfg)
    files=sorted(root.glob('event-*.json'))
    acks={p.with_suffix('.json') for p in root.glob('event-*.receipt')}
    check(acks<=set(files),'receipt without event')
    for n,p in enumerate(files):
        check(p==path(root,n),'missing observation')
        e=decode(root,cfg,n,ledger.head,clock)
        if verify and e['source'] is not None:
            inputs,frames=reader(cfg,e['t']-HOUR)
            recomputed=ledger.calculate(inputs,frames,e['paused'])
            check(canonical(recomputed)==canonical({k:e[k] for k in recomputed}),
                  'different source, model, outcome or execution')
        ledger.append(e)
    latest=root/'latest.json'
    if latest.exists():
        tip=log.read(latest)
        n=tip['events']
        check(tip['study']==cfg['id'] and n<=len(files) and (ledger.events[n-1]['id'] if n
              else cfg['id'])==tip['head'],'observer history rolled back')
    return ledger


def record(root,ledger,clock,reader,status):
    cfg=ledger.cfg
    n=len(ledger.events)
    key,t,deadline=slot(cfg,n)
    check(n<=cfg['hours'] and clock()>=t,'observation is not due')
    payload=None
    if clock()<deadline:
        source,frames=reader(cfg,t-HOUR)
        active=status()
        stamp=clock()
        check(active['trial']==cfg['trial'] and active['policy']==cfg['policy'] and
              t<=source['after'][3]<=active['through'] and 0<=stamp-active['through']<=180_000,
              'paper observation not ready')
        payload=ledger.calculate(source,frames,active['paused'])
    p=path(root,n)
    created=clock()
    check(t<=created and not p.exists() and not p.with_suffix('.receipt').exists(),
          'clock rollback or duplicate event')
    if created>=deadline:
        payload=None
    item=log.publish(p,dict(prev=ledger.head,slot=key,created=created,data=payload))
    published=clock()
    log.publish(p.with_suffix('.receipt'),dict(record=item['id'],published=published))
    e=decode(root,cfg,n,ledger.head,clock())
    ledger.append(e)
    return e


def report(root,ledger,clock,verify):
    events=ledger.events
    current=score.compare(events)
    checkpoints={}
    for d in score.MILESTONES:
        upto=CALIBRATION+24*d+1
        if len(events)>=upto:
            fixed=score.compare(events[:upto]) if len(events)>upto else current
            p=root/f'review-{d}.json'
            if not verify and not p.exists():
                log.publish(p,fixed)
            check(log.read(p)==dict(fixed,id=digest(fixed)),'fixed review differs')
            checkpoints[str(d)]=digest(fixed)
    last=events[-1] if events else None
    row=dict(study=ledger.cfg['id'],head=ledger.head,checked=clock(),events=len(events),report=current,
             latest=last,training_hours=len(ledger.history),checkpoints=checkpoints,
             approved_for_trading=False,paper_hours=0)
    if verify:
        saved=log.read(root/'latest.json')
        check(all(canonical(saved[k])==canonical(v) for k,v in row.items() if k!='checked'),
              'observer report differs')
    else:
        import flow_display
        flow_display.save(root,ledger.cfg,row,events)
        log.publish(root/'latest.json',row,replace=True)
    return row


def check_tail(root,cfg,row,t):
    """Detect loss of the newest receipt or a fixed review between hourly publications."""
    enrollment(root,cfg)
    n=row['events']
    if n:
        parent=log.read(path(root,n-1))['prev']
        latest=decode(root,cfg,n-1,parent,t)
        check(row['latest']==latest and latest['id']==row['head'],'cached observer tail differs')
    else:
        check(row['head']==cfg['id'] and row['latest'] is None,'unexpected scheduled results')
    for d in score.MILESTONES:
        if n>CALIBRATION+24*d:
            fixed=log.read(root/f'review-{d}.json')
            check(fixed['id']==row['checkpoints'][str(d)],'missing or changed fixed report')
            if n==CALIBRATION+24*d+1:
                check(fixed['id']==digest(row['report']),'terminal report differs')


def observe(root,cfg,*,verify=False,clock=now,reader=None,status=None):
    reader=reader or (lambda plan,t:feed.read_hour(BASE,plan,t))
    status=status or (lambda:feed.state(BASE))
    clock_now=clock()
    due=max(0,min(cfg['hours']+1,(clock_now-cfg['start'])//HOUR+1))
    latest=root/'latest.json'
    if not verify and latest.exists():
        row=log.read(latest)
        check(row['study']==cfg['id'] and row['events']<=due,'wrong deployment or clock rollback')
        if row['events']==due:
            check_tail(root,cfg,row,clock_now)
            return row
    ledger=records(root,cfg,clock_now,verify=verify,reader=reader)
    if verify:
        check(len(ledger.events)==due,'publication missing or still in progress')
    else:
        while len(ledger.events)<due:
            stamp=clock()
            _,opens,closes=slot(cfg,len(ledger.events))
            if stamp<closes and status()['through']<opens:
                return None
            record(root,ledger,clock,reader,status)
        if any(len(ledger.events)>CALIBRATION+24*d and not (root/f'review-{d}.json').exists()
               for d in score.MILESTONES):
            ledger=records(root,cfg,clock(),verify=True,reader=reader)
    return report(root,ledger,clock,verify)


def main():
    os.umask(0o077)
    if sys.argv[1:]==['register']:
        print('Recorded prospective study',register()['id'])
        return
    cfg=config()
    if sys.argv[1:]==['observe']:
        check(ROOT==WORKER,'observer runs only from its enrolled private directory')
        with log.writer(HOME):
            try:
                row=observe(HOME,cfg)
            except Exception as exc:
                log.publish(HOME/'problem.json',dict(t=now(),message=type(exc).__name__),replace=True)
                raise
    elif sys.argv[1:]==['verify']:
        row=observe(HOME,cfg,verify=True)
    else:
        raise SystemExit('Use observe or verify')
    if sys.argv[1:]==['verify']:
        print(canonical({k:row[k] for k in ('study','head','events','report','approved_for_trading')}))
        check(not row['report'].get('issues'),'incomplete prospective comparison')


if __name__=='__main__':
    main()

