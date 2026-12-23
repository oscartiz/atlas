"""Falsification before the earlier weekly test windows. Public historical data only."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from datetime import datetime,UTC
import json
from math import isfinite
import sys
import time

import blind
from history import HOUR,DAY,ROOT,EVIDENCE,digest,now,canonical,load,save,write
import market
import residual_search as precedent
import residual_transfer as original
import spread_engine as engine
from residual_model import check

END=1723334400000
WEEKS=39
FIRST=63
TEST=END-WEEKS*7*DAY
START=TEST-FIRST*DAY
RATES=TEST-7*DAY
STEP=engine.INTERVAL
LOTS=dict(original.LOTS)
CONTROLS=engine.REFS
INFERENCE=dict(draws=24000,block_days=28,seed=818462,alpha=.05,tests=len(CONTROLS))
PLAN=EVIDENCE/'spread-plan.json'
BRIDGE=EVIDENCE/'spread-clock.json'
DATA=EVIDENCE/'spread-history.json.gz'
COVERAGE=EVIDENCE/'spread-coverage.json'
REPORT=EVIDENCE/'spread-result.json'
EVENTS=EVIDENCE/'spread-events.json.gz'
CACHE=ROOT.parents[1]/'work'/'spread-pages'
FILES=(*precedent.SOURCE,'residual_transfer.py','blind.py','spread_data.py','spread_engine.py',
       'spread_check.py','spread_study.py')
SOURCE=('early-history.json.gz','residual-transfer.json','residual-sensitivity.json',
        'residual-markets.json.gz','residual-coverage.json','spread-clock.json')


def design():
    return dict(code=precedent.fingerprint(FILES),sources=precedent.fingerprint(['evidence/'+f for f in SOURCE]),
        assets=list(LOTS),precision=LOTS,begin=START,end=END,first=TEST,rates=RATES,
        calendar='39 Sunday cutoffs from 12 November 2023 through 4 August 2024. End at midnight on 11 August. Warmup starts 10 September 2023. BTC was observed in unrelated earlier research.',
        choice='The seven-day funding spread led ten references on later, already evaluated dates for these eight contracts. The earlier history for the eight contracts is new. These are surviving markets.',
        model=engine.NAME,controls=list(CONTROLS),target='Long the lowest two funding sums and short the highest two. 3% each. Use exact decimal sums over 168 hourly rates. Abstain on cutoff ties.',
        eligibility='BTC and four or more other markets must average USD 2 million per day over seven days using eight-hour close times volume. No BTC position in the spread.',
        execution='Input through 00 UTC, 08 UTC opening fill. One 16 UTC sensitivity and one double cost replay per portfolio. 4.5 bp fee and 10 bp slippage per side. Funding on hourly inventory with enclosing eight-hour close as proxy. Close out at terminal mark.',
        limits='Original basket controls. 2% daily loss and persistent 8% drawdown triggers at opens, closes and fills. Max gross $4600 or 0.5x, 25% per name and $2400 per fill. Terminal exits costed.',
        incomplete='No inference or pass with missing data. Only a descriptive common suffix is permitted if at least 13 full Sunday weeks have all eight contracts and BTC, 60 days of warmup and 7 days of rate history. No substitutions, filling or assumed zero rates.',
        screens=['complete grid','positive base net and expectancy','at least 20 completed positions',
            'positive at double costs and 16 UTC fills','no persistent halt, exposure breach or unsupported volume in any candidate path',
            'at least two out of three profitable 13-week periods','positive after subtracting best episode',
            'positive in all eight full reruns omitting one market','higher Sharpe than every reference',
            'positive adjusted lower bound for mean daily excess against each reference'],
        inference=INFERENCE,restrictions='Retrospective replication only. No live trading, autonomous promotion or paper time.')


def lock():
    closed=(CACHE,PLAN,DATA,COVERAGE,REPORT,EVENTS)
    check(not any(p.exists() for p in closed),'collection already started')
    check(END<precedent.START and TEST%DAY==0 and datetime.fromtimestamp(TEST/1000,UTC).weekday()==6,
          'invalid test dates')
    study=design()
    stamp=now()
    with PLAN.open('x') as f:
        f.write(canonical(dict(study=study,time=stamp,id=digest([stamp,study]))))
    print('Registered',registered()['id'],datetime.fromtimestamp(stamp/1000,UTC))


def registered():
    record=json.loads(PLAN.read_text())
    check(record['study']==design() and record['id']==digest([record['time'],record['study']]),
          'funding replication plan changed')
    return record


def candles(c):
    raw=market._info(dict(type='candleSnapshot',req=dict(coin=c,interval='8h',startTime=START,endTime=END-1)))
    out={}
    for x in market._array(raw):
        t=market._time(x['t'])
        check(x['s']==c and x['i']=='8h' and x['T']==t+STEP-1 and t%STEP==0,
              'unexpected OHLCV identity')
        if START<=t<END:
            row={k:market._number(x[k],positive=k!='v') for k in 'ohlcv'}
            market._record(out,dict(row,t=t))
    return [out[t] for t in sorted(out)]


def btc():
    rows=load(blind.PRICES)['BTC']
    check(all(not b['absent'] for b in rows if RATES<=b['t']<END),'absent BTC rate')
    return [dict({k:x[k] for k in 'tohlcv'},rates=x['rates'] if x['t']>=RATES else []) for x in rows
            if START<=x['t']<END]


def inspect(data):
    check(set(data)==set(LOTS) and data['BTC']==btc(),'unknown inputs')
    coverage={}
    expected=set(range(START,END,STEP))
    required=set(range(RATES+HOUR,END+HOUR,HOUR))
    latest=TEST
    for c in LOTS:
        bars=data[c]
        times=[x['t'] for x in bars]
        check(times==sorted(set(times)) and set(times)<=expected,'duplicate or off-grid price')
        observed=set()
        for x in bars:
            check(type(x['t']) is int and all(type(x[k]) in (float,int) and isfinite(x[k]) for k in 'ohlcv')
                  and x['v']>=0 and 0<x['l']<=min(x['o'],x['c'])<=max(x['o'],x['c'])<=x['h'],
                  'malformed candle')
            check(len(x['rates'])==(8 if x['t']>=RATES else 0),'malformed hourly grid')
            for j,r in enumerate(x['rates'],1):
                if r is not None:
                    check(type(r) in (int,float) and abs(r)<=.005,'malformed rate')
                    observed.add(x['t']+j*HOUR)
        missing=sorted(expected-set(times))
        absent=sorted(required-observed)
        if missing:
            latest=max(latest,missing[-1]+STEP+60*DAY)
        if absent:
            latest=max(latest,absent[-1]+7*DAY)
        coverage[c]=dict(bars=len(times),rates=len(observed),missing_bars=missing,missing_rates=absent,
                         digest=digest(bars))
    offset=(latest-TEST+7*DAY-1)//(7*DAY)
    return dict(assets=coverage,complete=all(not v['missing_bars'] and not v['missing_rates']
                for v in coverage.values()),skip_weeks=offset,usable_weeks=max(0,WEEKS-offset))


def collect():
    plan=registered()
    check(not any(p.exists() for p in (DATA,COVERAGE,REPORT,EVENTS)),'research sample frozen')
    CACHE.mkdir(exist_ok=True)
    path=CACHE/'plan.json'
    if not path.exists():
        check(not any(CACHE.iterdir()),'unbound data')
        write(path,canonical(dict(id=plan['id'],start=now())).encode())
    receipt=json.loads(path.read_text())
    check(receipt['id']==plan['id'] and receipt['start']>=plan['time'],'sample identity changed')
    # Use at most 880 estimated REST weight per 61 seconds, with room for the observers.
    recent=[]
    def page(name,weight,func,*args):
        file=CACHE/name
        if not file.exists():
            while True:
                tick=time.monotonic()
                recent[:]=[(t,w) for t,w in recent if tick-t<61]
                if sum(w for _,w in recent)+weight<=880:
                    break
                time.sleep(max(.05,61-(tick-recent[0][0])))
            recent.append((time.monotonic(),weight))
            save(file,func(*args))
        return load(file)
    data={'BTC':btc()}
    names=list(LOTS)[1:]
    for c in names:
        data[c]=page(c+'.gz',104,candles,c)
        print(c,len(data[c]),'bars',flush=True)
    rates={c:{} for c in names}
    for begin in range(RATES,END,480*HOUR):
        stop=min(begin+480*HOUR,END)
        for c in names:
            hourly=page(f'{c}-{begin}.gz',45,market.funding,c,begin+HOUR,stop+HOUR)
            for item in hourly:
                h=item['t']
                check(type(h) is int and begin<h<=stop and h%HOUR==0 and h not in rates[c],
                      'duplicate or unaligned funding event')
                rates[c][h]=item['rate']
        print('Through',datetime.fromtimestamp(stop/1000,UTC).date(),sum(map(len,rates.values())),
              'published rates',flush=True)
    for c in names:
        for row in data[c]:
            t=row['t']
            row['rates']=[rates[c].get(t+h*HOUR) for h in range(1,9)] if t>=RATES else []
    coverage=inspect(data)
    meta=dict(lock=plan['id'],started=receipt['start'],coverage=coverage,source=digest(data),frozen=now())
    save(DATA,data)
    with COVERAGE.open('x') as f:
        f.write(canonical(meta))
    print('Frozen',meta['source'],'complete',coverage['complete'],'weeks',coverage['usable_weeks'])


def read():
    plan=registered()
    meta=json.loads(COVERAGE.read_text())
    data=load(DATA)
    check(meta['lock']==plan['id'] and plan['time']<=meta['started']<=meta['frozen']
          and meta['source']==digest(data) and inspect(data)==meta['coverage'],'invalid market evidence')
    return {c:data[c] for c in LOTS},meta


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        lock()
    elif sys.argv[1:]==['collect']:
        collect()
    elif len(sys.argv)==1:
        _,proof=read()
        print(proof['source'],proof['coverage']['complete'],proof['coverage']['usable_weeks'])
    else:
        raise SystemExit('usage: python3 research/spread/spread_data.py [register | collect]')
