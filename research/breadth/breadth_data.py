"""One instrument transfer. Reserve the policy and inputs before public collection."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
import json
from math import isfinite
import sys
import time

import breadth as b
from history import BAR, DAY, HOUR, ROOT, EVIDENCE, canonical, digest, load, now, save, write
import market
from residual_model import check
import residual_search as past

LOTS = dict(BTC=5, TRX=0, kSHIB=0, UNI=1, SEI=0, RUNE=1, ZRO=1, DOT=1, BANANA=1)
FRESH = tuple(LOTS)[1:]
META = EVIDENCE/'breadth-universe.json'
DEV = EVIDENCE/'breadth-development.json'
PLAN = EVIDENCE/'breadth-plan.json'
CACHE = ROOT.parents[1]/'work'/'breadth-pages'
WIRE = EVIDENCE/'breadth-markets.json.gz'
COVERAGE = EVIDENCE/'breadth-coverage.json'
LOCK = EVIDENCE/'breadth-score-lock.json'
RESULT = EVIDENCE/'breadth-results.json'
EVENTS = EVIDENCE/'breadth-events.json.gz'
FILES = (*past.SOURCE, 'breadth.py', 'breadth_data.py')
BOOT = dict(seed=914227, draws=24000, alpha=.05, block_days=28, tests=len(b.REFS))
CASES = (('Base',1,0), ('Double costs',2,0), ('Later entry',1,1))


def design():
    meta = json.loads(META.read_text())
    slots = meta['slots']
    check(len(slots)==50 and all(i==row[2] for i,row in enumerate(slots))
          and [(c,p) for c,p,i,dead in slots[37:] if not dead]==list(LOTS.items())[1:],
          'Unexpected market selection')
    return dict(version=1, code=past.fingerprint(FILES),
        known=past.fingerprint(['evidence/'+x for x in (DEV.name,META.name,'history.json.gz',
            'funding-transfer-data.json.gz','basket-history.json.gz','residual-markets.json.gz',
            'spread-history.json.gz','leg-history.json.gz')]),
        candidate=b.NAME, comparisons=list(b.REFS), lots=LOTS, fresh=list(FRESH),
        start=past.START, first_rate=past.RATES+HOUR, evaluation=past.TEST, end_exclusive=past.END,
        discovery='The binary majority benchmark beat the graded breadth hypothesis on both prior groups on daily Sharpe. It beat the other references in one group and trailed the funding spread on the other. Their dates and general market moves were already seen.',
        choice='Next eight active native contracts starting at slot 37. No substitutions. BTC is an inert calendar column for the existing engine and has no vote, filter or allocation. Current listing status creates survivor bias.',
        rule='Each Sunday at midnight UTC use 60 days of closed four-hour bars. Require at least four names at or above $2m mean daily volume from seven days of close times units. If more than half have mean last 20 daily closes below mean last 60, short all eligible markets. Otherwise hold cash. Weight by inverse sample volatility of last 56 daily log returns with 1.5% floor. Start at 12% gross and only reduce until trailing basket standard deviation is at most 0.30% per day.',
        execution='Submit simulated targets at 04 UTC using 0.995 sizing, $10000 initial equity, observed quantity precision, 4.5 bp fee and 10 bp adverse impact each way. Hourly funding on held quantity at enclosing 4h close proxy. Full terminal liquidation. Existing basket risk rules on all policies, daily 2% and persistent drawdown 8%, 0.5x and $4600 gross limits.',
        cases=[list(x) for x in CASES], sensitivity='All policies at doubled costs and separately at 08 UTC. Full base reruns without each new market in turn. No portfolio optimization.',
        inference=BOOT, statistic='Mean daily return excess over each reference on aligned dates, one-sided circular 28-day percentile bound with alpha divided by nine. Positive daily Sharpe above every reference required separately. Cash convention zero. Controls include short and exposure-matched alternatives.',
        checks=['complete original grid and no rate conflicts','positive base net and mean closed-position P&L',
            'at least 20 completed episodes','positive net with double costs and later execution',
            'no persistent halt, exposure breach or fills beyond whole-bar volume on all three candidate paths',
            'positive net on at least three of four consecutive 26-week blocks',
            'positive total profit after subtracting best episode','positive in all eight omission replays',
            'positive Sharpe above all nine references','each adjusted lower bound above zero'],
        data_policy='Require every candle and hourly funding event. Retain original wire times and amounts. Any missing value or absolute hourly rate above 0.005 disqualifies the study. No imputation. If incomplete, allow only descriptive final 52 weeks when complete with 70 warmup days. For out-of-cap rates run diagnostics at signed cap, zero and opposite cap. No inference or qualification for either failure. Never change dates or replace names based on performance.',
        earlier='Report the same unmodified signal separately on both previously seen 39 week panels using their native 8h clocks and costs. No model changes, no effect on selection.',
        restrictions='One test on an overlapping calendar. No paper credit, auto-promotion or authority to trade.')


def register():
    check(not any(f.exists() for f in (PLAN, CACHE, WIRE, COVERAGE, LOCK, RESULT, EVENTS)),
          'Collection already started')
    spec = design()
    t = now()
    with PLAN.open('x') as out:
        out.write(canonical(dict(created=t, design=spec, id=digest([t,spec]))))
    print('Registered', registered()['id'],datetime.fromtimestamp(t/1000,UTC))


def registered():
    row = json.loads(PLAN.read_text())
    check(row['design']==design() and row['created']>=json.loads(META.read_text())['recorded']
          and row['id']==digest([row['created'],row['design']]), 'Changed precollection registration')
    return row


@contextmanager
def budget():
    path = CACHE/'requests.json'
    def reserve(weight):
        check(weight in (104,45), 'Unsupported data request')
        while True:
            stamp = now()
            prior = json.loads(path.read_text()) if path.exists() else []
            recent = [x for x in prior if stamp-x[0] < 61000]
            if sum(w for _,w in recent)+weight<=950:
                write(path,canonical([*recent,(stamp,weight)]).encode())
                return
            time.sleep(max(.05,(recent[0][0]+61010-stamp)/1000))
    old = market._reserve
    market._reserve = reserve
    try:
        yield
    finally:
        market._reserve = old


def examine(bars, rates):
    check(set(bars)==set(rates)==set(FRESH),'Incorrect market set')
    summaries, conflicts = {}, []
    for c in FRESH:
        rows = bars[c]
        previous = -1
        for x in rows:
            check(type(x['t']) is int and past.START<=x['t']<past.END and x['t']%BAR==0
                  and x['t']>previous and all(type(x[k]) in (float,int) and isfinite(x[k]) for k in 'ohlcv')
                  and 0<x['l']<=min(x['o'],x['c'])<=max(x['o'],x['c'])<=x['h'] and x['v']>=0,
                  'Invalid candle')
            previous = x['t']
        seen = set()
        largest = latest = 0
        previous = -1
        for x in rates[c]:
            stamp = x['time']
            t = (stamp+HOUR//2)//HOUR*HOUR
            rate = Decimal(x['fundingRate'])
            check(x['coin']==c and type(stamp) is int and past.RATES<t<=past.END and
                  t>previous and rate.is_finite() and abs(rate)<=1, 'Invalid scheduled event')
            previous = t
            seen.add(t)
            largest = max(largest,abs(stamp-t))
            if t>=past.TEST and (t-past.TEST)%(7*DAY)==0 and t<past.END:
                latest = max(latest, stamp-t)
            if abs(rate)>Decimal('.005'):
                conflicts.append(dict(coin=c, hour=t, reported=x))
        missing_c = sorted(set(range(past.START,past.END,BAR))-{x['t'] for x in rows})
        missing_f = sorted(set(range(past.RATES+HOUR,past.END+HOUR,HOUR))-seen)
        summaries[c] = dict(candles=len(rows), rates=len(seen), missing_candles=len(missing_c),
                            missing_rates=len(missing_f), last_missing_bar=max(missing_c,default=0),
                            last_missing_rate=max(missing_f,default=0), max_lag_ms=largest,
                            latest_sunday_ms=latest, checksum=digest([rows,rates[c]]))
    full = all(not (s['missing_candles'] or s['missing_rates']) for s in summaries.values())
    return dict(assets=summaries, conflicts=conflicts, complete=full, valid=full and not conflicts)


def collect():
    plan = registered()
    check(not any(p.exists() for p in (WIRE, COVERAGE, RESULT, EVENTS)), 'Market data already published')
    CACHE.mkdir(exist_ok=True)
    begin = CACHE/'begin.json'
    if not begin.exists():
        check(not any(CACHE.iterdir()), 'Unregistered observations')
        write(begin, canonical(dict(started=now(),plan=plan['id'])).encode())
    receipt = json.loads(begin.read_text())
    check(receipt['started']>=plan['created'] and receipt['plan']==plan['id'], 'Different plan')
    candles, rates = {}, {c:[] for c in FRESH}
    with budget():
        for c in FRESH:
            path = CACHE/(c+'.gz')
            if not path.exists():
                save(path,market.candles(c,past.START,past.END))
            candles[c] = load(path)
            print(c,len(candles[c]),'bars',flush=True)
        for left in range(past.RATES,past.END,480*HOUR):
            right = min(left+480*HOUR,past.END)
            for c in FRESH:
                path = CACHE/f'{c}-{left}.gz'
                if not path.exists():
                    page = market._info(dict(type='fundingHistory',coin=c,
                                        startTime=left+HOUR//2,endTime=right+HOUR//2-1))
                    check(type(page) is list and len(page)<=480, 'Bad public page')
                    save(path,page)
                rates[c].extend(load(path))
            print(datetime.fromtimestamp(right/1000,UTC).date(),sum(map(len,rates.values())),
                  'hourly rates',flush=True)
    info = examine(candles,rates)
    raw = dict(**receipt, frozen=now(), candles=candles, rates=rates)
    save(WIRE,raw)
    write(COVERAGE,canonical(dict(**info,payload=digest(raw),plan=plan['id'])).encode())
    print('Complete',info['complete'],'conflicts',len(info['conflicts']))


def read():
    plan = registered()
    raw = load(WIRE)
    coverage = json.loads(COVERAGE.read_text())
    check(raw['plan']==plan['id'] and raw['frozen']>=raw['started']>=plan['created']
          and coverage==dict(**examine(raw['candles'],raw['rates']),payload=digest(raw),plan=plan['id']),
          'Changed archive or coverage')
    return raw,coverage


if __name__=='__main__':
    if sys.argv[1:] == ['register']:
        register()
    elif sys.argv[1:] == ['collect']:
        collect()
    elif not sys.argv[1:]:
        print(json.dumps(read()[1],indent=2))
    else:
        raise SystemExit('Usage: python3 research/breadth/breadth_data.py [register | collect]')
