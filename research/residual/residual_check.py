"""Read a weekly execution trace against its source bars and prior forecasts.

The independent Decimal cash ledger is in basket_check. Here the clock comes
from the candles, never from the event stream. No simulator or strategy calls.
"""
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
from math import floor, fsum, isfinite
from statistics import fmean, stdev

from history import BAR, DAY, HOUR
from risk import INITIAL, LIMITS


def require(test, reason):
    if not test:
        raise ValueError(reason)


def number(x):
    return type(x) in (int,float) and isfinite(x)


def match(actual, expected, name, tol=1e-7):
    require(number(actual) and abs(actual-expected)<=tol,'Mismatched '+name)


class Reader:
    def __init__(self, trace, precision, stress):
        self.trace=trace
        self.cursor=0
        self.counts=Counter()
        self.scale={c:10**p for c,p in precision.items()}
        self.lots=dict.fromkeys(precision,0)
        self.cost=.001*stress
        self.equity=self.peak=self.cash=INITIAL
        self.max_gross=self.drawdown=self.range_gross=self.range_drawdown=self.turnover=0.
        self.halt=self.must_exit=False
        self.traded=Counter()

    def take(self, kind, stamp, **fields):
        i=self.cursor
        require(i<len(self.trace),f'Missing {kind} at {stamp}')
        row=self.trace[i]
        require(row['kind']==kind and type(row['t']) is int and row['t']==stamp and
                all(row[k]==v for k,v in fields.items()),f'Expected {kind} at {stamp}, event {i}')
        self.cursor+=1
        self.counts[kind]+=1
        return row

    def mark(self,t,prices):
        x=self.take('mark',t,prices=prices)
        legs=[n/self.scale[c]*prices[c] for c,n in self.lots.items()]
        gross=fsum(map(abs,legs))
        match(x['equity'],self.cash+fsum(legs),'marked equity')
        match(x['gross'],gross,'marked exposure')
        self.equity=x['equity']
        require(self.equity>0,'Insolvency')
        self.peak=max(self.peak,self.equity)
        dd=1-self.equity/self.peak
        match(x['drawdown'],dd,'drawdown',1e-12)
        self.drawdown=max(self.drawdown,dd)
        self.max_gross=max(self.max_gross,gross)
        if not self.daily and self.equity<=self.opening*(1-LIMITS.max_day_loss):
            self.take('control',t,reason='Daily loss')
            self.counts['loss_days']+=1
            self.daily=True
        if not self.halt and dd>=LIMITS.max_drawdown:
            self.take('control',t,reason='Persistent drawdown')
            self.halt=True
        breach=(gross>min(LIMITS.max_gross,self.equity*LIMITS.max_leverage)
                or max(map(abs,legs))>self.equity*LIMITS.max_symbol)
        if breach:
            self.take('control',t,reason='Exposure breach')
            self.counts['breaches']+=1
        if gross and (breach or self.halt or self.daily):
            self.must_exit=True
        return breach

    def fill(self,t,prices,c,lots,reason):
        qty=lots/self.scale[c]
        x=self.take('fill',t,coin=c,qty=qty,ref=prices[c],reason=reason)
        px=prices[c]*(1+self.cost if qty>0 else 1-self.cost)
        match(x['px'],px,'execution price',1e-10)
        require(abs(qty*px)<=LIMITS.max_order+1e-8,'Oversized order')
        self.turnover+=abs(qty*px)
        self.cash-=qty*px+x['fee']
        self.lots[c]+=lots
        self.traded[c,self.index]+=abs(qty)
        breach=self.mark(t,prices)
        require(not breach or reason!='Weekly allocation','Exposure increased past limit')

    def reduce(self,t,prices,reason,target=None):
        # The trace can have any symbol order. Every reduction must precede
        # increases and reversals must reach zero in a separate fill.
        requests={}
        for c,n in self.lots.items():
            new=target[c] if target else 0
            if n and (new*n<=0 or abs(new)<abs(n)):
                requests[c]=(new if new*n>0 else 0)-n
        while requests:
            c=self.trace[self.cursor]['coin']
            delta=requests.pop(c)
            cap=floor(LIMITS.max_order*self.scale[c]/(prices[c]*(1+self.cost)))
            if cap:
                self.fill(t,prices,c,max(-cap,min(cap,delta)),reason)
            if abs(delta)>cap:
                self.take('control',t,coin=c,reason='Capped reduction outstanding')
                self.must_exit=True
        if target is None:
            self.must_exit=any(self.lots.values())

    def decision(self,t,prices,name,forecast,cutoff,budget):
        require(type(forecast['asof']) is int and forecast['asof']==cutoff and
                type(forecast['last_label']) is int and forecast['last_label']<=cutoff,'Forecast cutoff')
        weights=forecast['policies'][name]
        require(weights.keys()<=self.lots.keys() and all(map(number,weights.values()))
                and fsum(map(abs,weights.values()))<=budget+1e-12,'Invalid policy weights')
        row=self.take('signal',t,name=name,id=forecast['id'],weights=weights)
        veto=self.daily or self.must_exit or self.halt
        require(row['veto'] is veto,'Incorrect risk veto')
        if veto:
            self.counts['vetoes']+=1
            return
        target={c:int(.995*self.equity*weights.get(c,0)*s/prices[c]) for c,s in self.scale.items()}
        self.reduce(t,prices,'Weekly reduction',target)
        due={c:target[c]-n for c,n in self.lots.items()
             if abs(target[c]-n)*prices[c]/self.scale[c]>=LIMITS.min_order}
        while due and not (self.daily or self.must_exit or self.halt):
            c=self.trace[self.cursor]['coin']
            self.fill(t,prices,c,due.pop(c),'Weekly allocation')

    def settlements(self,t,rows):
        held={c:n/self.scale[c] for c,n in self.lots.items() if n}
        for hour in range(4):
            due=set(held)
            while due:
                event=self.take('funding',t+(hour+1)*HOUR)
                c=event['coin']
                due.remove(c)
                rate=rows[c]['rates'][hour]
                proxy=rows[c]['c']
                require(event['qty']==held[c] and event['proxy']==proxy and
                        event['rate']==rate,'Funding source mismatch')
                amount=-held[c]*rate*proxy
                match(event['usd'],amount,'settlement',1e-10)
                self.cash+=amount
        gross=fsum(abs(q)*rows[c]['h'] for c,q in held.items())
        worst=self.cash+fsum(q*rows[c]['l' if q>0 else 'h'] for c,q in held.items())
        self.range_gross=max(self.range_gross,gross)
        self.range_drawdown=max(self.range_drawdown,1-worst/self.peak)


