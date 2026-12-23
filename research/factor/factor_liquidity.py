"""Joint hedge execution diagnostic. Hypothetical fills on public books, no order transport."""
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
from decimal import Decimal as D, ROUND_DOWN
from statistics import median
from math import isfinite
import json
import sys

from history import HOUR, canonical, digest, load, now, save
import ioc_depth
import factor_books as b
import factor_data as d
import factor_model as m
import factor_score as score
from residual_model import check
import residual_search as p


def setup(lots):
    core=b.isolated('basket_ioc')
    core.LOTS=lots
    return core


def plans(core, weights, frame):
    orders,blocked={},{}
    for c,w in sorted(weights.items()):
        observed,error=core.quote(frame,c)
        if error:
            blocked[c]=error
            continue
        levels,mid,_=observed
        dp=core.LOTS[c]
        if (levels[1][0][0]-levels[0][0][0])*10000>mid*5:
            blocked[c]='wide spread'
            continue
        q=(D(str(w))*9950/mid).quantize(D(1).scaleb(-dp),rounding=ROUND_DOWN)
        order=dict(core.request(c,frame,0,q,observed),reduce_only=False)
        if abs(q)*D(order['limit'])<12:
            blocked[c]='below minimum'
            continue
        if any(not ioc_depth.walk(levels,size,ioc_depth.bound(mid,size>0,dp))['full']
               for size in (q,-q)):
            blocked[c]='insufficient depth'
            continue
        orders[c]=order
    if blocked:
        return {},blocked
    return orders,{}


