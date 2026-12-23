"""Produce weekly expert feedback from completed candles, one week at a time."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from collections import deque
from math import fsum

from history import DAY,BAR,digest
import mix_inputs as plan
import policy_mix as mix
import residual_engine as engine
from residual_model import check
import residual_search as past
import residual_transfer as rules


class Weekly:
    """Booleans and marked equity are observed before the first bar of each new week."""
    def __init__(self, lots, stress, delay, origin=past.START):
        check(stress in (1,2) and delay in (0,1),'invalid feedback scenario')
        self.coins=tuple(lots)
        self.stress,self.delay=stress,delay
        self.portfolios={}
        self.windows={}
        self.t=origin+past.FIRST*DAY
        for name in mix.EXPERTS:
            module,a=engine.book(lots,origin,stress)
            module.GROSS=mix.BUDGET
            self.portfolios[name]=a
            self.windows[name]=deque([dict(t=self.t,equity=a.equity)],maxlen=mix.WEEKS+1)

    def snapshot(self):
        return {k:list(window) for k,window in self.windows.items()}

    def propose(self,signal):
        check(signal['asof']==signal['last_label']==self.t,'feedback not current')
        return mix.decision(signal,self.snapshot(),[k for k,v in self.portfolios.items() if v.halt])

    def settle(self,a,t,rows):
        a.accrue(t,rows)

    def advance(self,week,signal):
        """Supply exactly the 42 bars following the prior forecast. Never close at the cutoff."""
        check(set(week)==set(self.coins) and all(len(seq)==42 for seq in week.values())
              and signal['asof']==signal['last_label']==self.t,'invalid weekly update')
        for i in range(42):
            t=self.t+i*BAR
            rows={c:week[c][i] for c in self.coins}
            check(all(x['t']==t and len(x['rates'])==4 for x in rows.values()),
                  'missing or displaced weekly input')
            op={c:b['o'] for c,b in rows.items()}
            cl={c:b['c'] for c,b in rows.items()}
            for k,a in self.portfolios.items():
                if i%6==0:
                    a.day()
                a.mark(t,op)
                if a.exit:
                    a.flatten(t,op,'Risk exit')
                    a.forced+=1
                    a.daily=True
                if i==1+self.delay:
                    weights=signal['policies'][k]
                    veto=a.daily or a.exit or a.halt
                    a.event(t,'signal',id=signal['id'],name=k,veto=veto,weights=weights)
                    if not veto:
                        a.rebalance(t,op,weights)
                self.settle(a,t,rows)
                a.sensitivity(rows)
                a.mark(t+BAR,cl)
        self.t+=mix.WEEK
        for k,a in self.portfolios.items():
            self.windows[k].append(dict(t=self.t,equity=a.equity))


def forecast(data,d):
    """Physical prefix, including only the 60 days strictly before midnight."""
    return rules.project({c:b[6*(d-60):6*d] for c,b in data.items()},data['BTC'][0]['t']+d*DAY)


def sequence(data,lots,stress=1,delay=0,*,until=past.DAYS-7,points=None,account_type=Weekly):
    check(set(data)==set(lots) and plan.FIRST<=until<=past.DAYS-7 and (until-plan.FIRST)%7==0,
          'invalid signal horizon')
    account=account_type(lots,stress,delay,data['BTC'][0]['t'])
    tape=[]
    signals={}
    for day in range(past.FIRST,until+1,7):
        signal=forecast(data,day) if points is None else points[day]
        check(signal['asof']==account.t,'inconsistent policy clock')
        tape.append(dict(t=account.t,equity={k:a.equity for k,a in account.portfolios.items()},
                         halted=[k for k,a in account.portfolios.items() if a.halt]))
        if day>=plan.FIRST:
            signals[day]=account.propose(signal)
        if day!=until:
            account.advance({c:seq[day*6:(day+7)*6] for c,seq in data.items()},signal)
    return signals,tape,account


def verify_stream(name,account,tape,summary,trace):
    """Compare the incremental live-style book with a separate complete backtest."""
    observed=account.portfolios[name].trace
    check(len(observed)<len(trace) and trace[:len(observed)]==observed,
          'weekly feedback and full execution differ')
    check(observed[-1]['kind'] in ('control','mark') and observed[-1]['t']==account.t
          and trace[len(observed)]['kind']=='mark' and trace[len(observed)]['t']==account.t,
          'feedback consumed the next opening mark')
    for i,row in enumerate(tape):
        point=summary['curve'][i*7]
        check(row['t']==point['t'] and row['equity'][name]==point['equity'],
              'weekly equity used for learning differs from trading ledger')
    return dict(events=len(observed),source=digest(observed),through=account.t)


def check_attribution(signals,tape):
    """Independently recalculate every coefficient from marked equity, including all-cash weeks."""
    from math import sqrt
    check(len(signals) in (78,52) and len(tape)==26+len(signals),'incomplete learning sample')
    largest=0.
    for i,(day,point) in enumerate(signals.items(),mix.WEEKS):
        block=tape[i-mix.WEEKS:i+1]
        check(point['asof']==block[-1]['t']==tape[0]['t']+DAY*(day-past.FIRST) and
              point['halted']==sorted(block[-1]['halted']),'changed halt or cutoff')
        expected={}
        curves={}
        for k in mix.EXPERTS:
            curves[k]=[dict(t=x['t'],equity=x['equity'][k]) for x in block]
            r=[b['equity'][k]/a['equity'][k]-1 for a,b in zip(block,block[1:])]
            mu=fsum(r)/26
            v=fsum((x-mu)**2 for x in r)/25
            expected[k]=min(2.,max(0.,(mu*sqrt(26))/sqrt(v+.0025**2)))
        check(point['inputs']==digest(curves),'wrong feedback source')
        den=1+fsum(expected.values())
        err=[abs(point['cash']-1/den)]
        books={k:{} if k in point['halted'] else point['policies'][k] for k in mix.EXPERTS}
        coins=set().union(*books.values())
        for k in mix.EXPERTS:
            err.extend([abs(expected[k]-point['scores'][k]),
                        abs(expected[k]/den-point['allocation'][k])])
        for label in (mix.NAME,mix.MATCHED,mix.FIXED):
            actual=point['policies'][label]
            check(set(actual)==coins,'unknown target asset')
            for c in coins:
                target=fsum(books[k].get(c,0.)*(expected[k]/den if label==mix.NAME
                             else .25*(1-1/den) if label==mix.MATCHED else .25) for k in mix.EXPERTS)
                err.append(abs(actual[c]-target))
        largest=max(largest,*err)
        check(point['id']==digest({k:v for k,v in point.items() if k!='id'})[:20],
              'decision identity mismatch')
    check(largest<1e-12,'learning reconstruction changed')
    return largest
