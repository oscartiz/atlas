"""Secondary cost and intraday risk diagnostic using contemporaneous 1h closes."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from history import COINS, HOUR, EVIDENCE, load, save, digest, require_grid
from research import REPORT
import market
import json

PRICES = EVIDENCE/'hourly.json.gz'


def collect():
    if PRICES.exists():
        raise ValueError('hourly sample already frozen')
    report = json.loads(REPORT.read_text())
    start,end = report['start'],report['end']
    data = {}
    for c in COINS:
        bars = market.candles(c,start,end,interval='1h')
        require_grid(bars,start,end,HOUR,c)
        data[c] = bars
    save(PRICES,data)
    print(digest(data))


if __name__=='__main__':
    collect()


DIAGNOSTIC = EVIDENCE/'hourly-replay.json'
TRACE = EVIDENCE/'hourly-trace.json.gz'


def run():
    from history import canonical, write
    from evaluation import simulate, CORRECTION
    from model import signals, BENCH, HOLDOUT
    from research import compact, interval, PLAN
    frozen = json.loads(CORRECTION.read_text())
    plan = json.loads(PLAN.read_text())
    data = load()
    hourly = load(PRICES)
    start,end = frozen['start'],frozen['end']
    price_hash = digest(hourly)
    first = plan['cut']
    for c in COINS:
        require_grid(hourly[c],start,end,HOUR,c)
        for i,row in enumerate(hourly[c]):
            src = data[c][first*6+i//4]
            row['rates'] = [src['rates'][i%4]]
            if i%4==3 and abs(row['c']/src['c']-1)>.0001:
                raise ValueError('4h and 1h data mismatch')
    fc = {d-first:x for d,x in signals(data,first,first+HOLDOUT-1)}
    family = plan['selected']
    audit = []
    s = simulate(hourly,fc,family,0,HOLDOUT,audit=audit,per_day=24)
    rows = [s]+[simulate(hourly,fc,n,0,HOLDOUT,per_day=24) for n in BENCH]
    high = compact(simulate(hourly,fc,family,0,HOLDOUT,stress=2,per_day=24))
    ci = interval(s['daily'])
    checks = dict(positive_net=(s['expectancy'] or 0)>0,beats_benchmarks=s['sharpe']>max(
        r['sharpe'] for r in rows[1:]),twenty_round_trips=s['trades']>=20,
        stress_profitable=high['net']>0,positive_lower_bound=ci[0]>0,no_halt=not s['halt'],
        fresh_sample=False)
    result = dict(frozen,rows=rows,checks=checks,stress=high,mean_daily_95=ci,
        hourly_sha256=price_hash,audit_sha256=digest(audit),corrected_sha256=digest(frozen),
        note="Same historical sample, corrected UTC stop logic and hourly monitoring. Funding uses hourly perp closes as oracle proxies. Fresh validation required.")
    if DIAGNOSTIC.exists():
        if canonical(result)!=DIAGNOSTIC.read_text() or digest(load(TRACE))!=digest(audit):
            raise ValueError('hourly audit mismatch')
    else:
        save(TRACE,audit)
        write(DIAGNOSTIC,canonical(result).encode())
    print('Hourly diagnostic',compact(s),'stress',high,'CI',ci)
    print('Controls',[compact(x) for x in rows[1:]])
