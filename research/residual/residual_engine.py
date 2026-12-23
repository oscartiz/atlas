"""Use a private instance of the original basket ledger, with new lots and dates."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import importlib.util
from math import sqrt
from statistics import fmean,stdev
from history import ROOT,BAR,DAY
from residual_model import check,GROSS


def book(precision,origin,stress):
    spec=importlib.util.spec_from_file_location('local_basket',ROOT/'basket_sim.py')
    engine=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    engine.ASSETS=tuple(precision)
    engine.UNIT={c:10**d for c,d in precision.items()}
    engine.START=origin
    engine.GROSS=GROSS
    return engine,engine.Portfolio(stress)


def simulate(data,signals,name,precision,first,stress=1,delay=0):
    start=data['BTC'][0]['t']
    end=len(data['BTC'])//6
    check(set(data)==set(precision) and all(len(b)==end*6 for b in data.values())
          and 0<=first<end and delay in (0,1),'invalid replay')
    engine,a=book(precision,start,stress)
    curve=[dict(t=start+first*DAY,equity=a.equity)]
    daily=[]
    for i in range(first*6,end*6):
        day,slot=divmod(i,6)
        t=start+i*BAR
        rows={c:data[c][i] for c in precision}
        check(all(b['t']==t for b in rows.values()),'off-grid prices')
        if not slot:
            a.day()
        op={c:b['o'] for c,b in rows.items()}
        a.mark(t,op)
        if a.exit:
            a.flatten(t,op,'Risk exit')
            a.daily=True
            a.forced+=1
        if (day-first)%7==0 and slot==1+delay:
            point=signals[day]
            check(point['asof']+(delay+1)*BAR==t and point['last_label']<=point['asof'],
                  'invalid decision clock')
            weights=point['policies'][name]
            veto=a.daily or a.exit or a.halt
            a.event(t,'signal',id=point['id'],name=name,veto=veto,weights=weights)
            if not veto:
                a.rebalance(t,op,weights)
        a.accrue(t,rows)
        a.sensitivity(rows)
        cl={c:b['c'] for c,b in rows.items()}
        a.mark(t+BAR,cl)
        if i==end*6-1:
            a.flatten(t+BAR,cl,'Terminal liquidation')
            check(not any(a.lots.values()),'outstanding terminal position')
        if slot==5:
            daily.append(a.equity/curve[-1]['equity']-1)
            curve.append(dict(t=t+BAR,equity=a.equity))
    pnl=a.equity-engine.INITIAL
    vol=stdev(daily)
    return dict(name=name,stress=stress,delay=delay,net=pnl/engine.INITIAL,
        sharpe=fmean(daily)*sqrt(365)/vol if vol else 0.,
        fees=a.fees,funding=a.funding,slippage=a.slippage,turnover=a.turnover,
        price_pnl=pnl+a.fees+a.slippage-a.funding,trades=a.episodes,
        expectancy=pnl/a.episodes if a.episodes else None,drawdown=a.max_drawdown,
        halt=a.halt,forced=a.forced,loss_days=a.loss_days,breaches=a.breaches,
        max_gross=a.max_gross,range_gross=a.range_gross,range_drawdown=a.range_drawdown,
        curve=curve,daily=daily,volume=engine.volume_audit(data,a.trace,end)),a.trace
