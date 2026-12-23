"""Corrected next-open risk exits. Reuse the original frozen family, never re-select."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import json
import math
import statistics as st
from history import HOUR, BAR, COINS, EVIDENCE, canonical, digest, load, save, write
from model import BENCH, HOLDOUT, signals
from research import PLAN, REPORT, SLIPPAGE, compact, interval
from risk import INITIAL, FEE, account, settle, post_fill, portfolio, monitor, clip

CORRECTION = EVIDENCE / "corrected.json"
AUDIT = EVIDENCE / "corrected-replay.json.gz"


def simulate(data, forecasts, name, first, last, *, stress=1., audit=None, per_day=6, decimals=None):
    """Daily decisions delayed to 04 UTC, 4h accounting, held inventory at funding.
    Charge both sides incl terminal liquidation. Raw benchmarks have no stops.
    """
    a = account()
    decimals = decimals or {'BTC':5,'ETH':4}
    step = 24*HOUR//per_day
    bars = data[COINS[0]]
    curve = [dict(t=bars[first*per_day]['t'], equity=INITIAL)]
    returns, drawdown, completed, turnover, stopped = [], 0., 0, 0., 0
    baseline = name in BENCH

    pending_exit = None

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

    for i in range(first*per_day,last*per_day):
        t = bars[i]['t']
        d, block = divmod(i,per_day)
        op = {c:data[c][i]['o'] for c in COINS}
        cl = {c:data[c][i]['c'] for c in COINS}
        stop = None if baseline else monitor(a,t,op)
        stop = stop or pending_exit
        if stop:
            stopped += 1
        if block==per_day//6 or stop:
            plan = forecasts[d][name]
            equity = portfolio(a,op)['equity']
            if audit is not None:
                audit.append(dict(t=t,action="decision",model=plan,stop=stop))
            for c in COINS:
                target = 0. if stop else plan['legs'][c]['fraction'] * equity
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
                        delta = clip(a,op,c,target,decimals[c])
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
        if i==last*per_day-1:
            for c in COINS:
                execute(c,-a['pos'][c]['qty'],cl[c],t+step)
        if not baseline:
            stop_at_close = monitor(a,t+step-1,cl)
            # Preserve a breach through UTC rollover and partial reductions.
            still_open = any(p['qty'] for p in a['pos'].values())
            pending_exit = (stop_at_close or stop) if still_open else None
        m = portfolio(a,cl)
        drawdown = max(drawdown,m['drawdown'])
        a['peak'] = max(a['peak'],m['equity'])
        if block==per_day-1:
            returns.append(m['equity']/curve[-1]['equity']-1)
            curve.append(dict(t=t+step,equity=m['equity']))
    if audit is not None and per_day==24:
        audit.sort(key=lambda r:r['t'])
    pnl = a['cash'] - INITIAL
    sigma = st.stdev(returns) if len(returns)>1 else 0.
    return dict(name=name,net=pnl/INITIAL,sharpe=st.fmean(returns)*math.sqrt(365)/sigma if sigma else 0.,
                drawdown=drawdown,trades=completed,expectancy=pnl/completed if completed else None,
                turnover=turnover,fees=a['fees'],slippage=a['slippage'],funding=a['funding'],
                stopped_bars=stopped,halt=a['halt'],curve=curve,daily=returns)


def run():
    data = load()
    raw = json.loads(REPORT.read_text())
    plan = json.loads(PLAN.read_text())
    if digest(plan)!=raw['plan_sha256'] or digest(data)!=raw['data_sha256']:
        raise ValueError('historical lock changed')
    first = plan['cut']
    end = first + HOLDOUT
    fc = dict(signals(data,first,end-1))
    family = plan['selected']
    trace = []
    s = simulate(data,fc,family,first,end,audit=trace)
    stress = compact(simulate(data,fc,family,first,end,stress=2.))
    ci = interval(s['daily'])
    checks = dict(positive_net=(s['expectancy'] or 0)>0,
                  beats_benchmarks=s['sharpe']>max(r['sharpe'] for r in raw['rows'][1:]),
                  twenty_round_trips=s['trades']>=20,stress_profitable=stress['net']>0,
                  positive_lower_bound=ci[0]>0,no_halt=not s['halt'],fresh_sample=False)
    result = dict(raw,rows=[s,*raw['rows'][1:]],stress=stress,checks=checks,passed=False,
        mean_daily_95=ci,audit_sha256=digest(trace),original_sha256=digest(raw),
        note="Corrected replay of the same holdout. The original simulation missed a daily stop across UTC midnight.")
    if CORRECTION.exists():
        if CORRECTION.read_text()!=canonical(result) or digest(load(AUDIT))!=digest(trace):
            raise ValueError('corrected replay mismatch')
    else:
        save(AUDIT,trace)
        write(CORRECTION,canonical(result).encode())
    print('Corrected',compact(s),'stress',stress,'CI',ci)
    print('Blocked',[(x['t'],x['stop']) for x in trace if x.get('stop')][:10])


if __name__=='__main__':
    run()
