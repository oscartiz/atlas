"""Historical hedge sensitivity using separate inventories, lots and cash books."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal as D, ROUND_CEILING, localcontext
from statistics import fmean, stdev
from math import sqrt

import pair_model as policy
from history import BAR
from hedge_precision import gross_buy, require, split_sale

START=D(10000)
ZERO=D(0)
CAP=D(2400)
MINIMUM=D(10)
CASES=('original','guarded','received')


def decimal(x):
    value=D(str(x))
    require(value.is_finite(),'non-finite ledger input')
    return value


def value(x):
    return round(float(x),10)


def stats(equity):
    changes=[float(b/a-1) for a,b in zip(equity,equity[1:])]
    sigma=stdev(changes) if len(changes)>1 else 0
    return dict(net=value(equity[-1]-equity[0]),days=len(changes),
                sharpe=round(sqrt(365)*fmean(changes)/sigma,6) if sigma else None)


class Ledger:
    """Quarantine spare spot units. A fee in tokens must never also debit USDC."""
    def __init__(self, market, scenario, stress):
        require(scenario in CASES and type(stress) is int and stress in (1,2),'unknown cost setting')
        self.market=market
        self.scenario=scenario
        self.stress=stress
        self.lot=D(1).scaleb(-min(market['spot'],market['perp']))
        self.spot_fee=D('.0007')*stress
        self.perp_fee=D('.00045')*stress
        self.spot_slip=D('.0004')*stress
        self.perp_slip=D('.0002')*stress
        self.held=0
        self.spot_cash=D(3500)
        self.perp_cash=D(6500)
        self.dust=self.dust_cost=self.fees=self.slip=self.funding=self.price=ZERO
        self.base_fees=self.max_residual=self.max_gross=ZERO
        self.peak=self.equity=self.day_open=START
        self.drawdown=ZERO
        self.stopped=self.daily=False
        self.fills=[]
        self.exceptions=[]
        self.trades=self.paid=self.breaches=0
        self.path=[START]

    @property
    def qty(self):
        return self.held*self.lot

    def mark(self,s,p):
        require(s>0 and p>0,'nonpositive price')
        active=self.qty
        collateral=self.perp_cash-active*p
        require(min(collateral,self.spot_cash)>0,'segregated account exhausted')
        # Spare tokens receive no cash credit. Count them for conservative gross exposure.
        self.equity=self.spot_cash+active*s+collateral
        gross=(active+self.dust)*s+active*p
        self.max_gross=max(self.max_gross,gross)
        self.max_residual=max(self.max_residual,self.dust*s)
        self.breaches+=int(gross>min(4600,self.equity/2) or
                           max((active+self.dust)*s,active*p)>self.equity/4)
        self.peak=max(self.peak,self.equity)
        self.drawdown=max(self.drawdown,1-self.equity/self.peak)
        self.daily |= self.equity<=self.day_open*D('.98')
        self.stopped |= self.drawdown>=D('.08')

    def prices(self,s,p,direction):
        return s*(1+direction*self.spot_slip),p*(1-direction*self.perp_slip)

    def rebalance(self,t,s,p,target,reason):
        if target==self.held:
            return
        require(type(target) is int and target>=0,'invalid target')
        if target>self.held:
            self.fill(t,s,p,target-self.held,reason)
            return
        request=self.held-target
        if self.scenario=='original':
            cap=int(CAP/(max(s,p)*(1+self.spot_slip)*self.lot))
            require(cap>0,'no available tranche')
            tickets=[cap]*(request//cap)
            if request%cap:
                tickets.append(request%cap)
        else:
            sp,pp=self.prices(s,p,-1)
            low=int((MINIMUM/(self.lot*min(sp,pp))).to_integral_value(rounding=ROUND_CEILING))
            high=int(CAP/(self.lot*max(sp,pp)))
            tickets=split_sale(self.held,request,low,high)
            require(tickets,'untradeable position remains')
            if sum(tickets)!=request:
                self.exceptions.append(dict(t=t,kind='larger reduction',requested=str(request*self.lot),
                                            executed=str(sum(tickets)*self.lot)))
        for amount in tickets:
            self.fill(t,s,p,-amount,reason)

    def fill(self,t,s,p,lots,reason):
        require(type(lots) is int and lots!=0 and self.held+lots>=0,'naked short or zero fill')
        sp,pp=self.prices(s,p,1 if lots>0 else -1)
        dq=lots*self.lot
        traded=abs(dq)
        extra=base_fee=ZERO
        if lots>0 and self.scenario=='received':
            traded,base_fee,extra=gross_buy(dq,self.spot_fee,self.market['spot'],self.market['wei'])
            require(traded-base_fee==dq+extra,'token cash mismatch')
            spot_charge=ZERO
        else:
            spot_charge=traded*sp*self.spot_fee
        spot_value=traded*sp
        perp_value=abs(dq)*pp
        require(max(spot_value,perp_value)<=CAP,'order cap exceeded')
        if min(spot_value,perp_value)<MINIMUM:
            require(self.scenario=='original','undersized ticket')
            self.exceptions.append(dict(t=t,kind='small reduction',spot_usdc=value(spot_value),
                                        perp_usdc=value(perp_value),quantity=str(traded)))
        perp_charge=perp_value*self.perp_fee
        new_spot=self.spot_cash+(-spot_value if lots>0 else spot_value)-spot_charge
        new_perp=self.perp_cash+dq*pp-perp_charge
        remaining=(self.held+lots)*self.lot
        equity=new_spot+new_perp+remaining*(s-p)
        if lots>0:
            long=(remaining+self.dust+extra)*s
            short=remaining*p
            require(not self.daily and not self.stopped and
                    long+short<=min(4600,equity/2) and max(long,short)<=equity/4,
                    'opening risk limit breached')
        self.spot_cash,self.perp_cash=new_spot,new_perp
        self.dust+=extra
        self.dust_cost+=extra*sp
        self.base_fees+=base_fee
        self.price+=dq*(p-s)
        self.fees+=spot_charge+perp_charge+base_fee*sp
        self.slip+=dq*(sp-s+p-pp)
        self.held+=lots
        self.trades+=int(self.held==0)
        self.fills.append(dict(t=t,reason=reason,spot_units=str(traded),matched=str(dq),
                     buy_fee_units=str(base_fee),extra_units=str(extra),spot_px=str(sp),perp_px=str(pp),
                     spot_fee_usdc=str(spot_charge),perp_fee_usdc=str(perp_charge),
                     spot_cash=str(new_spot),perp_cash=str(new_perp),short=str(remaining)))
        self.mark(s,p)

    def settle(self,b,s,close):
        require(len(b['rates'])==4 and all(r is not None for r in b['rates']),'incomplete funding')
        if not self.held:
            return
        for k,rate in enumerate(b['rates']):
            credit=self.qty*(s if k<3 else close)*decimal(rate)
            self.perp_cash+=credit
            self.funding+=credit
            self.paid+=1

    def report(self,end_spot):
        net=self.equity-START
        require(not self.held and self.equity==self.spot_cash+self.perp_cash and
                self.path[-1]==self.equity and
                abs(net-(self.price+self.funding-self.fees-self.slip-self.dust_cost))<D('1e-20'),
                'inventory or cash mismatch')
        return dict(**stats(self.path),trades=self.trades,fills=len(self.fills),settlements=self.paid,
                    funding=value(self.funding),price=value(self.price),fees=value(self.fees),
                    slippage=value(self.slip),reserve=value(self.dust_cost),fee_units=str(self.base_fees),
                    quarantined=str(self.dust),end_mark_if_retained=value(self.dust*end_spot),
                    peak_unmatched=value(self.max_residual),peak_gross=value(self.max_gross),
                    breach_marks=self.breaches,halt=self.stopped,drawdown=value(self.drawdown),
                    exceptions=self.exceptions)


def replay(bars,points,name,market,scenario,stress):
    """Use the original information cutoff, re-size from this path's own cash and risk state."""
    with localcontext() as ctx:
        ctx.prec=48
        a=Ledger(market,scenario,stress)
        first=min(points)
        require(len(bars)%6==0 and set(points)==set(range(first,len(bars)//6)), 'missing forecast')
        must_exit=False
        for i in range(6*first,len(bars)):
            b=bars[i]
            day,k=divmod(i,6)
            t=b['t']
            require(t==bars[0]['t']+i*BAR,'missing price observation')
            if k==0:
                a.day_open=a.equity
                a.daily=False
            s,p=decimal(b['spot']['o']),decimal(b['perp']['o'])
            a.mark(s,p)
            if a.held and (must_exit or a.daily or a.stopped or abs(p/s-1)>D('.015')):
                a.rebalance(t,s,p,0,'Risk exit')
                a.daily=True
            must_exit=False
            limit=int(min(min(4600,a.equity/2)*D('.98')/(s+p),
                          D('.245')*a.equity/max(s,p))/a.lot)
            if a.held>limit:
                a.rebalance(t,s,p,limit,'Exposure reduction')
            if k==1:
                point=points[day]
                require(point['asof']+BAR==t and point['last_label_before']<=point['asof'],
                        'future signal')
                active,reason=policy.decide(name,point,bool(a.held))
                if a.daily or a.stopped or abs(p/s-1)>D('.005'):
                    active,reason=False,'Risk veto'
                target=0
                if active:
                    target=int(min(a.equity*D('.17'),1900)/max(s,p)/a.lot)
                    if a.held and abs(target-a.held)*max(s,p)*a.lot<D('.04')*a.equity:
                        target=a.held
                    if not a.held and target*a.lot*min(p,s)<12:
                        target=0
                if target>a.held>0 and not policy.decide(name,point,False)[0]:
                    a.exceptions.append(dict(t=t,kind='weak increase',edge_bp=value(point['edge']*1e4),
                        notional=value((target-a.held)*a.lot*s*(1+a.spot_slip)),
                        blocked=scenario!='original'))
                    if scenario!='original':
                        target=a.held
                a.rebalance(t,s,p,target,reason)
            sc,pc=decimal(b['spot']['c']),decimal(b['perp']['c'])
            a.settle(b,s,sc)
            a.mark(sc,pc)
            if i==len(bars)-1:
                a.rebalance(t+BAR,sc,pc,0,'Terminal close')
            must_exit=bool(a.held and (a.daily or a.stopped or abs(pc/sc-1)>D('.015')))
            if k==5:
                a.path.append(a.equity)
        return a.report(sc),a.fills,a.path
