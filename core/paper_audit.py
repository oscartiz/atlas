"""Read-only, independent order and cash-flow audit for the BTC/ETH paper ledger."""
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
from decimal import Decimal as D, DecimalException, localcontext
import json
import sqlite3

from history import STATE, COINS, HOUR, DAY, BAR, digest
import journal

ZERO=D(0)
PRICE_TOL=D('0.000001')
QTY_TOL=D('0.0000000001')
FEE=D('.00045')
IMPACT=D('.00010')
COLLAR=D('.0012')
STEP={'BTC':D('.00001'),'ETH':D('.0001')}
ACTIONS={'decision','model','funding','order','fill','cancel','reject'}


def check(test,msg):
    if not test:
        raise ValueError(msg)


def dec(v):
    check(type(v) in (int,float,D),'invalid numeric value')
    x=D(str(v))
    check(x.is_finite(),'nonfinite numeric value')
    return x


def same(value,want,label,epsilon=PRICE_TOL):
    check(abs(dec(value)-dec(want))<=epsilon,f'{label} mismatch')


def depth(order,features,coin):
    """Walk the archived side from best to worst. Fees are charged separately."""
    qty=dec(order['qty'])
    side=1 if qty>0 else -1
    mid=dec(features['mid'])
    spread=dec(features['spread_bps'])
    levels=order['levels']
    check(mid>0 and spread>0 and levels,'invalid market')
    same(levels[0][0],mid*(1+side*spread/20000),'book touch')
    size=value=ZERO
    previous=None
    for price,units in levels:
        p,u=dec(price),dec(units)
        check(min(p,u)>0 and (previous is None or side*(p-previous)>0),'invalid depth')
        previous=p
        px=p*(1+side*IMPACT)
        if side*(px/mid-1)>COLLAR:
            continue
        take=min(abs(qty)-size,u,max(ZERO,D(2400)-value)/px)
        size+=take
        value+=take*px
    if size<=0:
        return ZERO,None
    # Only whole exchange lots execute. The original sweep uses the VWAP
    # of the affordable quantity before truncating the last fractional lot.
    lots=((size+QTY_TOL)//STEP[coin])*STEP[coin]
    return side*lots,value/size


class Account:
    def __init__(self):
        self.pos={c:ZERO for c in COINS}
        self.cash=D(10000)
        self.fees=self.funding=self.slippage=ZERO
        self.peak=self.open=self.equity=D(10000)
        self.day=None
        self.daily=self.halted=False
        self.model=None

    def mark(self,prices,t):
        if self.day!=t//DAY:
            self.open=max(D('.01'),self.equity)
            self.day=t//DAY
            self.daily=False
        self.equity=self.cash+sum(self.pos[c]*prices[c] for c in COINS)
        self.peak=max(self.peak,self.equity)
        self.daily|=self.equity<=self.open*D('.98')
        self.halted|=self.equity<=self.peak*D('.92')
        return sum(abs(self.pos[c])*prices[c] for c in COINS)

    def fill(self,coin,f,d,order,market,prices,t,blocked):
        qty,px,mid=dec(f['qty']),dec(f['px']),dec(market['mid'])
        expected,vwap=depth(order,market,coin)
        check(qty and expected and f['coin']==coin,'empty or wrong fill')
        same(qty,expected,'executable quantity',QTY_TOL)
        same(px,vwap,'depth weighted price')
        same(f['reference'],mid,'fill reference')
        check(abs(qty*px)<=2400+PRICE_TOL,'oversized order')
        old=self.pos[coin]
        increasing=old*qty>=0
        if increasing:
            check(not (self.halted or self.daily or blocked or d['guard'] or market['block']),
                  'entry while blocked')
            target=dec(d['allowed_target'])
            check(target*qty>0 and dec(d['want'])*qty>0 and
                  dec(self.model['legs'][coin]['fraction'])*qty>0,'entry direction')
            check(abs((old+qty)*prices[coin])<=abs(target)+PRICE_TOL,'fill beyond target')
        else:
            check(abs(qty)<=abs(old)+QTY_TOL,'position reversal')
        fee=abs(qty*px)*FEE
        slip=qty*(px-mid)
        same(f['fee'],fee,'fee')
        same(f['slippage'],slip,'slippage')
        self.fees+=fee
        self.slippage+=slip
        # Synthetic inventory with a financing leg. No reliance on realized
        # P&L or average entry prices supplied by the original implementation.
        self.cash-=qty*px+fee
        self.pos[coin]=old+qty
        if abs(self.pos[coin])<QTY_TOL:
            self.pos[coin]=ZERO
        gross=self.mark(prices,t)
        if increasing:
            check(gross<=min(D(4600),self.equity/2)+PRICE_TOL and
                  abs(self.pos[coin])*prices[coin]<=self.equity/4+PRICE_TOL,
                  'post-fill exposure limit')


class Audit:
    def __init__(self,s):
        self.primary=s['model']['name'] if s['model'] else None
        self.accounts={}
        self.hour=None
        self.last=None
        self.due={}
        self.rates={}
        self.refs=set()
        self.operator=False
        self.stopped_mark=False
        self.stats=dict(marks=0,orders=0,fills=0,cancels=0,rejects=0,funding=0)
        self.lag=0

    def accrue(self,t,markets):
        boundary=t//HOUR*HOUR
        if self.hour is not None:
            for hour in range(self.hour+HOUR,boundary+1,HOUR):
                for name,a in self.accounts.items():
                    for coin,qty in a.pos.items():
                        if qty:
                            self.due[name,coin,hour]=(qty,dec(markets[coin]['oracle']),t)
        self.hour=boundary

    def match(self,name,c,p,remove):
        k=(name,c,p['h'])
        check(k in self.due,'missing or duplicate hourly funding obligation')
        qty,oracle,observed=self.due[k]
        check(p['coin']==c and p['name']==name,'funding identity')
        check(p['h']<=p['oracle_time'] and -2000<=observed-p['oracle_time']<=30000,
              'funding oracle time')
        same(p['qty'],qty,'funding boundary position',QTY_TOL)
        same(p['oracle'],oracle,'funding oracle')
        if remove:
            del self.due[k]
        return qty,oracle

    def settle(self,name,c,p,t):
        qty,oracle=self.match(name,c,p,True)
        rate=dec(p['rate'])
        check(abs(rate)<=D('.005') and self.rates.setdefault((c,p['h']),rate)==rate,
              'funding rate disagreement')
        paid=-qty*oracle*rate
        same(p['usd'],paid,'funding payment')
        self.accounts[name].funding+=paid
        self.accounts[name].cash+=paid
        self.lag=max(self.lag,t-p['h'])
        self.stats['funding']+=1

    def cycle(self,rows):
        actions=[]
        marks=[]
        for t,k,c,msg,p in rows:
            if k=='control':
                if msg.startswith('Halt latched'):
                    self.operator=True
                    self.stopped_mark=False
                if msg.startswith('Manual halt released'):
                    check(self.operator and self.stopped_mark and not self.due and
                          not self.accounts[self.primary].halted and not self.accounts[self.primary].daily and
                          all(not any(a.pos.values()) for a in self.accounts.values()),
                          'unsafe operator release')
                    self.operator=False
            if k=='error':
                self.stopped_mark=False
            if k=='mark':
                marks.append((t,p))
            elif k in ACTIONS:
                actions.append((t,self.primary,k,c,p))
            elif k.startswith('shadow.'):
                check(p['name']!=self.primary and k[7:] in ACTIONS,'invalid shadow action')
                actions.append((t,p['name'],k[7:],c,p['data']))
        if not marks and not actions:
            return
        check(len(marks)==1 and rows[-1][1]=='mark','missing or duplicate mark')
        t,m=marks[0]
        check(self.last is None or t>self.last,'non-monotone paper time')
        self.last=t
        self.stats['marks']+=1
        markets=m['markets']
        prices={c:dec(markets[c]['mark']) for c in COINS}
        check(min(prices.values())>0,'nonpositive mark')
        self.accrue(t,markets)
        returns=m.get('shadow_net') or m.get('shadow_equity')
        check(self.primary in returns and self.accounts.keys()<=returns.keys(),'missing paper account')
        for name in returns:
            self.accounts.setdefault(name,Account())
        trading=False
        start=0
        for stamp,name,k,c,p in actions:
            check(stamp==t and name in self.accounts,'unmatched paper action')
            if k=='funding':
                check(not trading,'late funding after decision')
                self.settle(name,c,p,t)
                start+=1
            else:
                trading=True
        if 'unsettled' in m:
            check(m['unsettled']==bool(self.due),'pending funding flag')
        for a in self.accounts.values():
            a.mark(prices,t)
        blocked=self.operator or bool(self.due) or bool(m.get('degraded'))
        decisions={}
        seen=set()
        opened={}
        for _,name,k,c,p in actions[start:]:
            a=self.accounts[name]
            if k=='model':
                check(p['name']==name and p['asof']==(t-BAR)//DAY*DAY,'wrong model identity or cutoff')
                a.model=p
                continue
            check(c in COINS and a.model is not None,'unknown coin or model')
            key=name,c
            if k=='decision':
                check(key not in seen and p['features']==markets[c] and p['model']==a.model['id'],
                      'decision, market or model mismatch')
                seen.add(key)
                same(p['confidence'],a.model['legs'][c]['confidence'],'decision confidence')
                if dec(p['qty']):
                    decisions[key]=p
                continue
            check(key in decisions,'order without matching decision')
            d=decisions[key]
            if k=='order':
                ref=p['ref']
                check(key not in opened and ref not in self.refs and
                      ref==digest([name,t,c,p['qty']])[:24] and p['model']==d['model'],
                      'duplicate or invalid order identity')
                same(p['qty'],d['qty'],'order request',QTY_TOL)
                self.refs.add(ref)
                opened[key]=(p,ZERO)
                self.stats['orders']+=1
                continue
            check(key in opened,'unmatched execution')
            order,filled=opened[key]
            check(p['ref']==order['ref'],'wrong execution reference')
            if k=='fill':
                check(not filled and p['model']==order['model'],'duplicate fill or wrong model')
                a.fill(c,p,d,order,markets[c],prices,t,blocked or self.accounts[self.primary].halted)
                self.stats['fills']+=1
                filled=dec(p['qty'])
                if abs(filled-dec(order['qty']))>QTY_TOL:
                    opened[key]=(order,filled)
                    continue
            elif k=='cancel':
                if filled:
                    same(p['residual'],dec(order['qty'])-filled,'canceled quantity',QTY_TOL)
                else:
                    check(not depth(order,markets[c],c)[0] and 'residual' not in p,
                          'unexplained no-fill cancellation')
                self.stats['cancels']+=1
            else:
                check(k=='reject' and not filled,'invalid terminal event')
                self.stats['rejects']+=1
            del opened[key]
            del decisions[key]
        check(not opened and not decisions,'missing IOC disposition')
        for name,a in self.accounts.items():
            check(a.model and a.model['asof']==(t-BAR)//DAY*DAY,'missing or expired model')
            a.mark(prices,t)
            same(a.equity,(1+dec(returns[name]))*10000,'marked equity')
        primary=self.accounts[self.primary]
        self.stopped_mark=bool(self.operator and self.primary in m.get('halted',[])
                               and not m.get('degraded') and not self.due)
        check(primary.model['id']==m['model'],'primary model mismatch')
        same(m['stats']['equity'],primary.equity,'primary equity')

    def finish(self,s,head):
        actual={self.primary:s['a'],**{n:x['a'] for n,x in s.get('shadows',{}).items()}}
        check(self.last and self.last==s['last_ok'] and self.hour==s['funding_at']
              and self.accounts.keys()==actual.keys(),'unverified or empty checkpoint')
        pending=len(self.due)
        for p in s['obligations']:
            self.match(p['name'],p['coin'],p,True)
        check(not self.due,'unexplained funding obligation')
        rows=[]
        for name,a in sorted(self.accounts.items()):
            account=actual[name]
            for c in COINS:
                same(account['pos'][c]['qty'],a.pos[c],'closing inventory',QTY_TOL)
            for field in ('fees','slippage','funding'):
                same(account[field],getattr(a,field),field)
            rows.append(dict(name=name,net_usd=float(a.equity-10000),fees=float(a.fees),
                             funding=float(a.funding),execution_cost=float(a.slippage)))
        return dict(**self.stats,head=head,t=self.last,accounts=len(rows),pending=pending,
                    max_funding_delay_ms=self.lag,rows=rows)


def audit(db,*,include_risk=False,observer=None):
    """One consistent read snapshot. No writes or worker/model calls."""
    check(not db.in_transaction,'audit needs an idle connection')
    try:
        with db,localcontext() as ctx:
            ctx.prec=40
            db.execute('BEGIN')
            state=journal.read(db)
            audit_state=Audit(state)
            previous='0'*64
            batch=[]
            for t,k,c,msg,raw,prev,h in db.execute(
                    'SELECT t,kind,coin,message,body,prev,hash FROM ledger ORDER BY id'):
                check(previous==prev and digest([prev,t,k,c,msg,raw])==h,'broken ledger chain')
                previous=h
                if k=='commit':
                    audit_state.cycle(batch)
                    if observer is not None:
                        observer(batch,audit_state)
                    batch=[]
                else:
                    batch.append((t,k,c,msg,json.loads(raw)))
            check(not batch,'incomplete transaction')
            result=audit_state.finish(state,previous)
            if include_risk:
                main=audit_state.accounts[audit_state.primary]
                result.update(drawdown=main.halted,daily=main.daily,
                              stopped_mark=audit_state.stopped_mark)
            return result
    except (KeyError,TypeError,DecimalException,IndexError,OverflowError,AttributeError) as exc:
        raise ValueError(f'invalid execution evidence ({type(exc).__name__})') from exc


if __name__=='__main__':
    with closing(sqlite3.connect((STATE/'paper.sqlite3').as_uri()+'?mode=ro',uri=True)) as source:
        print(json.dumps(audit(source),indent=2,allow_nan=False))
