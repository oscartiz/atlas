"""Independent eight-hour audit of the per-position loss exit and re-entry window."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal as D, ROUND_HALF_EVEN, localcontext
from math import fsum
from statistics import fmean

from history import DAY
from residual_check import match, number, require
from risk import INITIAL
from spread_check import BAR, BUDGET, PER_DAY, SpreadReader


class LegReader(SpreadReader):
    """Rebuild each episode from independently checked fills and hourly payments."""
    def __init__(self,trace,precision,stress):
        super().__init__(trace,precision,stress)
        self.taker=.00045*stress
        self.episode=dict.fromkeys(precision,D(0))
        self.due=None
        self.blocked_until=0
        self.gross=[]

    def fill(self,t,prices,c,lots,reason):
        row=self.trace[self.cursor]
        super().fill(t,prices,c,lots,reason)
        qty=lots/self.scale[c]
        match(row['fee'],abs(qty*row['px'])*self.taker,'execution fee',1e-10)
        match(row['slip'],qty*(row['px']-prices[c]),'execution slippage',1e-10)
        if self.lots[c]:
            self.episode[c]-=D(lots)/self.scale[c]*D(str(row['px']))+D(str(row['fee']))
        else:
            # A partial reduction retains its realized P&L. Only flat ends the episode.
            self.episode[c]=D(0)

    def settlements(self,t,rows):
        start=self.cursor
        super().settlements(t,rows)
        for i in range(start,self.cursor):
            payment=self.trace[i]
            self.episode[payment['coin']]+=D(str(payment['usd']))

    def inspect_close(self,t,prices,lag):
        if self.due is not None:
            return
        losses={}
        for c,n in self.lots.items():
            if n:
                net=self.episode[c]+D(n)/self.scale[c]*D(str(prices[c]))
                net=net.quantize(D('.00000001'),rounding=ROUND_HALF_EVEN)
                if net<=-50:
                    losses[c]=float(net)
        if losses:
            self.due=t+lag*BAR
            self.blocked_until=t+7*DAY
            row=self.take('control',t,reason='Position loss',losses=losses,
                          exit_due=self.due,blocked_until=self.blocked_until)
            require(type(row['exit_due']) is int and type(row['blocked_until']) is int,
                    'Invalid loss exit timestamp')
            self.counts['loss_exits']+=1

    def inspect_open(self,t,prices):
        self.mark(t,prices)
        if self.must_exit or (self.due is not None and t>=self.due):
            self.reduce(t,prices,'Risk exit')
            self.daily=True
            self.counts['forced']+=1
            if not any(self.lots.values()):
                self.due=None

    def scheduled(self,t,prices,name,point,cutoff):
        # Apply the additional veto only to this decision. Do not synthesize a
        # daily loss or move forward the scheduled exit on a delayed path.
        if self.due is not None or t<self.blocked_until:
            saved=self.must_exit
            self.must_exit=True
            self.decision(t,prices,name,point,cutoff,BUDGET)
            self.must_exit=saved
        else:
            self.decision(t,prices,name,point,cutoff,BUDGET)


def verify(data,signals,summary,trace,precision,first,*,delay=0,exit_delay=0):
    try:
        with localcontext() as ctx:
            ctx.prec=48
            return _verify(data,signals,summary,trace,precision,first,delay,exit_delay)
    except (KeyError,TypeError,IndexError,ArithmeticError,AttributeError) as exc:
        raise ValueError('Malformed guarded study or unexpected event') from exc


def _verify(data,signals,s,trace,precision,first,delay,exit_delay):
    require(data and data.keys()==precision.keys() and
            all(type(p) is int and 0<=p<=18 for p in precision.values()),'Invalid market set')
    sample=next(iter(data.values()))
    start=sample[0]['t']
    end=len(sample)//PER_DAY
    require(type(first) is int and 0<=first<end and type(start) is int and start%DAY==0 and
            type(delay) is int and delay in (0,1) and type(s['delay']) is int and s['delay']==delay and
            type(exit_delay) is int and exit_delay in (0,1) and type(s['exit_delay']) is int
            and s['exit_delay']==exit_delay and number(s['stress']) and s['stress'] in (1,2)
            and not s.get('delay_gap_exit') and all(len(v)==PER_DAY*end for v in data.values()),
            'Invalid guarded study window')
    require(set(signals)==set(range(first,end,7)) and len(s['daily'])==end-first and
            len(s['curve'])==end-first+1,'Incomplete schedule')
    a=LegReader(trace,precision,s['stress'])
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
        a.inspect_open(t,op)
        if day in signals and slot==1+delay:
            a.scheduled(t,op,s['name'],signals[day],start+day*DAY)
        a.gross.append(fsum(abs(n/a.scale[c])*op[c] for c,n in a.lots.items()))
        a.settlements(t,rows)
        a.mark(t+BAR,cl)
        if i==PER_DAY*end-1:
            a.reduce(t+BAR,cl,'Terminal liquidation')
        else:
            a.inspect_close(t+BAR,cl,exit_delay)
        if slot==PER_DAY-1:
            curve.append((t+BAR,a.equity))
    result=a.reconcile(s,data,curve)
    require(type(s['loss_exits']) is int and s['loss_exits']==a.counts['loss_exits'],
            'Incorrect position loss count')
    match(s['gross_mean_usd'],fmean(a.gross),'mean open exposure')
    return dict(result,loss_exits=a.counts['loss_exits'],gross_mean_usd=fmean(a.gross))
