"""Eight-hour market clock for the weekly funding-spread replication."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import fsum, log, sqrt
from decimal import Decimal
from statistics import fmean, stdev

from history import DAY,HOUR,digest
from residual_engine import book
from residual_model import check

INTERVAL=8*HOUR
BUDGET=.12
NAME='Funding spread'
REFS=('Cash','BTC 12','Equal long','Equal short','Simple trend','Downtrends only',
      'Weekly reversal','Reversed funding')
BASE='Base'
DOUBLE='Double costs'
LATE='Later entry'


def tails(scores):
    """Buy two lowest, sell two highest. Boundary ties leave the full budget idle."""
    if len(scores)<4:
        return {}
    names=sorted(scores,key=scores.get)
    if scores[names[1]]==scores[names[2]] or scores[names[-3]]==scores[names[-2]]:
        return {}
    return {c:side*BUDGET/4 for side,group in ((1,names[:2]),(-1,names[-2:])) for c in group}


def forecast(sample,cutoff):
    """Only closed bars. Exact decimal rate sums avoid arbitrary floating-point tie breaks."""
    check('BTC' in sample and type(cutoff) is int and cutoff%DAY==0,'invalid forecast time')
    inputs={}
    changes={}
    scores={}
    for c in sorted(sample):
        bars=sample[c]
        check(len(bars)==180 and all(b['t']==cutoff-60*DAY+i*INTERVAL for i,b in enumerate(bars)),
              'forecast history')
        prices=[b['c'] for b in bars[2::3]]
        turnover=fsum(x['c']*x['v'] for x in bars[-21:])/7
        rates=[r for b in bars[-21:] for r in b['rates']]
        check(len(rates)==168 and all(len(b['rates'])==8 for b in bars[-21:])
              and all(type(v) in (float,int) and abs(v)<=.005 for v in rates),'funding sample')
        scores[c]=sum(Decimal(str(r)) for r in rates)
        changes[c]=[log(p/q) for p,q in zip(prices[-56:],prices[-57:-1])]
        diff=fmean(prices[-20:])-fmean(prices)
        inputs[c]=dict(eligible=turnover>=2e6,turnover=turnover,funding=float(scores[c]),
                       week=log(prices[-1]/prices[-8]),trend=(diff>0)-(diff<0),
                       sigma=max(.015,stdev(changes[c])))
    names=[c for c,x in inputs.items() if c!='BTC' and x['eligible']]
    policies={p:{} for p in (NAME,*REFS)}
    if len(names)<4 or not inputs['BTC']['eligible']:
        reason='Liquidity'
    else:
        n=len(names)
        target=tails({c:scores[c] for c in names})
        reason='Ranked' if target else 'Tie'
        policies[NAME]=target
        policies['Reversed funding']={c:-v for c,v in target.items()}
        policies['Weekly reversal']=tails({c:inputs[c]['week'] for c in names})
        policies['BTC 12']={'BTC':BUDGET}
        policies['Equal long']={c:BUDGET/n for c in names}
        policies['Equal short']={c:-BUDGET/n for c in names}
        policies['Simple trend']={c:inputs[c]['trend']*BUDGET/n for c in names}
        total=fsum(1/inputs[c]['sigma'] for c in names)
        short={c:-BUDGET/(total*inputs[c]['sigma']) if inputs[c]['trend']<0 else 0. for c in names}
        fitted=stdev(fsum(w*changes[c][i] for c,w in short.items()) for i in range(56))
        scale=min(1.,.003/fitted) if fitted else 1.
        policies['Downtrends only']={c:w*scale for c,w in short.items()}
    check(all(fsum(map(abs,w.values()))<=BUDGET+1e-12 for w in policies.values()),'target limit')
    out=dict(asof=cutoff,last_label=cutoff,reason=reason,inputs=inputs,policies=policies,
             source=digest(sample))
    out['id']=digest(out)[:20]
    return out


def forecasts(data,first):
    start=data['BTC'][0]['t']
    check(first>=60 and len(data['BTC'])%3==0,'incomplete signal history')
    return {day:forecast({c:v[(day-60)*3:day*3] for c,v in data.items()},start+day*DAY)
            for day in range(first,len(data['BTC'])//3,7)}


def simulate(data,signals,name,precision,first,stress=1,delay=0):
    start=data['BTC'][0]['t']
    end=len(data['BTC'])//3
    check(set(data)==set(precision) and all(len(b)==end*3 for b in data.values())
          and 0<=first<end and delay in (0,1),'invalid replay')
    engine,a=book(precision,start,stress)
    engine.GROSS=BUDGET
    engine.BAR=INTERVAL
    curve=[dict(t=start+first*DAY,equity=a.equity)]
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
        if a.exit:
            a.flatten(t,op,'Risk exit')
            a.daily=True
            a.forced+=1
        if (day-first)%7==0 and slot==1+delay:
            point=signals[day]
            check(point['asof']+(delay+1)*INTERVAL==t and point['last_label']<=point['asof'],
                  'invalid decision clock')
            weights=point['policies'][name]
            veto=a.daily or a.exit or a.halt
            a.event(t,'signal',id=point['id'],name=name,veto=veto,weights=weights)
            if not veto:
                a.rebalance(t,op,weights)
        # Two groups of four hourly payments at the same eight-hour price proxy.
        # There are no intermediate marks or execution opportunities.
        for h in (0,4):
            a.accrue(t+h*HOUR,{c:dict(c=b['c'],rates=b['rates'][h:h+4]) for c,b in rows.items()})
        a.sensitivity(rows)
        cl={c:b['c'] for c,b in rows.items()}
        a.mark(t+INTERVAL,cl)
        if i==end*3-1:
            a.flatten(t+INTERVAL,cl,'Terminal liquidation')
            check(not any(a.lots.values()),'outstanding terminal position')
        if slot==2:
            daily.append(a.equity/curve[-1]['equity']-1)
            curve.append(dict(t=t+INTERVAL,equity=a.equity))
    pnl=a.equity-engine.INITIAL
    vol=stdev(daily)
    # The terminal fill belongs to the last observed candle.
    traded={}
    for x in a.trace:
        if x['kind']=='fill':
            key=x['coin'],min((x['t']-start)//INTERVAL,3*end-1)
            traded[key]=traded.get(key,0.)+abs(x['qty'])
    sizes=[(q,data[c][idx]['v']) for (c,idx),q in traded.items()]
    volume=dict(traded_bars=len(sizes),unsupported=sum(q>v+1e-9 for q,v in sizes),
                above_one_percent=sum(q>.01*v for q,v in sizes),
                max_fraction_nonzero=max((q/v for q,v in sizes if v>0),default=0.))
    return dict(name=name,stress=stress,delay=delay,net=pnl/engine.INITIAL,
        sharpe=fmean(daily)*sqrt(365)/vol if vol else 0.,
        fees=a.fees,funding=a.funding,slippage=a.slippage,turnover=a.turnover,
        price_pnl=pnl+a.fees+a.slippage-a.funding,trades=a.episodes,
        expectancy=pnl/a.episodes if a.episodes else None,drawdown=a.max_drawdown,
        halt=a.halt,forced=a.forced,loss_days=a.loss_days,breaches=a.breaches,
        max_gross=a.max_gross,range_gross=a.range_gross,range_drawdown=a.range_drawdown,
        curve=curve,daily=daily,volume=volume),a.trace
