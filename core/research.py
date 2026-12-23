"""Nested chronological evaluation. Validation has no visibility of the final window."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import math
import random
import statistics as st
from dataclasses import asdict

from history import (HOUR, DAY, BAR, COINS, CORPUS, EVIDENCE, ROOT, load, digest, write,
                     canonical, save, require_grid)
from model import PRIORS, BENCH, WARMUP, FOLDS, VALID, HOLDOUT, VERSION, signals
from risk import INITIAL, FEE, LIMITS, account, settle, post_fill, portfolio, monitor, clip

PLAN = EVIDENCE / "selection.json"
REPORT = EVIDENCE / "holdout.json"
TRACES = EVIDENCE / "replay.json.gz"
SLIPPAGE = .00030


def code_id():
    return digest({p: (ROOT/p).read_text() for p in
                   ('model.py', 'risk.py', 'research.py')})


def interval(returns):
    """Circular moving-block bootstrap of mean daily return, conditional on selected policy."""
    rng = random.Random(90210)
    n = len(returns)
    samples = []
    for _ in range(2000):
        indices = [rng.randrange(n) for _ in range(math.ceil(n/7))]
        samples.append(st.fmean(returns[(i+j)%n] for i in indices for j in range(7))
                       if n%7==0 else sum(returns[(indices[q//7]+q%7)%n] for q in range(n))/n)
    samples.sort()
    return [samples[50],samples[1949]]


def simulate(data, forecasts, name, first, last, *, stress=1., audit=None):
    """Daily decisions delayed to 04 UTC, 4h accounting, held inventory at funding.
    Charge both sides incl terminal liquidation. Raw benchmarks have no stops.
    """
    a = account()
    bars = data[COINS[0]]
    curve = [dict(t=bars[first*6]['t'], equity=INITIAL)]
    returns, drawdown, completed, turnover, stopped = [], 0., 0, 0., 0
    baseline = name in BENCH

    def execute(c, change, price, t):
        nonlocal completed, turnover
        if not change:
            return
        p = a['pos'][c]
        if p['qty'] and (abs(p['qty']+change)<1e-11 or p['qty']*(p['qty']+change)<0):
            completed += 1
        fill = price*(1+math.copysign(SLIPPAGE*stress,change))
        row = post_fill(a,c,change,fill,price,FEE*stress)
        turnover += abs(change*fill)
        if audit is not None:
            audit.append(dict(t=t,action='fill',**row))

    for i in range(first*6,last*6):
        t = bars[i]['t']
        d, block = divmod(i,6)
        op = {c:data[c][i]['o'] for c in COINS}
        cl = {c:data[c][i]['c'] for c in COINS}
        stop = None if baseline else monitor(a,t,op)
        if stop:
            stopped += 1
        if block==1 or stop:
            plan = forecasts[d][name]
            equity = portfolio(a,op)['equity']
            if audit is not None:
                audit.append(dict(t=t,action="decision",model=plan,stop=stop))
            for c in COINS:
                target = plan['legs'][c]['fraction'] * equity
                old = a['pos'][c]['qty']
                if baseline:
                    if name==BENCH[0] and d!=first:
                        continue
                    if old*target>0:
                        continue
                    execute(c,target/op[c]-old,op[c],t)
                else:
                    # Daily reversals close first. Both sides pay all costs.
                    for _ in range(2):
                        delta = clip(a,op,c,target,5 if c=='BTC' else 4)
                        if not delta:
                            break
                        execute(c,delta,op[c],t)
                        if a['pos'][c]['qty'] or not target or stop:
                            break
        for c in COINS:
            # Historical oracle unavailable. Use the bar close as notional proxy.
            for h, rate in enumerate(data[c][i]['rates'],1):
                cost = settle(a,c,rate,cl[c])
                if audit is not None and cost:
                    audit.append(dict(t=t+h*HOUR,action="funding",coin=c,usd=cost))
        if i==last*6-1:
            for c in COINS:
                execute(c,-a['pos'][c]['qty'],cl[c],t+BAR)
        if not baseline:
            monitor(a,t+BAR-1,cl)
        m = portfolio(a,cl)
        drawdown = max(drawdown,m['drawdown'])
        a['peak'] = max(a['peak'],m['equity'])
        if block==5:
            returns.append(m['equity']/curve[-1]['equity']-1)
            curve.append(dict(t=t+BAR,equity=m['equity']))
    pnl = a['cash'] - INITIAL
    sigma = st.stdev(returns) if len(returns)>1 else 0.
    return dict(name=name,net=pnl/INITIAL,sharpe=st.fmean(returns)*math.sqrt(365)/sigma if sigma else 0.,
                drawdown=drawdown,trades=completed,expectancy=pnl/completed if completed else None,
                turnover=turnover,fees=a['fees'],slippage=a['slippage'],funding=a['funding'],
                stopped_bars=stopped,halt=a['halt'],curve=curve,daily=returns)


def compact(row):
    return {k:v for k,v in row.items() if k not in ('daily','curve')}


def select(data):
    cut = WARMUP+FOLDS*VALID
    # Physical slice upstream of feature construction and execution.
    dev = {c:data[c][:cut*6] for c in COINS}
    fc = dict(signals(dev,WARMUP,cut-1))
    scores = []
    for family in PRIORS:
        folds = [compact(simulate(dev,fc,family,d,d+VALID)) for d in range(WARMUP,cut,VALID)]
        sr = [max(-4,min(4,x['sharpe'])) for x in folds]
        score = .5*st.median(sr)+.5*st.fmean(sr)-.25*st.pstdev(sr)
        score -= 10*max(r['drawdown'] for r in folds)+sum(2 for r in folds if r['halt'])
        if sum(r['trades'] for r in folds)<15:
            score -= 3
        scores.append(dict(name=family, score=score, folds=folds))
    scores.sort(key=lambda s:-s['score'])
    return dict(selected=scores[0]['name'],version=VERSION,code=code_id(),policy=asdict(LIMITS),
                priors=PRIORS, scores=scores,development_sha256=digest(dev),cut=cut,
                costs=dict(fee=FEE,slippage=SLIPPAGE), benchmarks=BENCH)


def validate(data):
    for c in COINS:
        start = data[COINS[0]][0]['t']
        if start%DAY:
            raise ValueError('non-UTC start')
        require_grid(data[c],start,start+800*DAY,BAR,c)
        if not all(len(r['rates'])==4 for r in data[c]):
            raise ValueError('incomplete hourly settlements')


def evaluate(data, plan):
    first = plan['cut']
    last = first + HOLDOUT
    family = plan['selected']
    fc = dict(signals(data,first,last-1))
    audit = []
    selected = simulate(data,fc,family,first,last,audit=audit)
    rows = [selected]+[simulate(data,fc,n,first,last) for n in BENCH]
    high = compact(simulate(data,fc,family,first,last,stress=2.))
    ci = interval(selected['daily'])
    tests = {
        'positive_net': (selected['expectancy'] or 0)>0,
        'beats_benchmarks': selected['sharpe'] > max(r['sharpe'] for r in rows[1:]),
        'twenty_round_trips': selected['trades']>=20,
        'stress_profitable': high['net']>0,
        'positive_lower_bound': ci[0]>0,
        'no_halt': not selected['halt'],
    }
    return dict(start=selected['curve'][0]['t'],end=selected['curve'][-1]['t'],selected=family,
                rows=rows,passed=all(tests.values()),checks=tests,stress=high,mean_daily_95=ci,
                data_sha256=digest(data),plan_sha256=digest(plan),audit_sha256=digest(audit)),audit


def run():
    data = load(CORPUS)
    validate(data)
    plan = select(data)
    if PLAN.exists() and PLAN.read_text()!=canonical(plan):
        raise RuntimeError("selection differs from lock, reserve a new prospective evaluation")
    if not PLAN.exists():
        write(PLAN,canonical(plan).encode())
    print('Frozen selection',plan['selected'],digest(plan),flush=True)
    report, audit = evaluate(data,plan)
    if REPORT.exists() and REPORT.read_text()!=canonical(report):
        raise RuntimeError('replay differs from frozen report')
    if not REPORT.exists():
        save(TRACES,audit)
        write(REPORT,canonical(report).encode())
    if digest(load(TRACES)) != report['audit_sha256']:
        raise RuntimeError("audit trace mismatch")
    print(canonical([compact(x) for x in report['rows']]))
    print('Stress',report['stress'],'CI',report['mean_daily_95'],report['checks'])


if __name__ == "__main__":
    run()