def verify(data,signals,summary,trace,precision,first,*,delay=0):
    """Check all UTC days from first through the end of the supplied series."""
    try:
        return _verify(data,signals,summary,trace,precision,first,delay)
    except (KeyError,TypeError,IndexError,ArithmeticError,AttributeError) as exc:
        raise ValueError('Malformed residual study or unexpected event') from exc


def _verify(data,signals,s,trace,precision,first,delay):
    require(data and data.keys()==precision.keys() and
            all(type(p) is int and 0<=p<=18 for p in precision.values()),'Invalid market set')
    sample=next(iter(data.values()))
    start=sample[0]['t']
    end=len(sample)//6
    gap_delay=s.get('delay_gap_exit',False)
    budget=.24 if 'delay' in s else .30
    require(type(first) is int and 0<=first<end and start%DAY==0 and
            type(delay) is int and delay in (0,1) and s['stress'] in (1,2) and
            s.get('delay',0)==delay and type(gap_delay) is bool and
            all(len(series)==6*end for series in data.values()),'Invalid study window')
    require(set(signals)==set(range(first,end,7)) and len(s['daily'])==end-first
            and len(s['curve'])==end-first+1,'Incomplete schedule')
    a=Reader(trace,precision,s['stress'])
    curve=[INITIAL]
    for i in range(6*first,6*end):
        a.index=i
        t=start+i*BAR
        day,slot=divmod(i,6)
        rows={c:series[i] for c,series in data.items()}
        for b in rows.values():
            require(b['t']==t and all(number(b[k]) for k in 'ohlcv') and b['v']>=0 and
                    0<b['l']<=min(b['o'],b['c'])<=max(b['o'],b['c'])<=b['h'] and
                    len(b['rates'])==4 and all(number(x) and abs(x)<=.005 for x in b['rates']),
                    'Malformed market bar')
        if not slot:
            a.opening,a.daily=a.equity,False
        op={c:b['o'] for c,b in rows.items()}
        cl={c:b['c'] for c,b in rows.items()}
        pending=a.must_exit
        a.mark(t,op)
        if a.must_exit and (pending or not gap_delay):
            a.reduce(t,op,'Risk exit')
            a.daily=True
            a.counts['forced']+=1
        if day in signals and slot==1+delay:
            a.decision(t,op,s['name'],signals[day],start+day*DAY,budget)
        a.settlements(t,rows)
        a.mark(t+BAR,cl)
        if i==6*end-1:
            a.reduce(t+BAR,cl,'Terminal liquidation')
        if slot==5:
            curve.append(a.equity)
    require(a.cursor==len(trace) and not any(a.lots.values()),'Unconsumed events or inventory')
    for j,eq in enumerate(curve):
        require(s['curve'][j]['t']==start+(first+j)*DAY,'Daily clock mismatch')
        match(s['curve'][j]['equity'],eq,'daily equity')
    daily=[y/x-1 for x,y in zip(curve,curve[1:])]
    for saved,actual in zip(s['daily'],daily,strict=True):
        match(saved,actual,'daily return',1e-12)
    vol=stdev(daily) if len(daily)>1 else 0.
    match(s['sharpe'],fmean(daily)*365**.5/vol if vol else 0.,'Sharpe')
    match(s['net'],curve[-1]/INITIAL-1,'net',1e-12)
    for k in ('turnover','max_gross','drawdown','range_gross','range_drawdown'):
        match(s[k],getattr(a,k),k)
    require(s['halt'] is a.halt and all(s[k]==a.counts[k] for k in ('loss_days','breaches','forced')),
            'Risk summary mismatch')
    size=[(q,data[c][i]['v']) for (c,i),q in a.traded.items()]
    volume=dict(traded_bars=len(size),unsupported=sum(q>v+1e-9 for q,v in size),
                above_one_percent=sum(q>.01*v for q,v in size),
                max_fraction_nonzero=max((q/v for q,v in size if v>0),default=0.))
    require(s['volume']==volume,'Volume summary mismatch')
    return dict(days=end-first,bars=6*(end-first),marks=a.counts['mark'],fills=a.counts['fill'],
                settlements=a.counts['funding'],signals=a.counts['signal'],vetoes=a.counts['vetoes'],
                controls=a.counts['control'],traded_bars=len(size),unsupported=volume['unsupported'])
