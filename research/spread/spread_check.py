"""Rebuild the eight-hour execution schedule directly from observed candles.

The shared reader checks quantities, risk state and single-order execution.
The separate Decimal ledger reconciles position costs and episode cash flows.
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
from math import fsum
from statistics import fmean, stdev

from history import DAY, HOUR
from residual_check import Reader, match, number, require
from risk import INITIAL

BAR=8*HOUR
PER_DAY=3
BUDGET=.12


class SpreadReader(Reader):
    def settlements(self,t,rows):
        held={c:n/self.scale[c] for c,n in self.lots.items() if n}
        # All eight hourly payments precede the close and any next-open fills.
        for offset in range(8):
            due=set(held)
            while due:
                event=self.take('funding',t+(offset+1)*HOUR)
                c=event['coin']
                require(c in due,'Duplicate or unheld funding leg')
                due.remove(c)
                rate=rows[c]['rates'][offset]
                proxy=rows[c]['c']
                require(event['qty']==held[c] and event['proxy']==proxy and event['rate']==rate,
                        'Funding source mismatch')
                amount=-held[c]*rate*proxy
                match(event['usd'],amount,'settlement',1e-10)
                self.cash+=amount
        gross=fsum(abs(q)*rows[c]['h'] for c,q in held.items())
        worst=self.cash+fsum(q*rows[c]['l' if q>0 else 'h'] for c,q in held.items())
        self.range_gross=max(self.range_gross,gross)
        self.range_drawdown=max(self.range_drawdown,1-worst/self.peak)

    def reconcile(self,s,data,curve):
        require(self.cursor==len(self.trace) and not any(self.lots.values()),
                'Unconsumed events or inventory')
        for saved,(t,eq) in zip(s['curve'],curve,strict=True):
            require(saved['t']==t,'Daily clock mismatch')
            match(saved['equity'],eq,'daily equity')
        daily=[y/x-1 for (_,x),(_,y) in zip(curve,curve[1:])]
        for saved,actual in zip(s['daily'],daily,strict=True):
            match(saved,actual,'daily return',1e-12)
        vol=stdev(daily) if len(daily)>1 else 0.
        match(s['sharpe'],fmean(daily)*365**.5/vol if vol else 0.,'Sharpe')
        match(s['net'],curve[-1][1]/INITIAL-1,'net',1e-12)
        for k in ('turnover','max_gross','drawdown','range_gross','range_drawdown'):
            match(s[k],getattr(self,k),k)
        require(s['halt'] is self.halt and all(s[k]==self.counts[k]
                for k in ('loss_days','breaches','forced')),'Risk summary mismatch')
        size=[(q,data[c][i]['v']) for (c,i),q in self.traded.items()]
        volume=dict(traded_bars=len(size),unsupported=sum(q>v+1e-9 for q,v in size),
                    above_one_percent=sum(q>.01*v for q,v in size),
                    max_fraction_nonzero=max((q/v for q,v in size if v>0),default=0.))
        require(s['volume']==volume,'Volume summary mismatch')
        return dict(days=len(daily),bars=PER_DAY*len(daily),marks=self.counts['mark'],
                    fills=self.counts['fill'],settlements=self.counts['funding'],
                    signals=self.counts['signal'],vetoes=self.counts['vetoes'],
                    controls=self.counts['control'],traded_bars=len(size),
                    unsupported=volume['unsupported'])


def verify(data,signals,summary,trace,precision,first,*,delay=0):
    """Check fills, funding, marks and daily metrics without calling the simulator."""
    try:
        return _verify(data,signals,summary,trace,precision,first,delay)
    except (KeyError,TypeError,IndexError,ArithmeticError,AttributeError) as exc:
        raise ValueError('Malformed spread study or unexpected event') from exc


def _verify(data,signals,s,trace,precision,first,delay):
    require(data and data.keys()==precision.keys() and
            all(type(p) is int and 0<=p<=18 for p in precision.values()),'Invalid market set')
    sample=next(iter(data.values()))
    start=sample[0]['t']
    end=len(sample)//PER_DAY
    require(type(first) is int and 0<=first<end and type(start) is int and start%DAY==0 and
            type(delay) is int and delay in (0,1) and s['delay']==delay and
            number(s['stress']) and s['stress'] in (1,2) and not s.get('delay_gap_exit') and
            all(len(series)==PER_DAY*end for series in data.values()),'Invalid study window')
    require(set(signals)==set(range(first,end,7)) and len(s['daily'])==end-first
            and len(s['curve'])==end-first+1,'Incomplete schedule')
    a=SpreadReader(trace,precision,s['stress'])
    curve=[(start+first*DAY,INITIAL)]
    for i in range(PER_DAY*first,PER_DAY*end):
        a.index=i
        t=start+i*BAR
        day,slot=divmod(i,PER_DAY)
        rows={c:series[i] for c,series in data.items()}
        for b in rows.values():
            require(type(b['t']) is int and b['t']==t and all(number(b[k]) for k in 'ohlcv')
                    and b['v']>=0 and 0<b['l']<=min(b['o'],b['c'])<=max(b['o'],b['c'])<=b['h']
                    and len(b['rates'])==8 and all(number(x) and abs(x)<=.005 for x in b['rates']),
                    'Malformed market bar')
        if not slot:
            a.opening,a.daily=a.equity,False
        op={c:b['o'] for c,b in rows.items()}
        cl={c:b['c'] for c,b in rows.items()}
        a.mark(t,op)
        if a.must_exit:
            a.reduce(t,op,'Risk exit')
            a.daily=True
            a.counts['forced']+=1
        if day in signals and slot==1+delay:
            a.decision(t,op,s['name'],signals[day],start+day*DAY,BUDGET)
        a.settlements(t,rows)
        a.mark(t+BAR,cl)
        if i==PER_DAY*end-1:
            a.reduce(t+BAR,cl,'Terminal liquidation')
        if slot==PER_DAY-1:
            curve.append((t+BAR,a.equity))
    return a.reconcile(s,data,curve)
