"""Costed weekly allocations with independent risk checks at observed opens and closes."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import copysign,floor,isfinite,sqrt
from statistics import fmean,stdev
from basket_data import ASSETS,PRECISION,START
from basket_model import SLIP,FEE,GROSS
from history import BAR,DAY,HOUR
from risk import INITIAL,LIMITS

UNIT={c:10**PRECISION[c] for c in ASSETS}


class Portfolio:
    def __init__(self,stress):
        if stress not in (1,2):
            raise ValueError('unsupported stress')
        self.stress=stress
        self.lots={c:0 for c in ASSETS}
        self.equity=self.cash=self.opening=self.peak=INITIAL
        self.funding=self.fees=self.slippage=self.turnover=0.
        self.max_drawdown=self.max_gross=self.range_gross=self.range_drawdown=0.
        self.daily=self.halt=self.exit=False
        self.breaches=self.episodes=self.forced=self.loss_days=0
        self.trace=[]

    def qty(self,c):
        return self.lots[c]/UNIT[c]

    def event(self,t,kind,**details):
        self.trace.append(dict(t=t,kind=kind,**details))

    def day(self):
        self.opening=self.equity
        self.daily=False

    def mark(self,t,prices):
        if any(not isfinite(x) or x<=0 for x in prices.values()):
            raise ValueError('invalid price')
        notionals=[self.qty(c)*prices[c] for c in ASSETS]
        self.equity=self.cash+sum(notionals)
        if self.equity<=0:
            raise ValueError('insolvent book')
        self.peak=max(self.equity,self.peak)
        drawdown=1-self.equity/self.peak
        gross=sum(map(abs,notionals))
        self.max_drawdown=max(self.max_drawdown,drawdown)
        self.max_gross=max(self.max_gross,gross)
        breach=(gross>min(LIMITS.max_gross,LIMITS.max_leverage*self.equity)
                or max(map(abs,notionals))>LIMITS.max_symbol*self.equity)
        self.event(t,'mark',equity=self.equity,prices=prices,gross=gross,drawdown=drawdown)
        if not self.daily and self.equity<=self.opening*(1-LIMITS.max_day_loss):
            self.daily=True
            self.loss_days+=1
            self.event(t,'control',reason='Daily loss')
        if not self.halt and drawdown>=LIMITS.max_drawdown:
            self.halt=True
            self.event(t,'control',reason='Persistent drawdown')
        if breach:
            self.breaches+=1
            self.event(t,'control',reason='Exposure breach')
        if any(self.lots.values()) and (self.daily or self.halt or breach):
            self.exit=True

    def fill(self,c,delta,prices,t,why):
        if not delta:
            return
        old=self.lots[c]
        increasing=old*delta>=0
        if not increasing and abs(delta)>abs(old):
            raise ValueError('unsplit position reversal')
        ref=prices[c]
        px=ref*(1+copysign(SLIP*self.stress,delta))
        qty=delta/UNIT[c]
        if abs(qty*px)>LIMITS.max_order+1e-8:
            raise ValueError('order over limit')
        fee=abs(qty*px)*FEE*self.stress
        slip=qty*(px-ref)
        if increasing:
            new_eq=self.equity-fee-slip
            projected=sum(abs(self.qty(k))*prices[k] for k in ASSETS)+abs(qty*ref)
            if (self.halt or self.daily or self.exit or abs(qty*ref)<LIMITS.min_order
                    or abs((old+delta)*ref/UNIT[c])>LIMITS.max_symbol*new_eq
                    or projected>min(LIMITS.max_gross,LIMITS.max_leverage*new_eq)):
                raise ValueError('attempt to bypass independent risk limit')
        self.cash-=qty*px+fee
        self.fees+=fee
        self.slippage+=slip
        self.turnover+=abs(qty*px)
        self.lots[c]+=delta
        if old and not self.lots[c]:
            self.episodes+=1
        self.event(t,'fill',coin=c,qty=qty,ref=ref,px=px,fee=fee,slip=slip,reason=why)
        self.mark(t,prices)

    def reduce(self,t,prices,c,desired,reason):
        current=self.lots[c]
        if current*desired<0 or abs(desired)>abs(current):
            raise ValueError('not a reduction')
        max_lots=floor(LIMITS.max_order*UNIT[c]/(prices[c]*(1+SLIP*self.stress)))
        delta=desired-current
        self.fill(c,max(-max_lots,min(max_lots,delta)),prices,t,reason)
        if self.lots[c]!=desired:
            self.exit=True
            self.event(t,'control',reason='Capped reduction outstanding',coin=c)

    def flatten(self,t,prices,reason):
        for c,n in self.lots.items():
            if n:
                self.reduce(t,prices,c,0,reason)
        self.exit=any(self.lots.values())

    def rebalance(self,t,prices,weights):
        if not set(weights)<=set(ASSETS) or any(not isfinite(x) for x in weights.values()):
            raise ValueError('invalid allocation')
        if sum(map(abs,weights.values()))>GROSS+1e-12:
            raise ValueError('unapproved gross target')
        target={}
        for c in ASSETS:
            usd=.995*self.equity*weights.get(c,0.)
            lots=floor(abs(usd)*UNIT[c]/prices[c])
            target[c]=lots if usd>0 else -lots
        # Finance increases only after reductions, splitting a reversal at zero.
        for c,old in self.lots.items():
            if old and (old*target[c]<=0 or abs(old)>abs(target[c])):
                kept=target[c] if old*target[c]>0 else 0
                self.reduce(t,prices,c,kept,'Weekly reduction')
        for c,old in self.lots.items():
            if self.daily or self.halt or self.exit:
                break
            delta=target[c]-old
            if abs(delta)*prices[c]/UNIT[c]>=LIMITS.min_order:
                self.fill(c,delta,prices,t,'Weekly allocation')

    def accrue(self,t,rows):
        for h in range(4):
            for c,n in self.lots.items():
                if not n:
                    continue
                rate=rows[c]['rates'][h]
                if rate is None or not -.005<=rate<=.005:
                    raise ValueError('missing funding for open position')
                proxy=rows[c]['c']
                qty=self.qty(c)
                usd=-qty*rate*proxy
                self.cash+=usd
                self.funding+=usd
                self.event(t+(h+1)*HOUR,'funding',coin=c,rate=rate,qty=qty,proxy=proxy,usd=usd)

    def sensitivity(self,rows):
        # Descriptive only. Neither of these bounds affects sizing or trades.
        gross=sum(abs(self.qty(c))*rows[c]['h'] for c in ASSETS)
        low=self.cash+sum(self.qty(c)*rows[c]['l' if n>0 else 'h'] for c,n in self.lots.items())
        self.range_gross=max(self.range_gross,gross)
        self.range_drawdown=max(self.range_drawdown,1-low/self.peak)


def volume_audit(data,trace,end):
    """Retrospective plausibility check only. Bar volume is unknown at entry."""
    traded={}
    for x in trace:
        if x['kind']=='fill':
            index=min((x['t']-START)//BAR,6*end-1)
            key=x['coin'],index
            traded[key]=traded.get(key,0.)+abs(x['qty'])
    impossible=thin=0
    worst=0.
    for (c,i),qty in traded.items():
        volume=data[c][i]['v']
        impossible+=qty>volume+1e-9
        thin+=qty>.01*volume
        if volume>0:
            worst=max(worst,qty/volume)
    return dict(traded_bars=len(traded),unsupported=impossible,above_one_percent=thin,
                max_fraction_nonzero=worst)


def simulate(data,signals,name,first,end,stress=1,*,delay_gap_exit=False):
    if end<=first:
        raise ValueError('empty window')
    a=Portfolio(stress)
    curve=[dict(t=START+first*DAY,equity=INITIAL)]
    daily=[]
    for i in range(6*first,6*end):
        day,slot=divmod(i,6)
        t=START+i*BAR
        rows={c:data[c][i] for c in ASSETS}
        if any(b['t']!=t for b in rows.values()):
            raise ValueError('misaligned price series')
        if not slot:
            a.day()
        op={c:b['o'] for c,b in rows.items()}
        pending=a.exit
        a.mark(t,op)
        forced=a.exit and (pending or not delay_gap_exit)
        if forced:
            a.flatten(t,op,'Risk exit')
            a.daily=True
            a.forced+=1
        if (day-first)%7==0 and slot==1:
            f=signals[day]
            if f['asof']+BAR!=t or f['last_label']>f['asof']:
                raise ValueError('premature model input')
            veto=a.daily or a.exit or a.halt
            weights=f['policies'][name]
            a.event(t,'signal',id=f['id'],name=name,veto=veto,weights=weights)
            if not veto:
                a.rebalance(t,op,weights)
        a.accrue(t,rows)
        a.sensitivity(rows)
        cl={c:b['c'] for c,b in rows.items()}
        a.mark(t+BAR,cl)
        if i==end*6-1:
            a.flatten(t+BAR,cl,'Terminal liquidation')
            if any(a.lots.values()):
                raise ValueError('incomplete terminal liquidation')
        if slot==5:
            daily.append(a.equity/curve[-1]['equity']-1)
            curve.append(dict(t=t+BAR,equity=a.equity))
    pnl=a.equity-INITIAL
    vol=stdev(daily) if len(daily)>1 else 0.
    result=dict(name=name,stress=stress,net=pnl/INITIAL,sharpe=fmean(daily)*sqrt(365)/vol if vol else 0.,
                fees=a.fees,funding=a.funding,slippage=a.slippage,turnover=a.turnover,
                price_pnl=pnl+a.fees+a.slippage-a.funding,trades=a.episodes,
                expectancy=pnl/a.episodes if a.episodes else None,drawdown=a.max_drawdown,
                halt=a.halt,forced=a.forced,loss_days=a.loss_days,breaches=a.breaches,
                max_gross=a.max_gross,range_gross=a.range_gross,range_drawdown=a.range_drawdown,
                curve=curve,daily=daily,volume=volume_audit(data,a.trace,end),
                delay_gap_exit=delay_gap_exit)
    return result,a.trace
