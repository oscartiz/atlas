"""One locked transfer of a single adaptive policy. Public Hyperliquid data only."""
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

import market
import policy_mix as mix
import residual_search as past
import residual_transfer as other
from residual_model import check
from history import BAR,DAY,HOUR,ROOT,EVIDENCE,now,load,save,write,canonical,digest,require_grid


FIRST = past.FIRST+7*mix.WEEKS
STUDY = past.START+FIRST*DAY
UNIVERSE = EVIDENCE/'mix-universe.json'
PLAN = EVIDENCE/'mix-plan.json'
HISTORY = EVIDENCE/'mix-history.json.gz'
COVERAGE = EVIDENCE/'mix-coverage.json'
PAGES = ROOT.parents[1]/'work'/'mix-pages'
LOCK = EVIDENCE/'mix-score-lock.json'
RESULT = EVIDENCE/'mix-results.json'
EVENTS = EVIDENCE/'mix-trace.json.gz'
PREVIOUS = EVIDENCE/'mix-development.json'
LOTS = {'BTC':5,'CFX':0,'GMX':2,'SNX':1,'BCH':3,'APT':2,'AAVE':2,'COMP':2,'YGG':0}
CONTROLS = (*mix.EXPERTS,mix.FIXED,mix.MATCHED,'Simple trend','BTC 12','Equal long','Equal short','Cash')
SETTINGS = dict(draws=24000, seed=105971, block_days=28, alpha=.05, tests=len(CONTROLS))
SCENARIOS = (('Base',1,0),('Double costs',2,0),('Late rebalance',1,1))
CODE = tuple(dict.fromkeys([*past.SOURCE,'residual_transfer.py','residual_score.py','policy_mix.py',
                            'mix_inputs.py','model.py','spread_engine.py']))
INPUTS = ('mix-universe.json','basket-history.json.gz','funding-transfer-data.json.gz','history.json.gz',
          'residual-markets.json.gz','residual-coverage.json','residual-selection.json',
          'residual-transfer.json','spread-result.json','leg-result.json')
CHECKS = ('complete','expectancy','episodes','stress','controls','stability','concentration',
          'omissions','sharpe','inference')


def design():
    meta = json.loads(UNIVERSE.read_text())
    names = [(coin,precision) for coin,precision,i,dead in meta['slots'][20:]
             if not dead and coin not in ('XRP','WLD')]
    check(names==list(LOTS.items())[1:] and len(names)==8 and
          all(x[2]==i for i,x in enumerate(meta['slots'])),'invalid reserved assets')
    check(len(CONTROLS)==len(set(CONTROLS)) and past.DAYS-FIRST==78*7,'ambiguous design')
    return dict(code=past.fingerprint(CODE),inputs=past.fingerprint(['evidence/'+k for k in INPUTS]),
        candidate=mix.NAME,experts=list(mix.EXPERTS),references=list(CONTROLS),
        choice='First eight currently active native contracts from index 20 excluding XRP and WLD from prior research. No replacements. BTC remains the previously observed liquidity filter and hedge.',
        lots=LOTS,ordering=list(LOTS),seen=[list(past.KNOWN),list(other.LOTS)],
        source_start=past.START,first_rate=past.RATES+HOUR,virtual_start=past.TEST,
        evaluation=STUDY,through_exclusive=past.END,weeks=78,
        inputs_rule='Every Sunday 00 UTC use the previous 60 days of closed four-hour bars and last seven days of hourly funding. Preserve residual_transfer.project, including 2 million daily volume filter and at least four eligible alternatives.',
        feedback='Four isolated virtual portfolios start with USD 10000 each, 26 weeks before evaluation. Use the last 27 Sunday closing equities, including the current cutoff, net of costs, funding and risk actions. Never use the next opening mark or a future liquidation. Halted expert targets stay zero.',
        learning='Positive part of root 26 times mean weekly return divided by root of sample variance plus 0.0025 squared. Cap at two. Divide scores by one plus their sum. Give the remaining unit to cash. Net the weighted targets by contract before orders. No fitted hyperparameters or search.',
        controls='Fixed quarters has equal 25% policy allocations. Same cash divides the nonreserved portion equally. Both preserve inactive targets in cash. All separately traded references restart at the common evaluation date.',
        execution='Sunday 04 UTC after a four-hour embargo. 12% maximum target gross, 0.995 sizing multiplier, USD 10000 start, recorded lots. Fee 4.5 bp and 10 bp slippage per side. Hourly funding uses enclosing close as proxy. Full costed terminal exit. Daily 2% and persistent 8% drawdown stops. Existing basket controls on all portfolios.',
        scenarios=[list(x) for x in SCENARIOS],refit='Recompute virtual feedback and allocations at doubled fees and slippage, and separately at Sunday 08 UTC execution. Recompute from scratch leaving out each held-out contract one by one at base costs.',
        inference=SETTINGS,
        gates=dict(zip(CHECKS,['complete original grid with no missing prices or rates','positive base return and USD per completed position','at least 20 completed positions','positive under both stresses',
            'no persistent halt, marked exposure violation or trade exceeding whole-bar volume on any candidate path','at least two of three nonoverlapping 26-week periods positive','positive net after subtracting best closed episode',
            'positive net on all eight leave-one-market-out reruns','base daily Sharpe above all 11 references',
            'positive one-sided lower mean excess over every reference using identical paired circular 28-day blocks, alpha divided by 11'])),
        limits='One test regardless of performance on the two previously evaluated panels. Shared BTC, calendar, market factors and survivor selection. No inference on incomplete data. No trading approval or elapsed paper hours.')


