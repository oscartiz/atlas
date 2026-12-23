"""Read-only contribution of every primary paper position from opening fill to flat."""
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
from decimal import DecimalException,localcontext
import json
import sqlite3

from history import STATE,HOUR,COINS,canonical,digest
import journal
from paper_audit import dec,check,same,ZERO,QTY_TOL
from risk import INITIAL


def flows(db,state):
    """Replay late payments at their scheduled hour before any same-hour fills."""
    name=(state.get('model') or {}).get('name')
    end=state['last_ok']
    series=[]
    sql="""SELECT id,t,kind,coin,message,body,prev,hash FROM ledger
           WHERE kind IN ('fill','funding') ORDER BY id"""
    for i,t,kind,c,msg,raw,prev,h in db.execute(sql):
        check(c in COINS and type(t) is int and state['started']<=t<=end
              and digest([prev,t,kind,c,msg,raw])==h,'invalid position event')
        x=json.loads(raw)
        if kind=='funding':
            hour=x['h']
            check(x['name']==name and type(hour) is int and hour%HOUR==0 and hour<=t,
                  'invalid payment boundary')
            series.append((hour,0,i,c,kind,x))
        else:
            check(x['coin']==c,'fill instrument')
            series.append((t,1,i,c,kind,x))
    for i,x in enumerate(state.get('obligations',[])):
        if x['name']!=name:
            continue
        h=x['h']
        check(type(h) is int and h%HOUR==0 and h<=end and x['coin'] in COINS,
              'invalid unsettled hour')
        series.append((h,0,-i-1,x['coin'],'pending',x))
    return sorted(series)


def finish(row,price,end,closed):
    check(row.pop('next_hour')>end,'missing hourly settlement')
    gross=row.pop('reference_cash')+row['qty']*price
    known=gross-row['fees']-row['slippage']+row['funding']
    row.update(price_pnl=gross,known_net=known,net=None if row['pending'] else known,
               closed=end if closed else None)
    return row


def reconstruct(db,state):
    current={}
    closed=[]
    account=state['a']
    for t,_,_,c,k,x in flows(db,state):
        q=dec(x['qty'])
        check(q!=0,'zero position event')
        if k!='fill':
            check(c in current and t==current[c]['next_hour'],'funding outside held interval')
            row=current[c]
            same(q,row['qty'],'settlement quantity',QTY_TOL)
            row['next_hour']+=HOUR
            if k=='pending':
                row['pending']+=1
            else:
                oracle,rate=dec(x['oracle']),dec(x['rate'])
                check(oracle>0 and abs(rate)<=dec(.005),'invalid funding source')
                same(x['usd'],-q*rate*oracle,'funding cash flow')
                row['funding']+=dec(x['usd'])
                row['settlements']+=1
            continue
        if c not in current:
            current[c]=dict(coin=c,side='long' if q>0 else 'short',opened=t,
                            opening_model=x.get('model'),opening_ref=x.get('ref'),
                            qty=ZERO,reference_cash=ZERO,fees=ZERO,slippage=ZERO,funding=ZERO,
                            fills=0,settlements=0,pending=0,next_hour=(t//HOUR+1)*HOUR)
        row=current[c]
        px,ref,fee=dec(x['px']),dec(x['reference']),dec(x['fee'])
        check(min(px,ref)>0 and fee>=0 and row['next_hour']>t,'invalid fill or missing payment')
        slip=q*(px-ref)
        same(x['slippage'],slip,'execution cost')
        same(x['fee'],abs(q*px)*dec(.00045),'execution fee')
        old=row['qty']
        row['qty']+=q
        row['reference_cash']-=q*ref
        row['fees']+=fee
        row['slippage']+=slip
        row['fills']+=1
        if abs(row['qty'])<=QTY_TOL:
            row['qty']=ZERO
            closed.append(finish(current.pop(c),ZERO,t,True))
        else:
            check(old*row['qty']>=0,'reversal without closing fill')
    marks={x['coin']:dec(x['mark']) for x in state['markets']}
    active=[]
    unrealized=ZERO
    for c in COINS:
        pos=account['pos'][c]
        same(pos['qty'],current[c]['qty'] if c in current else ZERO,'ending position',QTY_TOL)
        if c in current:
            check(marks[c]>0,'missing or invalid mark')
            unrealized+=dec(pos['qty'])*(marks[c]-dec(pos['entry']))
            active.append(finish(current[c],marks[c],state['last_ok'],False))
    rows=active+closed
    for key in ('fees','funding','slippage'):
        same(account[key],sum((x[key] for x in rows),ZERO),key)
    known=sum((x['known_net'] for x in rows),ZERO)
    same(known,dec(account['cash'])+unrealized-dec(INITIAL),'marked net profit')
    same(known,dec(account['realized'])+unrealized+dec(account['funding'])-dec(account['fees']),
         'realized cash flow')
    pending=sum(x['pending'] for x in rows)

    def public(row):
        return {k:float(v) if isinstance(v,type(ZERO)) else v for k,v in row.items()}

    return dict(asof=state['last_ok'],head=journal.head(db),paper_only=True,
                open=[public(x) for x in active],closed=[public(x) for x in reversed(closed)],
                closed_count=len(closed),open_count=len(active),pending=pending,
                open_known_net=float(sum((x['known_net'] for x in active),ZERO)),
                closed_known_net=float(sum((x['known_net'] for x in closed),ZERO)),
                known_net=float(known),net=None if pending else float(known))


def report(db,state):
    """The caller supplies the checkpoint from the same read transaction."""
    try:
        with localcontext() as ctx:
            ctx.prec=48
            return reconstruct(db,state)
    except (IndexError,KeyError,TypeError,AttributeError,DecimalException,OverflowError) as exc:
        raise ValueError('invalid paper position evidence') from exc


def screen(db,state):
    try:
        result=report(db,state)
        result['closed']=result['closed'][:20]
        return dict(ok=True,**result)
    except (ValueError,sqlite3.Error):
        return dict(ok=False,paper_only=True)


def audited(path):
    import continuity
    import paper_audit
    with closing(continuity.existing(path)) as source,closing(sqlite3.connect('')) as snapshot:
        source.backup(snapshot,pages=256,sleep=.05)
        verified=journal.verify(snapshot)
        audited=paper_audit.audit(snapshot)
        result=report(snapshot,journal.read(snapshot))
        check(result['head']==verified['hash']==audited['head'],'position snapshot changed')
        return result


if __name__=='__main__':
    print(canonical(audited(STATE/'paper.sqlite3')))
