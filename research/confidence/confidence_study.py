"""Replay the incumbent's conditional forecasts and one abstention policy offline."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from collections import defaultdict
from random import Random
from hashlib import sha256
import json
import sys

import cohort
import confidence as c
import evaluation
from history import (HOUR, DAY, BAR, COINS, ROOT, EVIDENCE, now, load, save, digest, write,
                     canonical, require_grid)
from model import signals, BENCH
from research import compact, interval

PLAN = EVIDENCE/'confidence-plan.json'
RESULT = EVIDENCE/'confidence-result.json'
TRACE = EVIDENCE/'confidence-trace.json.gz'
SEED = EVIDENCE/'confidence-seed.json'
FILES = ('history.json.gz','hourly.json.gz','hourly-replay.json','transfer-prices.json.gz',
         'transfer-result.json','selection.json','prospective.json')
CODE = ('confidence.py','confidence_study.py','model.py','research.py','evaluation.py','risk.py')
TEST = 'Probability veto'
TREND, LONG = 'Capped trend', 'Capped long'
PAIRS = (COINS, ('SOL','XRP'))
DRAWS = 4000


def design():
    return dict(study='Cost-aware 24h calibration v1', family=c.FAMILY,
                code={p:digest((ROOT/p).read_text()) for p in CODE},
                inputs={p:sha256((EVIDENCE/p).read_bytes()).hexdigest() for p in FILES},
                source='Reused research samples. No independent release evidence.',
                bands=c.THRESHOLDS, prior=c.PRIOR, calibration_days=c.WINDOW,
                outcome='04 UTC open to next 04 UTC close. Two fills, fee and slippage each side, 24 rates.',
                trade_fee=c.FEE, slip=c.SLIPPAGE, assets=PAIRS,
                reference='BTC/ETH trailing Laplace-smoothed hit rate on active scores',
                train='Fit on BTC/ETH d-181 through d-2 only. Apply to both pairs on date d.',
                test='159 complete forecast days. 160-day portfolio includes final truncated exposure.',
                rule='Keep the existing target only for probability > .50 and mean net > 0. No new trades on abstentions.',
                comparison=[c.FAMILY,TREND,LONG,'Cash'], uncertainty=dict(block=7,draws=DRAWS,seed=71341),
                diagnostics=['Brier improvement over reference','strong minus weakest active net',
                             'kept signals','portfolio base and double costs'],
                forward=dict(start=cohort.protocol()['start'], days=90, issue='04:00 to before 04:05 UTC',
                             price='first logged midpoint from 04:05 to 04:08 UTC', coverage=.99),
                deployment='Observation only. Candidate cannot change the operating accounts.')


def register():
    if any(p.exists() for p in (PLAN,SEED,TRACE,RESULT)):
        raise FileExistsError('confidence study already registered')
    spec = design()
    payload = dict(created=now(),spec=spec)
    write(PLAN,canonical(dict(payload,id=digest(payload))).encode())
    print('Study configuration recorded', digest(payload))


def protocol():
    cfg = json.loads(PLAN.read_text())
    c.check(cfg['id']==digest(dict(created=cfg['created'],spec=cfg['spec']))
            and digest(cfg['spec'])==digest(design()), 'confidence protocol changed')
    return cfg


def bootstrap(rows):
    """Sample entire days in blocks so both legs always travel together."""
    days = defaultdict(list)
    for x in rows:
        days[x['day']].append(x)
    grid = sorted(days)
    c.check(len(grid)==159 and all(b-a==DAY for a,b in zip(grid,grid[1:]))
            and all(len(d)==2 for d in days.values()), 'incomplete paired days')
    totals = []
    for day in grid:
        xs = days[day]
        score = [(x['baseline']-x['win'])**2-(x['probability']-x['win'])**2
                 for x in xs if x['band']]
        strong = [x['net'] for x in xs if x['band']==3]
        weak = [x['net'] for x in xs if x['band']==1]
        totals.append((sum(score),len(score),sum(strong),len(strong),sum(weak),len(weak)))
    rng = Random(71341)
    gain, spread = [], []
    for _ in range(DRAWS):
        ids = [rng.randrange(len(grid)) for _ in range((len(grid)+6)//7)]
        sample = [totals[(ids[i//7]+i%7)%len(grid)] for i in range(len(grid))]
        g,n,a,m,b,k = (sum(col) for col in zip(*sample))
        if n:
            gain.append(g/n)
        if m and k:
            spread.append(a/m-b/k)
    def ci(x):
        if len(x) != DRAWS:
            return None
        x.sort()
        return [x[DRAWS//40],x[-DRAWS//40-1]]
    return dict(improvement_95=ci(gain),strong_minus_weak_95=ci(spread),
                valid_draws=[len(gain),len(spread)])


def market_data(transfer):
    assets = PAIRS[transfer]
    report = json.loads((EVIDENCE/('transfer-result.json' if transfer else 'hourly-replay.json')).read_text())
    if transfer:
        raw = load(EVIDENCE/'transfer-prices.json.gz')
        c.check(digest(raw)==report['sha256'], 'transfer data changed')
        data = {s:raw[a]['history'] for s,a in zip(COINS,assets)}
        hourly = {s:raw[a]['hourly'] for s,a in zip(COINS,assets)}
        cut = 400
    else:
        data, hourly = load(), load(EVIDENCE/'hourly.json.gz')
        c.check(digest(data)==report['data_sha256'] and digest(hourly)==report['hourly_sha256'],
                'market data changed')
        cut = 640
    for slot in COINS:
        require_grid(data[slot],report['start']-cut*DAY,report['end'],BAR,slot)
        require_grid(hourly[slot],report['start'],report['end'],HOUR,slot)
        for i,row in enumerate(hourly[slot]):
            parent = data[slot][cut*6+i//4]
            c.check(len(parent['rates'])==4, 'incomplete funding')
            row['rates'] = [parent['rates'][i%4]]
    return report,data,hourly,cut


def observation(bars, i, count, side):
    window = bars[i:i+count]
    c.check(len(window)==count and count in (6,24), 'incomplete forecast horizon')
    period = DAY//count
    start = window[0]['t']
    c.check(start%DAY==BAR, 'wrong execution hour')
    require_grid(window,start,start+DAY,period,'label')
    c.check(all(len(bar['rates'])==period//HOUR for bar in window), 'wrong hourly grouping')
    rates = [(r,bar['c']) for bar in window for r in bar['rates']]
    return c.label(side,window[0]['o'],window[-1]['c'],rates)


def initial_labels(data, forecasts):
    # Four-hour closing proxies for pretest training. The last training label
    # crosses the test boundary. fit() excludes it until the second test day.
    rows = []
    first = data[COINS[0]][0]['t']
    neutral = c.fit([],first)
    for d in range(400,640):
        for coin in COINS:
            p = c.predict(forecasts[d][c.FAMILY],coin,neutral)
            y = observation(data[coin],6*d+1,6,p['side'])
            rows.append(dict(day=first+d*DAY,coin=coin,band=p['band'],net=y['net']))
    return rows


def compare(transfer, hourly, fc, report):
    def simulate(name,stress=1.):
        precision = dict(zip(COINS,(2,0))) if transfer else None
        return evaluation.simulate(hourly,fc,name,0,160,stress=stress,per_day=24,decimals=precision)
    runs = [simulate(n) for n in (TEST,c.FAMILY,TREND,LONG,'Cash')]
    c.check(digest(runs[1])==digest(report['rows'][0]), 'incumbent differs from frozen replay')
    stress = [simulate(r['name'],2.) for r in runs]
    delta = [a-b for a,b in zip(runs[0]['daily'],runs[1]['daily'],strict=True)]
    return dict(rows=[compact(r) for r in runs],stress=[compact(r) for r in stress],
                excess_vs_incumbent_95=interval(delta))


def run():
    cfg = protocol()
    samples, strategies = {}, {}
    training, fitted = [], {}
    for transfer,assets in enumerate(PAIRS):
        report, data, hourly, cut = market_data(transfer)
        forecasts = dict(signals(data,400,cut+159))
        if not transfer:
            training = initial_labels(data,forecasts)
        fc, rows = {}, []
        for i in range(160):
            day = report['start'] + i*DAY
            if not transfer:
                fitted[day] = c.fit(training,day)
            params = fitted[day]
            m = forecasts[cut+i]
            target, legs = m[c.FAMILY], {}
            for slot,asset in zip(COINS,assets):
                estimate = c.predict(target,slot,params)
                fraction = estimate['fraction'] if estimate['eligible'] else 0.
                legs[slot] = dict(fraction=fraction)
                if i==159:
                    continue  # last day ends before its 24-hour label can settle
                y = observation(hourly[slot],24*i+4,24,estimate['side'])
                row = dict(estimate,**y,coin=asset,day=day)
                rows.append(row)
                if not transfer:
                    training.append(dict(day=day,coin=asset,band=row['band'],net=y['net']))
            fc[i] = {c.FAMILY:target,TEST:dict(legs=legs),TREND:m[BENCH[1]],LONG:m[BENCH[0]],
                     'Cash':m['Cash']}
        name = '/'.join(assets)
        samples[name] = rows
        strategies[name] = dict(**c.summary(rows),**bootstrap(rows),
                                portfolio=compare(transfer,hourly,fc,report))
    # Take only past labels. The last incomplete forecast is never filled in later.
    start = cfg['spec']['forward']['start']
    seed = dict(plan=cfg['id'],start=start,days=cfg['spec']['forward']['days'],
                core=cfg['spec']['code']['confidence.py'],family=c.FAMILY,
                rows=[x for x in training if x['day']>=start-(c.WINDOW+1)*DAY])
    seed['id'] = digest(seed)
    result = dict(plan=cfg['id'],start=report['start'],end=report['end'],
                  prior=c.PRIOR,trace=digest(samples),seed=seed['id'],groups=strategies,
                  fresh_sample=False,trading_enabled=False)
    for path,payload in ((TRACE,samples),(RESULT,result),(SEED,seed)):
        if path.exists():
            original = load(path) if path==TRACE else json.loads(path.read_text())
            c.check(canonical(original)==canonical(payload), f'{path.name} replay changed')
        elif path==TRACE:
            save(path,payload)
        else:
            write(path,canonical(payload).encode())
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif not sys.argv[1:]:
        run()
    else:
        raise SystemExit('Use confidence_study.py to replay the registered experiment.')
