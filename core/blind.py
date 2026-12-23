"""Single backward-in-time check on disjoint dates. No choice of models on this window."""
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
from statistics import fmean
import sys

from challenger import generate, NAME, WARM, PRIOR, EXPERTS
from evaluation import simulate
from history import (ROOT, DAY, HOUR, COINS, EVIDENCE, canonical, digest, write,
                     require_grid, load, save, now)
from model import BENCH
from research import compact, interval, SLIPPAGE
from risk import FEE
import market

FIRST = 1687219200000
END = 1725148800000
BEGIN = FIRST+WARM*DAY
N = (END-FIRST)//DAY
PLAN = EVIDENCE/'early-protocol.json'
PRICES = EVIDENCE/'early-history.json.gz'
REPORT = EVIDENCE/'early-report.json'
TRACE = EVIDENCE/'early-trace.json.gz'
MATCHED = ('Capped long','Capped trend')


def spec():
    code = {p:digest((ROOT/p).read_text()) for p in
            ('challenger.py','blind.py','evaluation.py','risk.py','research.py','market.py')}
    return dict(first=FIRST,end=END,start_test=BEGIN,symbols=COINS,name=NAME,bar_hours=8,
        prior=PRIOR,experts=EXPERTS,fee=FEE,slippage=SLIPPAGE,controls=BENCH+MATCHED,code=code,
        thresholds=['positive net','20 round trips','higher Sharpe than every control',
                    'positive 95% lower bound for daily mean','profitable under doubled costs',
                    'no risk halt under base and stress','positive lower bound vs capped trend'],
        scope='Temporal disjointness only. Earlier period than the development series. No promotion.')


def check():
    lock = json.loads(PLAN.read_text())
    if digest(lock['spec'])!=digest(spec()):
        raise ValueError('trial definition changed')
    return digest(lock)


def bars(coin):
    step = 8*HOUR
    out = []
    for start in range(FIRST,END,450*step):
        stop = min(END,start+450*step)
        page = market._info(dict(type='candleSnapshot',req=dict(coin=coin,interval='8h',
                               startTime=start,endTime=stop-1)))
        for row in page:
            t = row['t']
            if row['s']!=coin or row['i']!='8h' or row['T']!=t+step-1:
                raise ValueError('unexpected candle identity')
            if not start<=t<stop:
                continue
            b = {k:market._number(row[k],positive=k!='v') for k in 'ohlcv'}
            if not b['l']<=min(b['o'],b['c'])<=max(b['o'],b['c'])<=b['h'] or b['v']<0:
                raise ValueError('candle geometry')
            out.append(dict(b,t=t))
    require_grid(out,FIRST,END,step,coin)
    return out


def collect():
    check()
    if PRICES.exists():
        raise ValueError('sample already locked')
    cache = ROOT.parents[1]/'work'/'early-pages'
    series = {}
    for coin in COINS:
        series[coin] = bars(coin)
        settled = []
        for start in range(FIRST,END,480*HOUR):
            end = min(END,start+480*HOUR)
            file = cache/f'{coin}-{start}-{end}.gz'
            if not file.exists():
                save(file,market.funding(coin,start+HOUR,end+HOUR))
            rates = load(file)
            require_grid(rates,start+HOUR,end+HOUR,HOUR,coin)
            settled.extend(x['rate'] for x in rates)
        for i,b in enumerate(series[coin]):
            b['rates'] = settled[8*i:8*i+8]
        print(coin,len(series[coin]),len(settled),flush=True)
    save(PRICES,series)
    print('Saved',digest(series))


def controls(data,d):
    # Same information cutoff as the learned rule, through 16:00 on day d-1.
    weights = {}
    for c in COINS:
        daily = [data[c][d*3-2-3*k]['c'] for k in range(60)]
        weights[c] = .2 if fmean(daily[:20])>fmean(daily) else -.2
    long = dict(legs={c:dict(fraction=.2) for c in COINS})
    trend = dict(legs={c:dict(fraction=weights[c]) for c in COINS})
    cash = dict(legs={c:dict(fraction=0.) for c in COINS})
    return dict(zip(BENCH+MATCHED,(long,trend,cash,long,trend)))


def run():
    protocol = check()
    data = load(PRICES)
    for c in COINS:
        require_grid(data[c],FIRST,END,HOUR*8,c)
        if not all(len(x['rates'])==8 for x in data[c]):
            raise ValueError('settlement sequence incomplete')
    fc = {d:{NAME:m,**controls(data,d)} for d,m in generate(data,WARM,N).items()}
    trace = []
    main = simulate(data,fc,NAME,WARM,N,per_day=3,audit=trace)
    trace.sort(key=lambda x:x['t'])
    other = [simulate(data,fc,n,WARM,N,per_day=3) for n in BENCH+MATCHED]
    high = simulate(data,fc,NAME,WARM,N,per_day=3,stress=2.)
    ci = interval(main['daily'])
    delta = interval([a-b for a,b in zip(main['daily'],other[-1]['daily'],strict=True)])
    gates = dict(positive_net=main['net']>0,twenty_round_trips=main['trades']>=20,
        beats_controls=main['sharpe']>max(r['sharpe'] for r in other),
        positive_lower_bound=ci[0]>0,stress_profitable=high['net']>0,
        no_halt=not (main['halt'] or high['halt']),paired_improvement=delta[0]>0)
    result = dict(protocol=protocol,history_sha256=digest(data),trace_sha256=digest(trace),
          start=BEGIN,end=END,selected=NAME,rows=[main,*other],mean_daily_95=ci,
          vs_capped_trend_daily_95=delta,stress=compact(high),checks=gates,passed=all(gates.values()))
    if REPORT.exists():
        if REPORT.read_text()!=canonical(result) or digest(load(TRACE))!=digest(trace):
            raise ValueError('early period replay differs')
    else:
        save(TRACE,trace)
        write(REPORT,canonical(result).encode())
    print(canonical([compact(x) for x in result['rows']]))
    print(result['stress'],ci,delta,gates)


if __name__=='__main__':
    if sys.argv[1:]==['lock']:
        if PLAN.exists():
            raise FileExistsError('already locked')
        write(PLAN,canonical(dict(t=now(),spec=spec())).encode())
        print(check())
    elif sys.argv[1:]==['collect']:
        collect()
    elif not sys.argv[1:]:
        run()
    else:
        raise SystemExit('usage: python3 core/blind.py [lock | collect]')
