"""Earlier-window falsification test of the best weekly control, chosen after seeing results."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from datetime import UTC,datetime
import json
from math import log,isfinite
from statistics import fmean
import sys
from basket_data import ASSETS,START,PRECISION
from basket_model import CARRY,CASH,TREND,MOMENTUM,LONG,spread,GROSS
from basket_sim import simulate
from basket_check import verify
from basket_study import locked,TRACE,REPORT
from basket_diagnostics import attribution
from cohort import lower_bound
from history import BAR,HOUR,DAY,ROOT,EVIDENCE,now,digest,write,canonical,load,save,require_grid
import market

# Signed day numbers use the same origin as the first basket study. Day -1 is
# the immediately preceding UTC day, with no timestamp shift in the simulation.
FIRST=-196
BEGIN=START-266*DAY
TEST=START+FIRST*DAY
RATE_START=TEST-7*DAY
REFS=(CASH,LONG,TREND,MOMENTUM)
PLAN=EVIDENCE/'funding-transfer-plan.json'
PRICES=EVIDENCE/'funding-transfer-data.json.gz'
RESULT=EVIDENCE/'funding-transfer.json'
EVENTS=EVIDENCE/'funding-transfer-trace.json.gz'
WORK=ROOT.parents[1]/'work'/'funding-transfer'


def design():
    old=locked()
    return dict(source_lock=old['id'],observed=digest(json.loads(REPORT.read_text())),
        code=digest({p:(ROOT/p).read_text() for p in ('funding_transfer.py','basket_diagnostics.py')}),
        choice='7-day funding spread selected after observing the 364-day result, with large ARB concentration.',
        candidate=CARRY,controls=list(REFS),assets=list(ASSETS),begin=BEGIN,first=TEST,end=START,
        rate_start=RATE_START,calendar='Earlier, separate interval for these eight assets. Known wider market regime.',
        rule='Unchanged ranking, liquidity, sizing, calendar, price proxy, slippage and risk limits from source.',
        inference=dict(draws=12000,block_days=14,seed=318955,alpha=.05,tests=len(REFS)),
        checks=['positive net and 20 completed positions','profitable after double costs',
                'no drawdown halt or sampled exposure violation in base and stress',
                'all fees and funding accounted, valid bar volumes','higher Sharpe than every control',
                'positive simultaneous lower bounds against every control','positive net excluding best position P&L'],
        use='Falsification only. No promotion, portfolio changes or execution.')


def policy(history,rates):
    if set(history)!=set(ASSETS) or set(rates)!=set(ASSETS):
        raise ValueError('missing markets')
    names=[]
    scores={}
    mom={}
    trend={}
    for c in ASSETS:
        b=history[c]
        if len(b)!=360 or len(rates[c])!=168 or any(not -.005<=r<=.005 for r in rates[c]):
            raise ValueError('incomplete information')
        if sum(x['v']*x['c'] for x in b[-42:])/7<1e6:
            continue
        names.append(c)
        scores[c]=-sum(rates[c])
        closes=[x['c'] for x in b[5::6]]
        mom[c]=log(closes[-1]/closes[-29])
        trend[c]=1 if fmean(closes[-20:])>fmean(closes) else -1
    actions={k:{} for k in (CARRY,*REFS)}
    if len(names)>=4:
        actions[CARRY]=spread(scores,names)
        actions[MOMENTUM]=spread(mom,names)
        actions[LONG]={c:GROSS/len(names) for c in names}
        actions[TREND]={c:trend[c]*GROSS/len(names) for c in names}
    return actions,scores


def forecast(bars,d):
    i=d*6
    t=START+d*DAY
    history={c:bars[c][i-360:i] for c in ASSETS}
    for c,tail in history.items():
        require_grid(tail,t-60*DAY,t,BAR,c)
    rates={c:[r for x in tail[-42:] for r in x['rates']] for c,tail in history.items()}
    actions,scores=policy(history,rates)
    point=dict(asof=t,last_label=t,policies=actions,scores=scores)
    point['id']=digest(point)[:20]
    return point


def parity():
    import basket_data
    full=basket_data.read()
    prior=load(TRACE)
    if digest(prior)!=json.loads(REPORT.read_text())['record']:
        raise ValueError('original study trace mismatch')
    for old in prior['predictions']:
        point=forecast(full,old['day'])
        if any(point['policies'][name]!=old['policies'][name] for name in (CARRY,*REFS)):
            raise ValueError('specification drift')
    if len(prior['predictions'])!=52:
        raise ValueError('expected complete comparison')
    print('Matched portfolio weights for all five policies over 52 original weeks')


def register():
    if any(f.exists() for f in (PLAN,WORK,RESULT,PRICES,EVENTS)):
        raise FileExistsError('earlier window already requested')
    parity()
    spec=design()
    t=now()
    write(PLAN,canonical(dict(spec=spec,created=t,id=digest([spec,t]))).encode())
    print(plan()['id'],datetime.fromtimestamp(t/1000,UTC).isoformat())


def plan():
    p=json.loads(PLAN.read_text())
    if p['spec']!=design() or p['id']!=digest([p['spec'],p['created']]):
        raise ValueError('earlier study registration changed')
    return p


def validate(bars):
    if set(bars)!=set(ASSETS):
        raise ValueError('unexpected market universe')
    for c in ASSETS:
        require_grid(bars[c],BEGIN,START,BAR,c)
        for x in bars[c]:
            if (not all(isfinite(x[k]) for k in 'ohlcv') or x['v']<0 or
                    not 0<x['l']<=min(x['o'],x['c'])<=max(x['o'],x['c'])<=x['h']):
                raise ValueError('invalid candle')
            if (len(x['rates'])!=(4 if x['t']>=RATE_START else 0) or
                    any(r is None or not -.005<=r<=.005 for r in x['rates'])):
                raise ValueError('incomplete funding history')
    if START!=TEST+196*DAY or TEST!=BEGIN+70*DAY:
        raise ValueError('overlapping research windows')


def collect():
    p=plan()
    if PRICES.exists():
        raise FileExistsError('earlier history already collected')
    bars={}
    for c in ASSETS:
        path=WORK/(c+'.gz')
        if not path.exists():
            save(path,market.candles(c,BEGIN,START))
        bars[c]=load(path)
        require_grid(bars[c],BEGIN,START,BAR,c)
        print(c,'earlier candles',len(bars[c]),flush=True)
    rates={c:{} for c in ASSETS}
    for t in range(RATE_START,START,480*HOUR):
        end=min(START,t+480*HOUR)
        for c in ASSETS:
            path=WORK/f'{c}-{t}.gz'
            if not path.exists():
                save(path,market.funding(c,t+HOUR,end+HOUR))
            batch=load(path)
            require_grid(batch,t+HOUR,end+HOUR,HOUR,c)
            for x in batch:
                rates[c][x['t']]=x['rate']
        print('Through',datetime.fromtimestamp(end/1000,UTC).date(),sum(map(len,rates.values())),flush=True)
    for c in ASSETS:
        for x in bars[c]:
            x['rates']=([rates[c][x['t']+i*HOUR] for i in (1,2,3,4)] if x['t']>=RATE_START else [])
    validate(bars)
    save(PRICES,dict(study=p['id'],sha256=digest(bars),bars=bars,downloaded=now()))
    print('Earlier history',digest(bars))


def evaluate(bars,p):
    validate(bars)
    points={d:forecast(bars,d) for d in range(FIRST,0,7)}
    runs=[]
    trace={}
    audits={}
    for name,stress in [(c,1) for c in (CARRY,*REFS)]+[(CARRY,2)]:
        s,events=simulate(bars,points,name,FIRST,0,stress)
        if len(s['daily'])!=196 or s['curve'][0]['t']!=TEST or s['curve'][-1]['t']!=START:
            raise ValueError('test clock mismatch')
        key=name if stress==1 else 'Double costs'
        audits[key]=dict(**verify(events,s,PRECISION,stress),sha256=digest(events))
        if key==CARRY:
            trace=events
        runs.append(s)
    base=runs[0]
    high=runs[-1]
    episodes,contribution=attribution(trace,base)
    rest=base['net']*10000-max((e['net'] for e in episodes),default=0.)
    ci={r['name']:lower_bound([x-y for x,y in zip(base['daily'],r['daily'],strict=True)],p['spec']['inference'])
        for r in runs[1:-1]}
    checks=dict(positive=base['net']>0 and base['trades']>=20,
                stress=high['net']>0,stable=all(not r['halt'] and not r['breaches'] for r in (base,high)),
                covered=all(r['volume']['unsupported']==0 for r in runs),
                lead=base['sharpe']>max(r['sharpe'] for r in runs[1:-1]),
                lower_bounds=min(ci.values())>0,concentration=rest>0)
    log=dict(points=list(points.values()),fills_and_marks=trace,positions=episodes)
    summary=dict(plan=p['id'],data=digest(bars),audit=audits,events=digest(log),rows=runs[:-1],stress=high,
                 per_asset=contribution,excluding_best_usd=rest,lower=ci,checks=checks,first=TEST,end=START,
                 research_pass=all(checks.values()),approved_for_trading=False)
    return summary,log


def run():
    p=plan()
    parity()
    data=load(PRICES)
    if data['sha256']!=digest(data['bars']) or data['study']!=p['id'] or data['downloaded']<=p['created']:
        raise ValueError('earlier input mismatch')
    result,trace=evaluate(data['bars'],p)
    if RESULT.exists() or EVENTS.exists():
        if RESULT.read_text()!=canonical(result) or digest(load(EVENTS))!=result['events']:
            raise ValueError('prior result mismatch')
    else:
        save(EVENTS,trace)
        write(RESULT,canonical(result).encode())
    for s in result['rows']+[result['stress']]:
        print({k:v for k,v in s.items() if k not in ('curve','daily')})
    print(result['checks'],result['lower'],result['excluding_best_usd'])
    return result


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif sys.argv[1:]==['collect']:
        collect()
    elif not sys.argv[1:]:
        run()
    else:
        raise SystemExit('usage: python3 research/funding/funding_transfer.py [register|collect]')
