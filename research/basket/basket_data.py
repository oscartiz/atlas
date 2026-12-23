"""Fixed universe and public-data coverage for one untouched-instrument study."""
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
from pathlib import Path
import sys
import market
from history import ROOT,EVIDENCE,HOUR,BAR,DAY,load,save,canonical,digest,now,require_grid,write

END=1797724800000
DAYS=560
START=END-DAYS*DAY
WARM=196
TEST=START+WARM*DAY
SLOTS=(2,4,6,7,8,9,10,11)
PRECISION={'ATOM':2,'DYDX':1,'AVAX':2,'BNB':3,'APE':1,'OP':1,'LTC':2,'ARB':1}
ASSETS=tuple(PRECISION)
PLAN=EVIDENCE/'basket-design.json'
CACHE=ROOT.parents[1]/'work'/'basket-inputs'
DATA=EVIDENCE/'basket-history.json.gz'
MANIFEST=EVIDENCE/'basket-coverage.json'


def design():
    return dict(title='Weekly relative value across eight perpetuals',
        universe=[dict(slot=i,name=c,decimals=PRECISION[c]) for i,c in zip(SLOTS,ASSETS)],
        selection='First eight active native perpetual slots outside prior research. Current membership may bias results.',
        omitted={'0':'BTC used','1':'ETH used','3':'MATIC delisted','5':'SOL used'},
        prior_instruments=['BTC','ETH','SOL','XRP','HYPE'],
        begin=START,test=TEST,end=END,warm_days=WARM,weeks=52,
        policy='Single pooled rolling ridge of one-week relative return net of funding. No model search or performance-based tuning.',
        inputs=['short reversal','medium momentum','volatility','turnover change','trailing funding','interactions'],
        decisions='Sunday 00 UTC cutoff, entry at 04 UTC after one full four-hour bar. Refit every seven days on matured labels.',
        sizing='Two equal-weight longs and two shorts. Abstain unless predicted spread covers costs. 30% initial gross cap.',
        controls=['Cash','Equal long','20/60 trend','28-day momentum spread','7-day funding spread'],
        risk=dict(equity=10000,daily_stop=.02,drawdown_stop=.08,gross=4600,leverage=.50,
                  per_asset=.25,order=2400,minimum_entry=12),
        costs=dict(taker=.00045,slippage=.001,stress_multiple=2,
                   funding='Each hourly position at enclosing four-hour close as price proxy'),
        criteria=['complete historical grid','positive net episode expectancy, at least 20 closed episodes',
                  'no drawdown stop or sampled exposure breach','positive net under double execution costs',
                  'higher daily Sharpe than all controls','positive lower daily mean bounds against all controls'],
        inference=dict(block_days=14,draws=12000,seed=481288,one_sided=.05,comparisons=5),
        restriction='Known dates, new instruments. Exploratory only. No promotion or orders.',
        collector=digest([(ROOT/f).read_text() for f in ('basket_data.py','market.py','history.py')]))


def frozen():
    plan=json.loads(PLAN.read_text())
    if plan['design']!=design() or plan['id']!=digest([plan['created'],plan['design']]):
        raise ValueError('basket design differs from registration')
    return plan


def register():
    if PLAN.exists() or DATA.exists() or CACHE.exists():
        raise FileExistsError('basket study already started')
    plan=dict(created=now(),design=design())
    plan['id']=digest([plan['created'],plan['design']])
    write(PLAN,canonical(plan).encode())
    print(frozen()['id'],datetime.fromtimestamp(plan['created']/1000,UTC).isoformat())


def validate(data):
    if set(data)!=set(ASSETS):
        raise ValueError('basket membership mismatch')
    counts={}
    for c in ASSETS:
        bars=data[c]
        require_grid(bars,START,END,BAR,c)
        n=0
        for b in bars:
            if (not all(isfinite(b[k]) for k in 'ohlcv') or b['v']<0 or
                not 0<b['l']<=min(b['o'],b['c'])<=max(b['o'],b['c'])<=b['h']):
                raise ValueError('invalid basket candle')
            if len(b['rates'])!=4:
                raise ValueError('missing funding slots')
            for rate in b['rates']:
                if rate is not None:
                    if not -.005<=rate<=.005:
                        raise ValueError('invalid funding value')
                    n+=1
        counts[c]=dict(bars=len(bars),rates=n,missing=4*len(bars)-n)
    return counts


def collect():
    plan=frozen()
    if DATA.exists() or MANIFEST.exists():
        raise FileExistsError('already collected')
    data={}
    for c in ASSETS:
        p=CACHE/(c+'-bars.gz')
        if not p.exists():
            save(p,market.candles(c,START,END))
        bars=load(p)
        require_grid(bars,START,END,BAR,c)
        print(c,'validated candles',len(bars),flush=True)
        data[c]=bars
    rates={c:{} for c in ASSETS}
    for time in range(START,END,480*HOUR):
        end=min(END,time+480*HOUR)
        for c in ASSETS:
            p=CACHE/f'{c}-{time}.gz'
            if not p.exists():
                save(p,market.funding(c,time+HOUR,end+HOUR))
            for x in load(p):
                stamp=x['t']
                if not time<stamp<=end or stamp%HOUR or stamp in rates[c]:
                    raise ValueError('invalid settlement time')
                rates[c][stamp]=x['rate']
        print('Coverage through',datetime.fromtimestamp(end/1000,UTC).date(),
              sum(len(v) for v in rates.values()),flush=True)
    for c in ASSETS:
        for b in data[c]:
            b['rates']=[rates[c].get(b['t']+j*HOUR) for j in range(1,5)]
    manifest=dict(id=plan['id'],end=END,coverage=validate(data),sha256=digest(data),collected=now())
    save(DATA,data)
    write(MANIFEST,canonical(manifest).encode())
    print(manifest)


def read():
    plan=frozen()
    data=load(DATA)
    m=json.loads(MANIFEST.read_text())
    if (m['id']!=plan['id'] or m['sha256']!=digest(data) or m['coverage']!=validate(data)
        or m['collected']<plan['created'] or m['end']!=END):
        raise ValueError('basket coverage changed')
    return data


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif sys.argv[1:]==['collect']:
        collect()
    elif sys.argv[1:]==[]:
        print(validate(read()))
    else:
        raise SystemExit('usage: python3 research/basket/basket_data.py [register|collect]')
