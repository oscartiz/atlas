"""Two-phase HYPE paper execution. No network writes, signing or account credentials."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import contextmanager
from math import ceil, floor, isfinite
import signal
import time

import pair_forward as core
from history import BAR,DAY,HOUR,now
from pair_depth import read,mid,price
from pair_history import SPOT,PERP
from pair_model import decide

LOT=100
PREVIOUS='sequential-2'
ENGINE='sequential-3'


def observe_book(s,b,asset,t):
    if b['asset']!=asset or not 0<=t-b['t']<=5000:
        raise ValueError('old, future or mismatched hedge quote')
    for side in ('asks','bids'):
        prev=None
        for px,size in b[side]:
            if not isfinite(px+size) or min(px,size)<=0:
                raise ValueError('invalid hedge depth')
            if prev is not None and (px<=prev if side=='asks' else px>=prev):
                raise ValueError('unsorted depth')
            prev=px
    if not b['bids'][0][0]<b['asks'][0][0]:
        raise ValueError('crossed hedge book')
    latest=s.setdefault('book_times',{})
    if b['t']<=latest.get(asset,-1):
        raise ValueError('duplicate or regressing hedge book')
    latest[asset]=b['t']


def capacity(b,buy,ref):
    """Number of whole lots that fit both the depth collar and the order cap."""
    sign=1 if buy else -1
    qty=0.
    for px,size in b['asks' if buy else 'bids']:
        if sign*(px/ref-1)>.0012:
            break
        qty+=size
    return min(floor(qty*LOT+1e-8),floor(2300*LOT/max(ref,mid(b))))


def spot_reduction(held,requested,available,midpoint):
    """A paper spot sale must clear 10 USDC even at the edge of the price collar."""
    if not 0<requested<=held or available<0 or not isfinite(midpoint) or midpoint<=0:
        raise ValueError('invalid spot reduction')
    minimum=ceil(10*LOT/(midpoint*.9988))
    # A partial sale cannot rely on a future subminimum order to finish the exit.
    # A tiny risk trim may sell one minimum tranche, never more than inventory.
    size=min(held,available,max(requested,minimum))
    if 0<held-size<minimum:
        size=held if held<=available else held-minimum
    return size if size>=minimum else 0


def accrue(s,t,spot=None):
    """Freeze each hourly quantity before any change to short inventory."""
    old=s['hour']
    boundary=t//HOUR*HOUR
    if old is not None and boundary<old:
        raise ValueError('invalid funding clock')
    if old is not None:
        for stamp in range(old+HOUR,boundary+1,HOUR):
            for name,a in sorted(s['books'].items()):
                if a['short']:
                    s['obligations'].append(dict(t=stamp,name=name,units=a['short'],proxy=spot,
                                                  proxy_at=t if spot is not None else None))
    s['hour']=boundary


def settle(s,t,rates,spot):
    accrue(s,t,spot)
    pending,paid=[],[]
    for x in s['obligations']:
        if x['proxy'] is None:
            x.update(proxy=spot,proxy_at=t)
        rate=rates.get(x['t'])
        if rate is None:
            pending.append(x)
            continue
        if not -.005<=rate<=.005:
            raise ValueError('invalid funding')
        a=s['books'][x['name']]
        value=x['units']/LOT*x['proxy']*rate
        a['funding']+=value
        a['perp_balance']+=value
        paid.append(dict(x,rate=rate,usd=value))
    s['obligations']=pending
    return paid


def blocked(s):
    return ('Operator halt' if s.get('operator') else
            'Missing funding' if s['obligations'] else None)


def mismatch(a,t):
    if a['long']==a['short']:
        a['orphan_since']=None
        return False
    a['halt']=a['halt'] or 'Leg mismatch'
    a['orphan_since']=a['orphan_since'] or t
    a['reason']='Unhedged inventory, exit pending'
    return True


def prepare(s,e):
    """Commit spot fills before obtaining the next quote. No future book is an input."""
    if s.get('stage'):
        raise ValueError('prior stage still pending')
    t,pnt,spot,perp=e['t'],e['point'],e['spot'],e['perp']
    if s['last'] and s['last']>=t:
        raise ValueError('non-monotone observation')
    observe_book(s,spot,SPOT,t)
    observe_book(s,perp,PERP,t)
    if not -500<=spot['t']-perp['t']<=5000 or spot['t']//HOUR!=t//HOUR:
        raise ValueError('unreliable hedge pair timing')
    sm,pm=mid(spot),mid(perp)
    old_pending=bool(s['obligations'])
    flows=settle(s,t,dict(e['rates']),sm)
    veto=blocked(s) or e['veto']
    if pnt['asof']!=(t-BAR)//DAY*DAY:
        veto=veto or 'Expired forecast'
    actions,logs={},{}
    for name,a in sorted(s['books'].items()):
        entries=logs[name]=[]
        held=bool(a['long'] or a['short'])
        if a['daily_stop'] and held:
            a['exit_due']=True
        core.view(a,sm,pm,t)
        if veto:
            a['halt']=a['halt'] or veto
        # If yesterday's exit did not complete, a reset of daily_stop cannot erase it.
        if a['daily_stop'] and held:
            a['exit_due']=True
        interrupted=mismatch(a,t)
        active,reason=decide(name,pnt,held)
        target=a['long']
        if pnt['id']!=a['decision']:
            target=floor(min(1700.,a['equity']*.17)/max(sm,pm)*LOT) if active else 0
            if held and active and abs(target-a['long'])*max(sm,pm)/LOT<.04*a['equity']:
                target=a['long']
        if a['gross']>min(4000,.4*a['equity']):
            target=min(target,max(0,floor(.16*a['equity']/max(sm,pm)*LOT)))
            reason='Exposure buffer'
        if a['halt'] or a['daily_stop'] or a.get('exit_due'):
            target=0
            reason=a['halt'] or 'Loss stop pending'
        if e.get('engine',ENGINE)==ENGINE and held and target>a['long'] and not decide(name,pnt,False)[0]:
            target=a['long']
            reason='Increase failed entry checks'
        change=target-a['long']
        short_change=0
        if interrupted:
            # Never add missing exposure on restart. Rescue the surplus first.
            reason='Residual risk exit'
        elif change>0:
            if (t%HOUR>=HOUR-15000 or abs(sm/pm-1)>.005 or change*min(sm,pm)/LOT<12
                or a['spot_cash']-change*sm/LOT*1.002<250 or a['collateral']<target/LOT*pm*1.25
                or min(capacity(spot,True,sm),capacity(perp,False,pm))<change):
                reason='Opening conditions not met'
            else:
                core.execute(a,'long',change,price(spot,change/LOT,sm),spot['t'],entries)
                short_change=change
        elif change<0:
            # Preflight both original books. Never reduce the short when selling
            # the corresponding spot inventory failed.
            room=min(capacity(spot,False,sm),capacity(perp,True,pm))
            size=min(-change,room)
            if e.get('engine',ENGINE)==ENGINE:
                size=spot_reduction(a['long'],-change,room,sm)
                if size>-change:
                    target=a['long']-size
            if size:
                core.execute(a,'long',-size,price(spot,-size/LOT,sm),spot['t'],entries)
                short_change=-size
            else:
                reason='Waiting for exit depth'
        core.view(a,sm,pm,t)
        if a['long']!=a['short']:
            a['orphan_since']=a['orphan_since'] or spot['t']
        a['reason']=reason
        actions[name]=dict(was_open=held,goal=target,change=short_change)
    s['stage']=dict(t=t,spot_time=spot['t'],spot=sm,perp=pm,actions=actions,
                    credit=not (veto or old_pending or s['error']),veto=veto)
    s.update(point=pnt,stop=veto)
    return dict(fills=logs,settlement=flows)


def complete(s,e):
    phase=s['stage']
    t,b=e['t'],e['perp']
    observe_book(s,b,PERP,t)
    if (not 500<=b['t']-phase['spot_time']<=10000 or b['t']<=phase['t'] or
            t//HOUR*HOUR!=s['hour'] or b['t']//HOUR*HOUR!=s['hour'] or t<phase['t']):
        raise ValueError('expired second leg')
    stop=blocked(s) or e['veto'] or phase['veto']
    logs={}
    pm=mid(b)
    for name,a in sorted(s['books'].items()):
        entries=logs[name]=[]
        intent=phase['actions'][name]
        change=intent['change']
        if stop:
            a['halt']=a['halt'] or stop
        core.view(a,phase['spot'],pm,t)
        if change>0 and not (a['halt'] or a['daily_stop']):
            px=price(b,-change/LOT,phase['perp'])
            gross=(a['short']+change)*pm/LOT+a['long']*phase['spot']/LOT
            if (px is not None and gross<min(.48*a['equity'],4500) and
                a['collateral']>(a['short']+change)*pm/LOT*1.2 and px*change/LOT<=2400):
                core.execute(a,'short',change,px,b['t'],entries)
        if change<0:
            size=min(-change,capacity(b,True,pm),a['short'])
            if size:
                core.execute(a,'short',-size,price(b,size/LOT,pm),b['t'],entries)
        core.view(a,phase['spot'],pm,t)
        if a['daily_stop'] and (a['long'] or a['short']):
            a['exit_due']=True
        if not mismatch(a,t):
            if a['long']==intent['goal']:
                a['decision']=s['point']['id']
            if not a['long']:
                a['exit_due']=False
                if intent['was_open']:
                    a['episodes']+=1
    prev=s['last']
    if not prev:
        s['started']=t
    elif t-prev>180000:
        s['gaps']+=1
    elif phase['credit'] and not stop and not s['books'][core.strategy.MODEL]['halt']:
        s['covered']+=t-prev
    s.update(last=t,error=None,stop=stop,stage=None)
    return dict(fills=logs)


def interrupted(s,e):
    phase=s.get('stage')
    if not phase:
        raise ValueError('no stage to interrupt')
    for name,a in s['books'].items():
        if mismatch(a,e['t']):
            a['reason']='Interrupted hedge, exit pending'
    s.update(stage=None,error=e['reason'])
    return {}


def rescue(s,e):
    """Close only unpaired inventory, using a single fresh book and no opposite trade."""
    t,b=e['t'],e['book']
    asset=b['asset']
    if asset not in (SPOT,PERP) or s.get('stage'):
        raise ValueError('invalid rescue state')
    observe_book(s,b,asset,t)
    if asset==PERP:
        if b['t']//HOUR!=t//HOUR:
            raise ValueError('ambiguous rescue funding boundary')
        # A spot outage cannot prevent an exit. Save every outstanding
        # pre-close quantity in the same transaction as the short reduction.
        accrue(s,t)
    leg='long' if asset==SPOT else 'short'
    logs={}
    px=mid(b)
    for name,a in s['books'].items():
        excess=(a['long']-a['short'])*(1 if leg=='long' else -1)
        if excess<=0:
            continue
        if not a['halt']:
            raise ValueError('orphan must be stopped first')
        entries=logs[name]=[]
        n=min(excess,capacity(b,asset==PERP,px))
        if asset==SPOT and e.get('engine',ENGINE)==ENGINE:
            n=spot_reduction(excess,excess,n,px)
        if n:
            quote=price(b,(-n if asset==SPOT else n)/LOT,px)
            core.execute(a,leg,-n,quote,b['t'],entries)
            if a['long']==a['short']==0:
                a['episodes']+=1
            # Rescue marks the affected instrument only. Keep the prior mark
            # on its counterpart until a synchronized pair becomes available.
            core.view(a,px if asset==SPOT else e['spot'],px if asset==PERP else e['perp'],t)
        if not mismatch(a,t):
            a['reason']='Residual eliminated, stop latched'
    return dict(fills=logs)


ACTIONS={'prepare':prepare,'complete':complete,'interrupted':interrupted,'rescue':rescue}


def process(s,event):
    """Replay the same transition for a new observation or a saved record."""
    if event.get('engine') not in (PREVIOUS,ENGINE):
        raise ValueError('unrecognized execution version')
    res=ACTIONS[event['phase']](s,event)
    if event['phase']=='prepare':
        s['reference']=[s['stage']['spot'],s['stage']['perp']]
    if event['phase']=='complete':
        s['reference'][1]=mid(event['perp'])
    return dict(event,result=res)


def _stop_marker(kind):
    """Only an absent marker or an ordinary file containing exactly 'clear' permits risk."""
    path=core.continuity.paths(kind)[0].parent/'operator-stop'
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        if path.is_symlink() or not path.is_file():
            return True
        with path.open('rb') as stream:
            return stream.read(6)!=b'clear'
    except OSError:
        return True


def commit(db,phase,**fields):
    with db:
        db.execute('BEGIN IMMEDIATE')
        state,prev=core.last(db)
        event=dict(engine=ENGINE,phase=phase,**fields)
        logged=process(state,event)
        # A stop marker may have arrived during either public quote request.
        # Re-evaluate from the unchanged checkpoint and persist the veto input
        # so replay remains deterministic even on another machine.
        marker=None
        if (phase in ('prepare','complete') and core.continuity.managed(db,'hedge')
                and not state.get('operator')):
            if _stop_marker('hedge'):
                marker='Operator stop marker'
            elif _stop_marker('primary'):
                marker='Primary stop marker'
        if marker:
            state,prev=core.last(db)
            event['veto']=marker
            logged=process(state,event)
        core.append(db,prev,state,logged)
    core.continuity.after_commit(db,'hedge')
    return state


class QuoteTimeout(RuntimeError):
    pass


@contextmanager
def limit(seconds):
    """The observer is a single-thread, one-shot macOS job. Abort stuck public reads."""
    def deadline(*_):
        raise QuoteTimeout('public quote deadline')
    old=signal.signal(signal.SIGALRM,deadline)
    try:
        signal.setitimer(signal.ITIMER_REAL,seconds)
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,old)


def recover(db):
    state,_=core.last(db)
    if state.get('stage'):
        state=commit(db,'interrupted',t=now(),reason='Interrupted sequence')
    if 'reference' not in state:
        return
    sm,pm=state['reference']
    # Each request is independent. A missing opposite book cannot block an exit.
    failures=[]
    for asset,direction in ((SPOT,1),(PERP,-1)):
        if not any((a['long']-a['short'])*direction>0 for a in state['books'].values()):
            continue
        try:
            with limit(6):
                b=read(asset)
            state=commit(db,'rescue',t=now(),book=b,spot=sm,perp=pm)
        except Exception as exc:
            failures.append(type(exc).__name__)
    if failures:
        raise QuoteTimeout('residual inventory pending | '+','.join(failures))


def tick(db,directory,forced=None):
    recover(db)
    original,_=core.last(db)
    t=now()
    point=original.get('point')
    degraded=None
    if not point or point['asof']!=(t-BAR)//DAY*DAY:
        try:
            with limit(15):
                point=core.forecast(directory,t)
        except Exception:
            if not point:
                raise
            degraded='Forecast unavailable'
    hour=t//HOUR*HOUR
    first=min([x['t'] for x in original['obligations']]+[(original['hour'] or hour)+HOUR])
    rates={}
    if first<=hour:
        try:
            with limit(8):
                rates={r['t']:r['rate'] for r in core.market.funding(PERP,first,hour+HOUR)}
        except Exception:
            degraded='Funding unavailable'
    with limit(9):
        initial=read(PERP)
        spot=read(SPOT)
    veto=forced or core.primary_veto(now()) or degraded
    t=now()
    if t//HOUR*HOUR!=hour:
        raise ValueError('hour changed before preflight')
    commit(db,'prepare',point=point,spot=spot,perp=initial,
           rates=sorted(rates.items()),t=t,veto=veto)
    try:
        time.sleep(2.)
        with limit(7):
            later=read(PERP)
        veto=forced or core.primary_veto(now())
        commit(db,'complete',perp=later,t=now(),veto=veto)
    except Exception as exc:
        state,_=core.last(db)
        if state.get('stage'):
            commit(db,'interrupted',t=now(),reason='Missing second observation | '+type(exc).__name__)
        recover(db)
        raise
    recover(db)
