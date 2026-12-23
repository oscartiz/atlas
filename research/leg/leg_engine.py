"""A per-episode exit rule for costed, weekly spread research. No venue client."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal as D, localcontext, ROUND_HALF_EVEN
from math import fsum,sqrt
from statistics import fmean,stdev

from history import DAY,HOUR
from residual_engine import book
from residual_model import check
from spread_engine import INTERVAL,BUDGET

LOSS_USD=D('50')
UNIT=D('.00000001')
REST=7*DAY


def amount(value):
    check(type(value) in (int,float),'invalid cash flow')
    v=D(str(value))
    check(v.is_finite(),'nonfinite observation')
    return v


class EpisodeLimit:
    """Track actual executions and funding across days and same-side resizing."""
    def __init__(self,exit_delay=0):
        check(type(exit_delay) is int and exit_delay in (0,1),'invalid protective delay')
        self.delay=exit_delay*INTERVAL
        self.balances={}
        self.blocked_until=0
        self.due=None
        self.triggers=0

    def consume(self,events):
        with localcontext() as ctx:
            ctx.prec=48
            for x in events:
                kind=x['kind']
                if kind not in ('fill','funding'):
                    continue
                c=x['coin']
                size,cash=self.balances.get(c,(D(0),D(0)))
                qty=amount(x['qty'])
                if kind=='funding':
                    check(size!=0 and qty==size,'funding does not match inventory')
                    cash+=amount(x['usd'])
                else:
                    px,fee=amount(x['px']),amount(x['fee'])
                    check(qty!=0 and px>0 and fee>=0 and size*(size+qty)>=0,
                          'invalid fill or unsplit reversal')
                    size+=qty
                    cash-=qty*px+fee
                if size:
                    self.balances[c]=size,cash
                else:
                    self.balances.pop(c)
            if not self.balances:
                self.due=None

    def close(self,t,prices):
        """Only a completed candle can issue a new portfolio exit."""
        if self.due is not None:
            return None
        losses={}
        with localcontext() as ctx:
            ctx.prec=48
            for c,(size,cash) in self.balances.items():
                price=amount(prices[c])
                check(price>0,'nonpositive mark')
                net=(cash+size*price).quantize(UNIT,rounding=ROUND_HALF_EVEN)
                if net<=-LOSS_USD:
                    losses[c]=float(net)
        if not losses:
            return None
        self.due=t+self.delay
        self.blocked_until=t+REST
        self.triggers+=1
        return dict(reason='Position loss',losses=losses,exit_due=self.due,blocked_until=self.blocked_until)

    def blocks(self,t):
        return self.due is not None or t<self.blocked_until


def simulate(data,signals,name,precision,first,stress=1,delay=0,exit_delay=0):
    """Original eight-hour calendar with one additional protective rule."""
    start=data['BTC'][0]['t']
    end=len(data['BTC'])//3
    check(set(data)==set(precision) and all(len(b)==end*3 for b in data.values())
          and 0<=first<end and delay in (0,1),'invalid replay')
    engine,a=book(precision,start,stress)
    engine.GROSS=BUDGET
    engine.BAR=INTERVAL
    guard=EpisodeLimit(exit_delay)
    cursor=0
    curve=[dict(t=start+first*DAY,equity=a.equity)]
    gross=[]
    daily=[]
    for i in range(first*3,end*3):
        day,slot=divmod(i,3)
        t=start+i*INTERVAL
        rows={c:data[c][i] for c in precision}
        check(all(b['t']==t and len(b['rates'])==8 for b in rows.values()),'invalid candle clock')
        if not slot:
            a.day()
        op={c:b['o'] for c,b in rows.items()}
        a.mark(t,op)
        if a.exit or (guard.due is not None and t>=guard.due):
            a.flatten(t,op,'Risk exit')
            a.daily=True
            a.forced+=1
            guard.consume(a.trace[cursor:])
            cursor=len(a.trace)
        if (day-first)%7==0 and slot==1+delay:
            point=signals[day]
            check(point['asof']+(delay+1)*INTERVAL==t and point['last_label']<=point['asof'],
                  'invalid decision clock')
            weights=point['policies'][name]
            veto=a.daily or a.exit or a.halt or guard.blocks(t)
            a.event(t,'signal',id=point['id'],name=name,veto=veto,weights=weights)
            if not veto:
                a.rebalance(t,op,weights)
        gross.append(fsum(abs(a.qty(c))*op[c] for c in precision))
        for h in (0,4):
            a.accrue(t+h*HOUR,{c:dict(c=b['c'],rates=b['rates'][h:h+4]) for c,b in rows.items()})
        a.sensitivity(rows)
        cl={c:b['c'] for c,b in rows.items()}
        a.mark(t+INTERVAL,cl)
        guard.consume(a.trace[cursor:])
        cursor=len(a.trace)
        if i==end*3-1:
            a.flatten(t+INTERVAL,cl,'Terminal liquidation')
            guard.consume(a.trace[cursor:])
            check(not any(a.lots.values()) and not guard.balances,'outstanding terminal position')
        else:
            action=guard.close(t+INTERVAL,cl)
            if action:
                a.event(t+INTERVAL,'control',**action)
        if slot==2:
            daily.append(a.equity/curve[-1]['equity']-1)
            curve.append(dict(t=t+INTERVAL,equity=a.equity))
    pnl=a.equity-engine.INITIAL
    vol=stdev(daily) if len(daily)>1 else 0.
    traded={}
    for x in a.trace:
        if x['kind']=='fill':
            key=x['coin'],min((x['t']-start)//INTERVAL,3*end-1)
            traded[key]=traded.get(key,0.)+abs(x['qty'])
    sizes=[(q,data[c][idx]['v']) for (c,idx),q in traded.items()]
    volume=dict(traded_bars=len(sizes),unsupported=sum(q>v+1e-9 for q,v in sizes),
                above_one_percent=sum(q>.01*v for q,v in sizes),
                max_fraction_nonzero=max((q/v for q,v in sizes if v>0),default=0.))
    return dict(name=name,stress=stress,delay=delay,exit_delay=exit_delay,
        loss_exits=guard.triggers,gross_mean_usd=fmean(gross),net=pnl/engine.INITIAL,
        sharpe=fmean(daily)*sqrt(365)/vol if vol else 0.,
        fees=a.fees,funding=a.funding,slippage=a.slippage,turnover=a.turnover,
        price_pnl=pnl+a.fees+a.slippage-a.funding,trades=a.episodes,
        expectancy=pnl/a.episodes if a.episodes else None,drawdown=a.max_drawdown,
        halt=a.halt,forced=a.forced,loss_days=a.loss_days,breaches=a.breaches,
        max_gross=a.max_gross,range_gross=a.range_gross,range_drawdown=a.range_drawdown,
        curve=curve,daily=daily,volume=volume),a.trace