def register():
    check(not any(f.exists() for f in (PAGES,PLAN,LOCK,HISTORY,COVERAGE,RESULT,EVENTS,PREVIOUS)),
          'prior mix collection or result')
    plan=design()
    t=now()
    with PLAN.open('x') as f:
        f.write(canonical(dict(time=t,design=plan,id=digest([t,plan]))))
    print('Registered',registered()['id'],datetime.fromtimestamp(t/1000,UTC))


def registered():
    record=json.loads(PLAN.read_text())
    check(record['design']==design() and record['id']==digest([record['time'],record['design']])
          and record['time']>=json.loads(UNIVERSE.read_text())['copied'],'changed transfer protocol')
    return record


def validate(data):
    check(set(data)==set(LOTS),'unexpected instruments')
    report={}
    for c,rows in data.items():
        require_grid(rows,past.START,past.END,BAR,c)
        count=0
        for row in rows:
            check(all(type(row[k]) in (float,int) and isfinite(row[k]) for k in 'ohlcv') and
                  row['v']>=0 and 0<row['l']<=min(row['o'],row['c'])<=max(row['o'],row['c'])<=row['h'],
                  'invalid market bar')
            rates=row['rates']
            check(len(rates)==(4 if row['t']>=past.RATES else 0) and
                  all(type(x) in (float,int) and abs(x)<=.005 for x in rates),
                  'incomplete or invalid funding history')
            count+=len(rates)
        report[c]=dict(bars=len(rows),rates=count,digest=digest(rows))
    return report


def collect():
    plan=registered()
    check(not any(f.exists() for f in (HISTORY,COVERAGE,RESULT,EVENTS)),'market copy already frozen')
    PAGES.mkdir(exist_ok=True)
    label=PAGES/'begin.json'
    if not label.exists():
        check(not any(PAGES.iterdir()),'unregistered collection')
        write(label,canonical(dict(lock=plan['id'],time=now())).encode())
    stamp=json.loads(label.read_text())
    check(stamp['lock']==plan['id'] and stamp['time']>=plan['time'],'collection clock or lock mismatch')
    # Share the public request budget with the installed paper workers, including on restarts.
    receipts=PAGES/'requests.json'
    def reserve(weight):
        check(weight in (2,20,45,104),'unknown public request weight')
        while True:
            t=now()
            recent=json.loads(receipts.read_text()) if receipts.exists() else []
            recent=[(s,w) for s,w in recent if t-s<61000]
            if sum(w for s,w in recent)+weight<=950:
                write(receipts,canonical([*recent,(t,weight)]).encode())
                return
            time.sleep(max(.05,(recent[0][0]+61020-t)/1000))
    def fetch(name,fn,*args):
        p=PAGES/name
        if not p.exists():
            save(p,fn(*args))
        return load(p)
    previous=market._reserve
    market._reserve=reserve
    try:
        assets=[c for c in LOTS if c!='BTC']
        meta=fetch('meta.gz',lambda:market._info(dict(type='metaAndAssetCtxs'))[0]['universe'])
        slots=[[x['name'],x['szDecimals'],i,bool(x.get('isDelisted'))] for i,x in enumerate(meta[:37])]
        check(slots==json.loads(UNIVERSE.read_text())['slots'],'unexpected contract metadata')
        data={'BTC':past.development()['BTC']}
        for c in assets:
            data[c]=fetch(c+'.gz',market.candles,c,past.START,past.END)
            require_grid(data[c],past.START,past.END,BAR,c)
            print(c,len(data[c]),'closed candles',flush=True)
        rates={c:{} for c in assets}
        for t in range(past.RATES,past.END,480*HOUR):
            stop=min(t+480*HOUR,past.END)
            for c in assets:
                page=fetch(f'{c}-{t}.gz',market.funding,c,t+HOUR,stop+HOUR)
                require_grid(page,t+HOUR,stop+HOUR,HOUR,c)
                rates[c].update((r['t'],r['rate']) for r in page)
            print('Through',datetime.fromtimestamp(stop/1000,UTC).date(),
                  sum(map(len,rates.values())),'hourly rates',flush=True)
        for c in assets:
            for b in data[c]:
                b['rates']=[rates[c][b['t']+j*HOUR] for j in range(1,5)] if b['t']>=past.RATES else []
    finally:
        market._reserve=previous
    coverage=dict(lock=plan['id'],started=stamp['time'],slots=slots,markets=validate(data),
                  data=digest(data),frozen=now())
    save(HISTORY,data)
    write(COVERAGE,canonical(coverage).encode())
    print('Frozen public inputs',coverage['data'],flush=True)


def read():
    plan=registered()
    data=load(HISTORY)
    coverage=json.loads(COVERAGE.read_text())
    check(coverage['lock']==plan['id'] and plan['time']<=coverage['started']<=coverage['frozen']
          and coverage['slots']==json.loads(UNIVERSE.read_text())['slots']
          and coverage['markets']==validate(data) and coverage['data']==digest(data)
          and data['BTC']==past.development()['BTC'],'market data verification failed')
    return {c:data[c] for c in LOTS}


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif sys.argv[1:]==['collect']:
        collect()
    elif not sys.argv[1:]:
        print(validate(read()))
    else:
        raise SystemExit('use register, collect or no arguments')
