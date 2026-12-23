"""Isolated emergency load test. Invented prices and times earn zero paper hours."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import argparse
from contextlib import closing,contextmanager
import json

import continuity as c
import emergency
import emergency_drill as drill
import journal
import pair_forward as hedge
import pair_recovery as phases
import paper
from history import APP,BAR,DAY,HOUR,COINS,digest


def _isolated():
    c.require(not c.APP.resolve().is_relative_to(APP.resolve()) and c.RECOVERY==c.APP/'recovery'
              and (c.APP/'synthetic-stop-load').is_file(),'Requires a disposable load trial')
    emergency.registered()
    for kind in emergency.EXPECTED:
        c.require(all(p.resolve().is_relative_to(c.APP.resolve()) for p in c.paths(kind)),
                  'Ledger outside load trial')


def _advance(point,day):
    if point['asof']==day:
        return point
    out=dict(point,asof=day,synthetic=True)
    out.pop('id')
    out['id']=digest(out)[:16]
    return out


def _market(pr,hd):
    s=journal.read(pr)
    model=s['model']
    forecasts={model['name']:model}
    for raw, in pr.execute("SELECT body FROM ledger WHERE kind='shadow.model' ORDER BY id"):
        event=json.loads(raw)
        forecasts[event['name']]=event['data']
    snap={}
    for x in s['markets']:
        coin=x['coin']
        mid=x['mid']
        snap[coin]=dict(mark=x['mark'],oracle=x['oracle'],decimals=5 if coin=='BTC' else 4,
                        oi=x['oi'],volume=x['volume'],funding=.0000125,
                        bids=[[mid*.99995,100]],asks=[[mid*1.00005,100]])
    state,head=hedge.last(hd)
    return forecasts,snap,s['liq_checked'],state,head


def _observe(clock,pr,hd,minutes):
    """One trial only. Use the two real transitions but batch replication and flushes."""
    _isolated()
    forecasts,snap,checked,state,head=_market(pr,hd)
    sm,pm=state['reference']
    def book(asset,mid,t):
        return dict(asset=asset,t=t,bids=[[mid*.9999,100]],asks=[[mid*1.0001,100]])
    for _ in range(minutes):
        clock[0]+=60000
        t=clock[0]
        day=(t-BAR)//DAY*DAY
        hour=t//HOUR*HOUR
        due=hour>state['hour']
        rates={coin:{hour:.0000125} for coin in COINS} if due else {}
        if next(iter(forecasts.values()))['asof']!=day:
            forecasts={k:_advance(f,day) for k,f in forecasts.items()}
        for x in snap.values():
            x['t']=t
        paper.apply(pr,t,forecasts,snap,rates,None,checked)
        point=_advance(state['point'],day)
        # The archived 30- and 90-day load receipts predate the new hedge rules.
        first=dict(engine='sequential-2',phase='prepare',t=t-2300,point=point,veto=None,
                   rates=[[hour,.0000125]] if due else [],
                   perp=book(hedge.PERP,pm,t-3500),spot=book(hedge.SPOT,sm,t-2800))
        second=dict(engine='sequential-2',phase='complete',t=t,veto=None,
                    perp=book(hedge.PERP,pm,t-100))
        for event in (first,second):
            with hd:
                hedge.append(hd,head,state,phases.process(state,event))
            head=hd.execute('SELECT hash FROM history ORDER BY id DESC LIMIT 1').fetchone()[0]
    for kind in emergency.EXPECTED:
        c.publish(kind)


def check(clock,closed):
    _isolated()
    group={kind:emergency.inspect(kind) for kind in emergency.EXPECTED}
    c.require(sum(row['accounts'] for row in group.values())==13,'Wrong account count')
    for kind,r in group.items():
        source,mirror=c.paths(kind)
        saved=c.check(source,mirror,kind)
        anchor=c._anchor(source,kind,required=True)
        c.require(saved['pending']==0 and r['head']==saved['hash']==anchor['hash']
                  and r['observed_ms']==clock[0] and not r['unsettled'] and not r['error']
                  and c.stopped(kind)==r['latched']==r['post_stop_observation']==closed
                  and r['open_legs']==(0 if closed else 15 if kind=='primary' else 6),
                  'Unexpected synthetic state for '+kind)
        if closed:
            c.require(not r['pending_instructions'],'Unfinished shutdown')
    return {kind:dict(records=r['record'],legs=r['open_legs'],head=r['head']) for kind,r in group.items()}


@contextmanager
def history(days=30):
    c.require(type(days) is int and 1<=days<=90,'Use 1 to 90 whole synthetic days')
    with drill.isolated() as clock:
        c.require(not c.APP.resolve().is_relative_to(APP.resolve()),'Unexpected load directory')
        (c.APP/'synthetic-stop-load').touch(exist_ok=False)
        _isolated()
        with closing(c.existing(c.paths('primary')[0],write=True)) as pr, \
             closing(c.existing(c.paths('hedge')[0],write=True)) as hd:
            # Temp-only performance setting. No durability conclusions from this fixture.
            for db in (pr,hd):
                db.execute('PRAGMA synchronous=OFF')
            _observe(clock,pr,hd,days*1440)
        check(clock,False)
        yield clock


def stop(clock):
    check(clock,False)
    c.require(not emergency.halt(),'Failed to request both simulated stops')
    clock[0]+=60000
    # The starting sample is at minute 04, safely away from hourly or daily boundaries.
    drill.primary_tick(clock[0],False)
    drill.hedge_tick(clock[0],False,archived=True)
    return check(clock,True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--days',type=int,default=30)
    args=parser.parse_args()
    print('Synthetic stop exercise only. Zero credited paper hours.',flush=True)
    with history(args.days) as clock:
        print('Minutes',args.days*1440,'before stop',check(clock,False),flush=True)
        print('After simulated stop',stop(clock),flush=True)