def run_path(weights,beta,frames,lots,pct,*,core=None):
    check(type(pct) is int and pct in b.DEPTHS and len(frames)==b.FRAMES and
          frames[0]['started']//HOUR==frames[-1]['received']//HOUR,'wrong window or depth')
    check(type(beta) in (int,float) and 0<=beta<=2 and weights and weights.keys()<=lots.keys()
          and set(weights)-{'BTC'} and all(type(w) in (int,float) and isfinite(w) and
          (w>0 if c=='BTC' else w<0) for c,w in weights.items()) and
          sum(map(abs,weights.values()))<=.24+1e-12,'invalid allocation')
    if core is None:
        core=setup(lots)
    check(core.LOTS==lots,'mismatched instruments')
    positions=dict.fromkeys(sorted(weights),D(0))
    orders,skipped=[],[]
    pending,blocked=plans(core,weights,frames[0])
    cash=fees=D(0)
    entry='none'
    mismatch=entry_value=peak_residual=None
    for i,next_frame in enumerate(frames[1:]):
        for c,order in sorted(pending.items()):
            check(order['frame']==i and positions[c] is not None and
                  (i==0 and not order['reduce_only'] or i>0 and order['reduce_only'] and
                   D(order['qty'])==-positions[c]),'unauthorized direction')
            receipt=core.resolve(order,next_frame,pct)
            orders.append(receipt)
            if receipt['filled'] is None:
                positions[c]=None
                continue
            q=D(receipt['filled'])
            value=D(receipt['notional'])
            fee=D(receipt['fee'])
            positions[c]+=q
            check(positions[c]>=0 if c=='BTC' else positions[c]<=0,'position reversal')
            cash+=(-value if q>0 else value)-fee
            fees+=fee
        if i==0:
            if None in positions.values():
                entry='unknown'
            else:
                if orders and all(x['result']=='full' for x in orders):
                    entry='full'
                elif any(positions.values()):
                    entry='partial'
                values={x['coin']:D(x['mid'])*D(x['filled']) for x in orders}
                entry_value=sum(map(abs,values.values()),D(0))
                mismatch=values.get('BTC',D(0))+D(str(beta))*sum(
                    (v for k,v in values.items() if k!='BTC'),D(0))
        if i==1:
            peak_residual=None if None in positions.values() else any(positions.values())
        pending={}
        if i+2==len(frames):
            break
        for c,q in positions.items():
            if q is None or not q:
                continue
            observed,problem=core.quote(next_frame,c)
            if problem:
                skipped.append(dict(coin=c,frame=i+1,reason=problem))
            else:
                pending[c]=dict(core.request(c,next_frame,i+1,-q,observed),reduce_only=True)
    flat=all(q==0 for q in positions.values())
    return dict(entry=entry,orders=orders,positions={c:str(q) if q is not None else None
                for c,q in positions.items()},blocked=blocked,skipped=skipped,flat=flat,
                cash=str(cash) if flat else None,fees=str(fees),retry_needed=peak_residual,
                entry_value=str(entry_value) if entry_value is not None else None,
                mismatch=str(mismatch) if mismatch is not None else None)


def summary(rows):
    states=Counter(r['entry'] for r in rows)
    closed=[r for r in rows if r['flat'] and r['entry'] in ('full','partial')]
    filled=[r for r in rows if r['entry'] in ('full','partial')]
    deviations=[abs(float(r['mismatch'])) for r in filled]
    costs=[-10000*float(r['cash'])/float(r['entry_value']) for r in closed]
    def stats(x):
        return dict(n=len(x),median=median(x) if x else None,maximum=max(x,default=None))
    return dict(paths=len(rows),states={k:states[k] for k in ('full','partial','none','unknown')},
                blocked=sum(bool(r['blocked']) for r in rows),triggers=dict(Counter(
                    reason for r in rows for reason in r['blocked'].values())),
                requests=sum(len(r['orders']) for r in rows),
                fills=sum(o['filled'] is not None and D(o['filled'])!=0 for r in rows for o in r['orders']),
                first_exit_residual=sum(r['retry_needed'] is True for r in rows),
                unresolved=sum(not r['flat'] for r in rows),
                unknown=sum(None in r['positions'].values() for r in rows),
                balanced_cost_bps=stats(costs),absolute_mismatch=stats(deviations))


def design():
    return dict(study=score.locked()['id'],quotes=b.observer().registered()['id'],
        code=p.fingerprint(['factor_liquidity.py','factor_cash.py']),
        mismatch='Signed long BTC fill at initial midpoint minus fitted beta times total short fills at initial midpoints. Positive means excess BTC. Includes clipping and discrete lots. Unknown fills have no mismatch estimate.',
        costs='For known positive entries returned to flat only, minus signed cash ending value in basis points of initial gross filled at decision midpoints. Includes fees, walking the book and price changes. Disclose unresolved cases separately.',
        audit='Separate integer or exact rational recomputation of IOC orders and matches. Each historical weekly target is used once per window and treatment, including targets from vetoed or halted accounts. All simulated histories start flat.')


def lock():
    check(not any(f.exists() for f in (b.REPORT,b.ORDERS,d.SCORE,b.LOCK,d.WIRE)),
          'cannot register a retrospective decision')
    spec=design()
    t=now()
    d.write_once(b.LOCK,dict(t=t,spec=spec,id=digest([t,spec])))
    print('Locked',locked()['id'])


def locked():
    r=json.loads(b.LOCK.read_text())
    check(r['spec']==design() and r['id']==digest([r['t'],r['spec']]),'execution design changed')
    return r


def calculate(signals,windows,lots):
    from factor_cash import verify
    core=setup(lots)
    active=[(i,s) for i,s in enumerate(signals) if s['policies'][m.NAME]]
    rows=[]
    totals={}
    for pct in b.DEPTHS:
        subset=[]
        for j,window in enumerate(windows):
            for i,s in active:
                w=s['policies'][m.NAME]
                result=run_path(w,s['beta'],window,lots,pct,core=core)
                check(verify(w,s['beta'],window,lots,pct,result) is True,'cash mismatch')
                subset.append(dict(result,week=i,window=j,depth=pct))
        totals[str(pct)]=summary(subset)
        rows.extend(subset)
    return totals,rows


def run():
    guard=locked()
    tape=b.checked()
    raw,coverage=d.read()
    check(guard['t']<=raw['frozen'],'late registration')
    report=json.loads(d.SCORE.read_text())
    r=report['result']
    check(r['phase'] in ('diagnostic','scored') and report['lock']==guard['spec']['study'] and
          r['source']==digest(raw) and r['coverage']==digest(coverage),'unbound historical result')
    sel=d.selected()['selection']
    panel=score.panel(raw,sel,r['start'])
    calendar,audit=score.calendar(panel)
    signals=list(calendar.values())
    events=load(d.EVENTS)
    check(audit==r['forecast_audit'] and digest(events)==r['decisions'] and
          signals==events['signals'],'changed weekly targets')
    totals,rows=calculate(signals,tape['windows'],sel['lots'])
    count=len(tape['windows'])
    out=dict(lock=guard['id'],tape=digest(tape),decisions=r['decisions'],start=tape['started'],
             end=tape['finished'],windows=count,frames=count*b.FRAMES,results=totals,
             weekly_targets=audit['active'],audit_paths=len(rows),traces=digest(rows),
             missing_frames=sum('failure' in f for w in tape['windows'] for f in w),
             approved_for_trading=False,orders_sent=0,paper_hours=0)
    if b.REPORT.exists():
        check(json.loads(b.REPORT.read_text())==out and load(b.ORDERS)==rows,'changed order audit')
    else:
        if b.ORDERS.exists():
            check(load(b.ORDERS)==rows,'inconsistent partial publication')
        else:
            save(b.ORDERS,rows)
        d.write_once(b.REPORT,out)
    print('Audited',len(rows),'paths')
    return out


if __name__=='__main__':
    if sys.argv[1:]==['lock']:
        lock()
    elif not sys.argv[1:]:
        print(canonical(run()['results']))
    else:
        raise SystemExit('usage: python3 research/factor/factor_liquidity.py [lock]')

