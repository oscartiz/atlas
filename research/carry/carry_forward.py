"""Precommitted forecasts and market observations, isolated from all paper accounts."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import json
import os
import sys
from pathlib import Path

import carry_records as log
import carry_score as score
import history
import market
import pair_model as pm
import unit_data as u
import unit_depth as depth
from history import APP,ROOT,EVIDENCE,DAY,HOUR,BAR,canonical,digest,now,write
from unit_data import check

COINS=('BTC','ETH','SOL','PUMP','ENA','XPL')
BEGIN=u.END+DAY
DAYS=180
REVIEWS=(30,90,180)
PLAN=EVIDENCE/'carry-schedule.json'
HOME=APP/'carry-state'
WORKER=APP/'carry-worker'
MODULES=('history','market','risk','model','pair_model','pair_sim','pair_study',
         'pair_check','pair_history','unit_data','unit_study','unit_audit','unit_depth',
         'pair_depth','carry_horizon','carry_score','carry_records','carry_forward')
INPUTS=('unit-plan.json','unit-pairs.json.gz','unit-coverage.json','pair-protocol.json',
        'duration-plan.json','unit-lock.json')
FILES=tuple(k+'.py' for k in MODULES)+tuple('evidence/'+f for f in INPUTS)


def spec():
    from hashlib import sha256
    return dict(start=BEGIN,days=DAYS,reviews=list(REVIEWS),coins=list(COINS),
        sources={p:sha256((ROOT/p).read_bytes()).hexdigest() for p in FILES},
        universe='Six complete paired histories from the transfer study, fixed before future data. WLD has no spot history.',
        policies=list(score.POLICIES),candidate='adjusted',initial_per_market=10000,
        window='Issue after 01:00 and before 03:45 UTC on each day using data through midnight. No late publication credit.',
        depth='Attempt each 1700 USD paired book once per day from 04:01 to 04:16 UTC. Transport gaps veto a pass. Recorded thin depth stays in the diagnostic.',
        market_data='Exact four-hour paired candles, all hourly settlements and fixed common lot sizes. No interpolation.',
        valuation='Replay recorded forecasts using original costs, funding proxies and controls. Double execution costs separately. Force-close at each review horizon for comparison.',
        inference=score.INFERENCE,restrictions='Every scheduled event is required. Only day 180 is a statistical screen. No signing, promotion, order, position or coverage credit.')


def register():
    check(not PLAN.exists() and now()<BEGIN,'Enrollment closed or already registered')
    _,coverage=u.read()
    check([c for c in u.SLOTS if coverage['counts'][c]['complete']]==list(COINS),
          'Instrument selection differs')
    hypothesis=json.loads((EVIDENCE/'duration-plan.json').read_text())
    check(hypothesis['definition']['code']==digest((ROOT/'carry_horizon.py').read_text()),
          'Duration code differs from exploration')
    record=dict(created=now(),study=spec())
    check(record['created']<BEGIN,'Enrollment too late')
    print('Registered',log.publish(PLAN,record)['id'])


def config():
    record=log.read(PLAN)
    check(record['study']==spec() and record['created']<BEGIN,'Research lock changed')
    return record


def schedule():
    for index in range(DAYS):
        day=BEGIN+index*DAY
        yield (f'{index:03}-forecast',day+HOUR,day+BAR-900000)
        yield (f'{index:03}-books',day+BAR+60000,day+BAR+960000)
    end=BEGIN+DAYS*DAY
    yield (f'{DAYS:03}-close',end+HOUR,end+DAY)


def enrollment(root,plan,create=False):
    path=root/'enrolled.json'
    slot=('enrolled',plan['created'],BEGIN)
    if create:
        check(root.is_dir() and not (root/'events').exists() and now()<BEGIN,'Not a clean enrollment')
        (root/'events').mkdir(mode=0o700)
        (root/'reviews').mkdir(mode=0o700)
        log.commit(path,plan['id'],slot,dict(trading=False,study=plan['id']))
    item,issue,head=log.inspect(path,plan['id'],slot,now())
    check(not issue and item['data']==dict(trading=False,study=plan['id']),'Bad enrollment')
    return head


def history_seed():
    data,_=u.read()
    return {c:u.bars(data,c) for c in COINS}


def fetch(start,end):
    """Only fully closed market data. Never fetch a book for an expired window."""
    check(start<end<=now()//DAY*DAY,'Cannot observe an unfinished day')
    batch={}
    for c in COINS:
        spots=market.candles('@'+str(u.SLOTS[c][0]),start,end)
        history.require_grid(spots,start,end,BAR,c+' spot')
        perp=history.download(c,start,end)
        batch[c]=[dict(t=s['t'],spot=s,perp={k:v for k,v in p.items() if k!='rates'},
                       rates=p['rates']) for s,p in zip(spots,perp,strict=True)]
    return batch


def extend(series,raw,end):
    check(set(raw)==set(series)==set(COINS),'Wrong paired market universe')
    for c,bars in series.items():
        extra=raw[c]
        score.validate(extra)
        check(extra[0]['t']==bars[-1]['t']+BAR and extra[-1]['t']+BAR==end,
              'Wrong market data boundaries')
        bars.extend(extra)


def read_chain(root,plan,t):
    heads=[enrollment(root,plan)]
    files={f.name for f in (root/'events').iterdir() if f.name.endswith(('.json','.receipt','.intent'))}
    items=[]
    last=plan['created']
    for slot in schedule():
        key,a,b=slot
        path=root/'events'/(key+'.json')
        if path.name not in files:
            # Only one unfinished book request may exist, at the current slot.
            if key.endswith('-books') and key+'.intent' in files:
                intent=log.read(path.with_suffix('.intent'))
                check(intent['prev']==heads[-1] and a<=intent['started']<b and
                      intent['started']<=t and intent['slot']==key,'Bad interrupted sample')
                files.remove(key+'.intent')
            break
        files.remove(path.name)
        files.discard(key+'.receipt')
        item,problem,head=log.inspect(path,heads[-1],slot,t)
        check(item['created']>=last,'Decreasing publication time')
        if key.endswith('-books') and (key+'.intent') in files:
            files.remove(key+'.intent')
            intent=log.read(path.with_suffix('.intent'))
            check(intent['prev']==heads[-1] and intent['slot']==key and
                  a<=intent['started']<b and intent['started']<=item['created'],'Bad sample intent')
            if item['data'] is not None:
                check(item['data']['intent']==intent['id'],'Book sample differs from intent')
        elif key.endswith('-books') and item['data'] is not None:
            raise ValueError('Uncommitted quote collection')
        last=item['created']
        items.append((slot,item,problem))
        heads.append(head)
    check(not files,'Unexpected, out-of-order or orphaned research records')
    if (root/'latest.json').exists():
        previous=log.read(root/'latest.json')
        count=previous['events']
        check(previous['study']==plan['id'] and previous['updated']<=t and
              0<=count<len(heads) and previous['head']==heads[count],'Research history rolled back')
    return heads,items


def build_series(items,verify=False):
    series=history_seed()
    issued=[]
    for slot,item,problem in items:
        key,a,b=slot
        if problem or key.endswith('-books'):
            continue
        day=a-HOUR
        data=item['data']
        extend(series,data['bars'],day)
        if key.endswith('-forecast'):
            points=data['forecasts']
            check(set(points)==set(COINS) and all(x['asof']==day for pair in points.values()
                  for x in pair.values()),'Wrong forecast day or assets')
            if verify:
                for c in COINS:
                    check(digest(score.forecast(series[c]))==digest(points[c]),'Causal forecast mismatch')
            issued.append(points)
    return series,issued


def measurements(slot,item):
    key,a,b=slot
    rows=item['data']['samples']
    check([r['coin'] for r in rows]==list(COINS),'Wrong book universe')
    out={}
    for r in rows:
        check(a<=r['time']<=item['created']<b,'Wrong quote window')
        if 'failure' in r:
            check(r['time']<=r['failure']['t']<=item['created'],'Wrong failure time')
        else:
            for leg in ('initial','spot','later'):
                quote=r[leg]
                check(r['time']<=quote['start']<=quote['received']<=item['created'],
                      'Book outside observation interval')
        out[r['coin']]=depth.measure(r)
    return out


def record(root,slot,head,items,t):
    key,a,b=slot
    path=root/'events'/(key+'.json')
    if t>=b:
        log.commit(path,head,slot,None)
        return
    if key.endswith('-books'):
        intent_path=path.with_suffix('.intent')
        if intent_path.exists():
            # Never replace the first attempt with more favorable quotes.
            return
        started=now()
        check(a<=started<b,'Outside book window')
        intent=log.publish(intent_path,dict(slot=key,prev=head,started=started))
        payload=dict(intent=intent['id'],samples=[depth.observe(c) for c in COINS])
        measurements(slot,dict(data=payload,created=now()))
    else:
        series,_=build_series(items)
        day=a-HOUR
        payload=dict(bars=fetch(series[COINS[0]][-1]['t']+BAR,day))
        extend(series,payload['bars'],day)
        if key.endswith('-forecast'):
            payload['forecasts']={c:score.forecast(series[c]) for c in COINS}
    log.commit(path,head,slot,payload)


def review(root,items,heads,n,*,save=False,verify=False):
    path=root/'reviews'/f'day-{n}.json'
    # The next midnight data release is the first complete evidence for day n.
    cut=2*n+1
    window=items[:cut]
    prior=log.read(root/'latest.json')['reviews'] if (root/'latest.json').exists() else []
    anchored=next((r['head'] for r in prior if r['days']==n),None)
    check(not anchored or path.exists(),'Previously published review missing')
    if len(window)<cut or any(problem for _,__,problem in window):
        check(not path.exists(),'Premature review or missing evidence')
        return None
    record=log.read(path) if path.exists() else None
    if record:
        check(record['source']==heads[cut] and record['days']==n and not record['approved_for_trading'],
              'Unlinked review')
        check(not anchored or anchored==record['id'],'Published review changed')
        check(record['checks']['complete']==(n==DAYS) and
              record['passes_statistical_screen']==all(record['checks'].values()),'Inconsistent review verdict')
    if (not record and save) or verify or (record and not anchored):
        series,issued=build_series(window)
        books=[measurements(slot,item) for slot,item,_ in window if slot[0].endswith('-books')]
        check(len(books)==n and len(issued)==n+(n<DAYS),'Review count mismatch')
        accounts={c:score.assess(series[c],[row[c] for row in issued[:n]],
                  [r[c]['usable'] for r in books],min(u.SLOTS[c][2:4])) for c in COINS}
        summary=score.compare(accounts,n,n==DAYS)
        failures=sum(q['reason'].startswith('Request failed') for r in books for q in r.values())
        summary['checks']['transport']=failures==0
        summary['passes_statistical_screen']=all(summary['checks'].values())
        summary['failed_requests']=failures
        expected=dict(source=heads[cut],accounts=accounts,**summary)
        if not record and save:
            record=log.publish(path,expected)
        check(record and record['id']==digest(expected),'Review or independent rerun missing')
    if record:
        return dict(days=n,head=record['id'],checks=record['checks'],
                    passes_statistical_screen=record['passes_statistical_screen'],
                    net={k:v['net'] for k,v in record['paths']['base'].items()},
                    trades=record['paths']['base']['adjusted']['trades'],
                    unquoted=record['paths']['base']['adjusted']['unquoted_fills'])


def summarize(root,p,t,heads,items,*,save=False,verify=False):
    slots=list(schedule())
    missing=[]
    issued=samples=0
    latest=last_books=None
    usable=dict.fromkeys(COINS,0)
    request_failures=0
    complete_days=0
    for slot,item,issue in items:
        key=slot[0]
        if issue:
            missing.append(dict(slot=key,reason=issue))
        elif key.endswith('-books'):
            last_books=measurements(slot,item)
            samples+=1
            for coin,row in last_books.items():
                usable[coin]+=int(row['usable'])
                request_failures+=int(row.get('reason','').startswith('Request failed'))
        else:
            complete_days=(slot[1]-HOUR-BEGIN)//DAY
            if key.endswith('-forecast'):
                issued+=1
                latest=item
    for key,a,b in slots[len(items):]:
        if b<=t:
            missing.append(dict(slot=key,reason='missed window'))
    if verify:
        build_series(items,True)
    reviews=[r for n in REVIEWS if (r:=review(root,items,heads,n,save=save,verify=verify))]
    current={}
    if latest:
        for coin,row in latest['data']['forecasts'].items():
            current[coin]=dict(original_id=row['original']['id'],adjusted_id=row['adjusted']['id'],
                original=pm.decide(pm.MODEL,row['original'],False)[0],
                adjusted=pm.decide(pm.MODEL,row['adjusted'],False)[0],
                expected_days=row['adjusted']['duration']['expected_days'])
    stage=('invalid' if missing else 'degraded' if request_failures else 'scheduled' if t<slots[0][1] else
           'complete' if len(items)==len(slots) and len(reviews)==len(REVIEWS) else 'observing')
    return dict(study=p['id'],updated=t,phase=stage,events=len(items),head=heads[-1],
                start=BEGIN,end=BEGIN+DAYS*DAY,horizon=DAYS,days=complete_days if not missing else None,
                issued=issued,samples=samples,issues=missing,usable=usable,failures=request_failures,
                forecasts=current,latest=latest['created'] if latest else None,reviews=reviews,
                last_books=last_books,next=list(slots[len(items)]) if len(items)<len(slots) else None,
                trading_enabled=False,approved_for_trading=False)


def tick(root,plan,*,verify=False):
    t=now()
    heads,items=read_chain(root,plan,t)
    if not verify:
        slots=list(schedule())
        # Report missed windows explicitly. No make-up forecasts or stale book reads.
        refreshed=False
        for slot in slots[len(items):]:
            t=now()
            if t<slot[1]:
                break
            if t>=slot[2]:
                record(root,slot,heads[-1],items,t)
                path=root/'events'/(slot[0]+'.json')
                item,problem,head=log.inspect(path,heads[-1],slot,now())
                items.append((slot,item,problem))
                heads.append(head)
                refreshed=True
                continue
            record(root,slot,heads[-1],items,t)
            refreshed=True
            break
        if refreshed:
            heads,items=read_chain(root,plan,now())
    summary=summarize(root,plan,now(),heads,items,save=not verify,verify=verify)
    if not verify:
        log.publish(root/'latest.json',summary,replace=True)
    return summary


def main():
    os.umask(0o077)
    args=sys.argv[1:]
    if args==['register']:
        return register()
    check((ROOT==WORKER or history.DEPLOYED.read_text()==str(ROOT)) and HOME.is_dir(),
          'Use the installed observer or registered Atlas source')
    if args==['observe'] and ROOT==WORKER:
        with log.writer(HOME):
            r=tick(HOME,config())
        if r['issues']:
            print('Unscorable windows',len(r['issues']),flush=True)
        return
    if args!=['verify']:
        raise SystemExit('usage: python3 research/carry/carry_forward.py verify')
    r=tick(HOME,config(),verify=True)
    print(json.dumps(r,indent=2))
    if r['issues'] or r['failures']:
        raise SystemExit(1)


if __name__=='__main__':
    main()
