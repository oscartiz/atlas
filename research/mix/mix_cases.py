"""Sensitivity to quarantined funding and a separately initialized, disjoint training run."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from copy import deepcopy
from collections import deque
from decimal import Decimal as D
from itertools import product
from math import copysign, isfinite, sqrt
from statistics import fmean, stdev

from history import BAR,DAY,HOUR,digest,require_grid
import mix_feedback as online
import mix_inputs as plan
import residual_engine as engine
import policy_mix as mix
from residual_model import check
import residual_search as past


def transformed(data, case):
    """Only the explicitly labelled scenarios use a replacement cash flow."""
    check(case in ('bounded','zero','opposite'),'unknown sensitivity')
    panel=deepcopy(data)
    for rows in panel.values():
        for row in rows:
            for i,x in enumerate(row['rates']):
                if abs(x)>.005:
                    row['rates'][i]={'bounded':copysign(.005,x),'zero':0.,
                                      'opposite':copysign(.005,-x)}[case]
    plan.validate(panel)
    return panel


def restart(data):
    """Discard 182 days of data and every pre-warmup funding event, before computing features."""
    origin=past.START+182*DAY
    rates_from=past.RATES+182*DAY
    panel={c:deepcopy(values[182*6:]) for c,values in data.items()}
    for c,bars in panel.items():
        require_grid(bars,origin,past.END,BAR,c)
        for b in bars:
            if b['t']<rates_from:
                b['rates']=[]
            else:
                check(len(b['rates'])==4 and all(isfinite(v) and abs(v)<=.005 for v in b['rates']),
                      'conflicting rate inside restarted study')
    return panel


class Historical(online.Weekly):
    """Historical sensitivity only. Only approved evidence keys can differ from the cap."""
    def __init__(self,lots,stress,delay,origin,*,exceptions=()):
        super().__init__(lots,stress,delay,origin)
        self.exceptions=set(exceptions)

    def settle(self,a,t,rows):
        if not any(abs(x)>.005 for row in rows.values() for x in row['rates']):
            return a.accrue(t,rows)
        check(all((c,t+(i+1)*HOUR,r) in self.exceptions for c,row in rows.items()
                  for i,r in enumerate(row['rates']) if abs(r)>.005),
              'unknown historical exception')
        for j in range(4):
            for c,lots in a.lots.items():
                if lots:
                    x=rows[c]
                    rate=x['rates'][j]
                    quantity=a.qty(c)
                    amount=-quantity*rate*x['c']
                    a.cash+=amount
                    a.funding+=amount
                    a.event(t+(j+1)*HOUR,'funding',coin=c,rate=rate,qty=quantity,
                            proxy=x['c'],usd=amount)


def reported_signals(data,points,exceptions):
    """The only affected expert feature is the seven-day ranking of funding sums."""
    copy=deepcopy(points)
    changes=[]
    for d,point in copy.items():
        sample={c:b[6*(d-60):6*d] for c,b in data.items()}
        if not any(point['asof']-7*DAY<t<=point['asof'] for c,t,v in exceptions):
            continue
        inputs=point['inputs']
        for c,row in inputs.items():
            row['carry']=-sum(sum(x['rates']) for x in sample[c][-42:])
        names=sorted(inputs,key=lambda c:inputs[c]['carry'])
        target={}
        if len(names)>=4 and all(inputs[names[i]]['carry']!=inputs[names[i-1]]['carry']
                                 for i in (2,-2)):
            target={c:-.03 if i<2 else .03 for i,c in enumerate(names[:2]+names[-2:])}
        if target!=point['policies']['Funding spread']:
            changes.append(point['asof'])
        point['policies']['Funding spread']=target
        point['source']=digest(sample)
        point['model']=digest(['reported sensitivity',point['source'],inputs])[:20]
        point['id']=digest({k:v for k,v in point.items() if k!='id'})[:20]
    return copy,changes


def audit_published(account,data,exceptions):
    """Verify virtual cash by signed inventory and published hourly events with decimal arithmetic."""
    audits={}
    spots={(c,t) for c,t,v in exceptions}
    for name,a in account.portfolios.items():
        last={}
        holds={c:D(0) for c in data}
        cash=D(10000)
        impacts=[]
        peak_error=0.
        flows=0
        for x in a.trace:
            t=x['t']
            if x['kind']=='fill':
                c=x['coin']
                check(c not in last or t<last[c]+HOUR,'settlement missing before fill')
                q=D(str(x['qty']))
                cash-=q*D(str(x['px']))+D(str(x['fee']))
                holds[c]+=q
                if holds[c]:
                    last[c]=t
                else:
                    last.pop(c,None)
            elif x['kind']=='funding':
                c=x['coin']
                b=data[c][(t-past.START-1)//BAR]
                r=b['rates'][(t-b['t'])//HOUR-1]
                check(holds[c]==D(str(x['qty'])) and holds[c] and last[c]+HOUR==t and
                      b['c']==x['proxy'] and r==x['rate'],'unmatched reported payment')
                usd=-holds[c]*D(str(r))*D(str(b['c']))
                check(abs(usd-D(str(x['usd'])))<D('1e-9'),'reported cash amount mismatch')
                cash+=usd
                flows+=1
                last[c]=t
                if abs(r)>.005:
                    check((c,t,r) in exceptions,'unlisted reported rate')
                if (c,t) in spots:
                    impacts.append(dict(t=t,coin=c,rate=r,qty=x['qty'],usd=float(usd)))
            elif x['kind']=='mark':
                check(all(t<stamp+HOUR for stamp in last.values()),'missing hourly accrual')
                equity=cash+sum(q*D(str(x['prices'][c])) for c,q in holds.items())
                peak_error=max(peak_error,abs(float(equity)-x['equity']))
        check(peak_error<1e-6,'reported series does not reconcile')
        audits[name]=dict(settlements=flows,exceptions=impacts,peak_error=peak_error)
    return audits


def sensitivity(data,labels,score):
    cases={}
    points,_=score.validate_policy_calendar(data,plan.LOTS)
    for label,stress,delay in plan.SCENARIOS:
        forecasts,feedback=score.decisions(data,plan.LOTS,points,stress,delay)
        summary,_,_=score.run_book(data,plan.LOTS,forecasts,mix.NAME,stress,delay)
        cases[label]=dict(summary=summary,feedback=feedback['teachers'],
                          allocations=digest([p['policies'][mix.NAME] for p in forecasts.values()]))
    return cases


def alternative(data,labels,points,stress,delay):
    """Use the established basket execution and stops with separate historical cash accounting."""
    from functools import partial
    signals,changes=reported_signals(data,points,labels)
    trainer=partial(Historical,exceptions=labels)
    forecasts,tape,account=online.sequence(data,plan.LOTS,stress,delay,
                        points=signals,account_type=trainer)
    online.check_attribution(forecasts,tape)
    # The candidate is a new portfolio at the evaluation boundary, as in the original test.
    ledger=trainer(plan.LOTS,stress,delay,past.START)
    machine,a=engine.book(plan.LOTS,past.START,stress)
    machine.GROSS=mix.BUDGET
    ledger.portfolios={mix.NAME:a}
    ledger.windows={mix.NAME:deque(maxlen=27)}
    ledger.t=plan.STUDY
    for d,x in forecasts.items():
        ledger.advance({c:b[d*6:(d+7)*6] for c,b in data.items()},x)
    a.flatten(past.END,{c:b[-1]['c'] for c,b in data.items()},'Terminal liquidation')
    check(not any(a.lots.values()) and ledger.t==past.END,'incomplete sensitivity')
    marks={}
    for x in a.trace:
        if x['kind']=='mark' and x['t']%DAY==0:
            marks.setdefault(x['t'],x['equity'])
    marks[past.END]=a.equity
    check(list(marks)==list(range(plan.STUDY,past.END+DAY,DAY)),'missing sensitivity marks')
    daily=[marks[t+DAY]/v-1 for t,v in marks.items() if t!=past.END]
    volatility=stdev(daily)
    summary=dict(net=a.equity/machine.INITIAL-1,drawdown=a.max_drawdown,halt=a.halt,
                 sharpe=fmean(daily)*sqrt(365)/volatility if volatility else 0.,
                 fees=a.fees,slippage=a.slippage,funding=a.funding,trades=a.episodes,
                 expectancy=(a.equity-machine.INITIAL)/a.episodes if a.episodes else None)
    return dict(summary=summary,feedback=dict(shifted_ranks=changes,
                virtual=audit_published(account,data,labels),candidate=audit_published(ledger,data,labels)),
                allocations=digest([p['policies'][mix.NAME] for p in forecasts.values()]))


def variations(raw,labels,capped,long_history,base,others,score):
    """Keep every specified case, including the two conflicting hours varied independently."""
    points,_=score.validate_policy_calendar(capped,plan.LOTS)
    scenarios={}
    for name,stress,delay in plan.SCENARIOS:
        scenarios[name]=alternative(raw,labels,points,stress,delay)
    varied=sorted(labels,key=lambda entry:entry[1])[:2]
    panel=deepcopy(capped)
    output=[]
    for mode in product(('bounded','zero','opposite','reported'),repeat=len(varied)):
        for (coin,t,v),action in zip(varied,mode,strict=True):
            index=(t-past.START-1)//BAR
            pos=(t-past.START-1)//HOUR%4
            panel[coin][index]['rates'][pos]=dict(bounded=copysign(.005,v),zero=0.,
                        opposite=copysign(.005,-v),reported=v)[action]
        checked=alternative(panel,labels,points,1,0)
        if len(set(mode))==1 and (len(labels)==len(varied) or mode[0]=='bounded'):
            if mode[0]=='bounded':
                ref=base['paths']['Base'][mix.NAME]
                allocations=digest([p['policies'][mix.NAME] for p in
                                    long_history['scenarios']['Base']['decisions']])
            else:
                case=scenarios['Base'] if mode[0]=='reported' else others[mode[0]]['Base']
                ref,allocations=case['summary'],case['allocations']
            check(allocations==checked['allocations'] and
                  all(ref[k]==v or (type(v) is float and abs(ref[k]-v)<1e-12)
                      for k,v in checked['summary'].items()),'sensitivity engines disagree')
        output.append(dict(mode=list(mode),**checked))
    return scenarios,dict(hours=varied,paths=output)


def evaluate_all(data,receipt,score):
    check(receipt['data']==digest(data),'study source mismatch')
    labels={(x['reported']['coin'],x['t'],float(x['reported']['fundingRate']))
            for x in receipt['exceptions']}
    check(labels and len(labels)==len(receipt['exceptions']),'missing historical conflict')
    # Every scenario is a fresh optimization of the registered weights.
    capped=transformed(data,'bounded')
    print('Diagnostic 78 weeks, cap in the reported direction',flush=True)
    bounded,long_history=score.evaluate(capped,plan.LOTS,transfer=True,complete=False)
    check(not bounded['checks']['complete'] and not bounded['checks']['inference'] and
          not bounded['passes_screen'],'invalid historical qualification')
    cases={}
    for case in ('zero','opposite'):
        print('Funding scenario',case,flush=True)
        cases[case]=sensitivity(transformed(data,case),labels,score)
    print('Published observations and independent event sensitivities',flush=True)
    cases['reported'],grid=variations(data,labels,capped,long_history,bounded,cases,score)
    clean,short_history=None,None
    if all(t<=past.RATES+182*DAY for c,t,r in labels):
        print('Separate 52 weeks from a fresh start',flush=True)
        clean,short_history=score.evaluate(restart(data),plan.LOTS,transfer=True,complete=True)
    bundle=dict(bounded=long_history,clean=short_history)
    result=dict(bounded=bounded,clean=clean,alternatives=cases,grid=grid,original_qualified=False,
                approved_for_trading=False,paper_hours=0,evidence=digest(bundle),
                exceptions=receipt['exceptions'])
    return result,bundle
