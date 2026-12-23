"""Research-only matched spot and perp fill model. No live or testnet execution."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import floor, sqrt
from statistics import fmean, stdev
from history import DAY, HOUR, BAR
from risk import INITIAL, LIMITS, FEE
from pair_history import DECIMALS
from pair_model import decide

SPOT_FEE = .00070
SPOT_SLIP = .00040
PERP_SLIP = .00020
WEIGHT = .17


def simulate(bars, forecasts, policy, first, end, *, stress=1, gap_rate=0.):
    if not first<end<=len(bars)//6 or stress<1:
        raise ValueError('bad window or assumptions')
    trace=[]
    units=0
    scale=10**DECIMALS
    equity=peak=balance=capital=INITIAL
    fees=slippage=funding=drawdown=turnover=0.
    closed=stops=0
    daily=[]
    day_stop=halt=False
    path=[dict(t=bars[6*first]['t'],equity=INITIAL)]

    def mark(t,s,p):
        nonlocal equity,peak,drawdown,day_stop,halt
        # Economic marked balance including both legs. Synthetic sale proceeds
        # on the short are excluded from the collateral available to size trades.
        equity=balance+(units/scale)*(s-p)
        peak=max(peak,equity)
        drawdown=max(drawdown,1-equity/peak)
        if equity<=capital*(1-LIMITS.max_day_loss):
            day_stop=True
        if drawdown>=LIMITS.max_drawdown:
            halt=True
        trace.append(dict(kind='mark',t=t,spot=s,perp=p,equity=equity))

    def fill(t,s,p,target,reason):
        nonlocal units,balance,closed,fees,slippage,turnover
        if target==units:
            return
        if target<0:
            raise ValueError('short spot prohibited')
        # Simulate multiple capped reductions if adverse movement pushes a leg over
        # an order cap. Do not manufacture a short spot position via rounding.
        tranche=floor(LIMITS.max_order*scale/(max(s,p)*(1+stress*SPOT_SLIP)))
        if tranche<1:
            raise ValueError('unit exceeds order cap')
        while units-target>tranche:
            fill(t,s,p,units-tranche,reason)
        dq=(target-units)/scale
        sign=1 if dq>0 else -1
        sp=s*(1+sign*SPOT_SLIP*stress)
        pp=p*(1-sign*PERP_SLIP*stress)
        sf=abs(dq)*sp*SPOT_FEE*stress
        pf=abs(dq)*pp*FEE*stress
        slip=dq*((sp-s)+(p-pp))
        if dq>0:
            new_equity=equity-slip-sf-pf
            if (halt or day_stop or abs(dq)*max(sp,pp)>LIMITS.max_order
                or target/scale*max(s,p)>LIMITS.max_symbol*new_equity
                or target/scale*(s+p)>min(LIMITS.max_gross,LIMITS.max_leverage*new_equity)):
                raise ValueError('infeasible pair')
        if units and not target:
            closed+=1
        units=target
        balance+=dq*(pp-sp)-sf-pf
        fees+=sf+pf
        slippage+=slip
        turnover+=abs(dq)*(sp+pp)
        trace.append(dict(kind='fill',t=t,dq=dq,spot=s,perp=p,spot_px=sp,perp_px=pp,
                          spot_fee=sf,perp_fee=pf,slip=slip,reason=reason))
        mark(t,s,p)

    must_exit=False
    for i in range(first*6,end*6):
        b=bars[i]
        t=b['t']
        d,k=divmod(i,6)
        if k==0:
            capital=equity
            day_stop=False
        s,p=b['spot']['o'],b['perp']['o']
        mark(t,s,p)
        if units and (must_exit or day_stop or halt or abs(p/s-1)>.015):
            fill(t,s,p,0,'Risk exit')
            stops+=1
            day_stop=True
        must_exit=False
        max_units=floor(min(LIMITS.max_gross,LIMITS.max_leverage*equity)*.98/(s+p)*scale)
        max_units=min(max_units,floor(.98*LIMITS.max_symbol*equity/max(s,p)*scale))
        if units and units>max_units:
            fill(t,s,p,max(0,max_units),'Exposure reduction')
        if k==1:
            point=forecasts[d]
            if point['asof']+BAR!=t or point['last_label_before']>point['asof']:
                raise ValueError('misaligned forecast')
            active,reason=decide(policy,point,units>0)
            if day_stop or halt or abs(p/s-1)>.005:
                active,reason=False,'Risk veto'
            target=0
            if active:
                target=floor(min(WEIGHT*equity,1900)/max(s,p)*scale)
                if units and abs(target-units)*max(s,p)/scale < .04*equity:
                    target=units
                if not units and target/scale*min(p,s)<12:
                    target=0
            trace.append(dict(t=t,kind='decision',policy=policy,forecast=point['id'],
                              reason=reason,target=target/scale))
            fill(t,s,p,target,reason)
        # A positive rate credits the short. Use last observed spot open for
        # the first three hours, the contemporaneous close for the final one.
        for n,rate in enumerate(b['rates'],1):
            if units:
                oracle=s if n<4 else b['spot']['c']
                usd=units/scale*oracle*(gap_rate if rate is None else rate)
                balance+=usd
                funding+=usd
                trace.append(dict(t=t+n*HOUR,kind='funding',rate=gap_rate if rate is None else rate,
                                  unpublished=rate is None,oracle=oracle,usd=usd))
        s,p=b['spot']['c'],b['perp']['c']
        mark(t+BAR,s,p)
        if i==end*6-1:
            fill(t+BAR,s,p,0,'Terminal close')
        if units and (day_stop or halt or abs(p/s-1)>.015):
            must_exit=True
        if k==5:
            daily.append(equity/path[-1]['equity']-1)
            path.append(dict(t=t+BAR,equity=equity))
    pnl=equity-INITIAL
    vol=stdev(daily) if len(daily)>1 else 0.
    summary=dict(name=policy,net=pnl/INITIAL,sharpe=fmean(daily)*sqrt(365)/vol if vol else 0.,
        fees=fees,funding=funding,slippage=slippage,turnover=turnover,trades=closed,
        expectancy=pnl/closed if closed else None,drawdown=drawdown,halt=halt,risk_exits=stops,
        daily=daily,curve=path)
    return summary,trace
