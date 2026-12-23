"""One locked transfer of the development winner. Only public historical data."""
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
from statistics import stdev
import sys
import time

import market
import residual_search as search
from residual_search import START,TEST,END,FIRST,DAYS,RATES,FRESH,BUDGET
from residual_model import check
from history import ROOT,EVIDENCE,DAY,BAR,HOUR,digest,now,load,save,canonical,write,require_grid

META=EVIDENCE/'residual-markets.json'
LOCK=EVIDENCE/'residual-transfer-plan.json'
CACHE=ROOT.parents[1]/'work'/'residual-download'
DATA=EVIDENCE/'residual-markets.json.gz'
COVERAGE=EVIDENCE/'residual-coverage.json'
RESULT=EVIDENCE/'residual-transfer.json'
TRACE=EVIDENCE/'residual-events.json.gz'
LOTS={'BTC':5,**FRESH}
NAME='Downtrends only'
PLAIN='Equal downtrends'
PASSIVE='Volatility sized short'
REFS=(*search.REFERENCE,'Crossover',PLAIN,PASSIVE)
CONFIG=dict(draws=24000,block_days=28,seed=772391,alpha=.05,tests=len(REFS))


def spec():
    plan=search.registration()
    saved=json.loads(search.RESULT.read_text())
    selection=saved['output']
    check(saved['id']==digest([saved['time'],selection]) and saved['time']>=plan['time']
          and selection['lock']==plan['id'] and selection['winner']==NAME
          and search.select(selection['trials'])['winner']==NAME,'unregistered winner')
    meta=json.loads(META.read_text())
    check(meta['slots'][12:20]==[[c,p,i,False] for i,(c,p) in enumerate(FRESH.items(),12)],
          'unexpected native perpetual slots')
    return dict(selection=saved['id'],source_lock=plan['id'],metadata=digest(meta),
        implementation=search.fingerprint(['residual_transfer.py']),
        universe=LOTS,ordering=list(LOTS),candidate=NAME,controls=list(REFS),
        selection_rule='First eight active native slots after the previous eight. BTC is the common, already seen factor. Calendar overlaps development.',
        begin=START,test=TEST,end=END,rate_start=RATES,weeks=104,first_day=FIRST,
        requirements='Exactly 798 complete UTC days of four-hour bars and the final 735 days of hourly funding. No filling or asset substitution.',
        model='Only short when the 20-day mean close is below the 60-day mean. Weights inversely proportional to 56-day daily volatility, floored at 1.5%. Unused weight stays in cash.',
        sizing='12% pre-buffer gross limit with a further cap on fitted daily volatility at 0.30%. At least four eligible names. Trailing seven-day average daily dollar volume at least two million.',
        timing='Sunday midnight input cutoff. Rebalance at 04 UTC with a separate 08 UTC sensitivity. No four-hour bar used for an entry feature before its close.',
        costs='4.5 bp taker and 10 bp simulated impact per fill. Double both and recompute. Published hourly rates with four-hour close price proxy. Forced terminal exit.',
        gates=['positive net and mean completed episode P&L','20 closed episodes','positive at doubled costs and on the delayed path',
               'no persistent halt, sampled exposure breaches or unsupported bar volumes on any candidate path',
               'at least three positive nonoverlapping 26-week periods','positive without the best episode',
               'positive on each of eight full leave-one-out reruns','Sharpe strictly above every reference',
               'positive adjusted lower mean excess over every reference'],
        inference=CONFIG,interpretation='One previously selected strategy. Instrument transfer only. Shared calendar and correlated assets. No live or paper promotion.')


def registered():
    row=json.loads(LOCK.read_text())
    check(row['design']==spec() and row['id']==digest([row['time'],row['design']]) and
          row['time']>max(json.loads(search.RESULT.read_text())['time'],json.loads(META.read_text())['recorded']),
          'cross-market lock changed')
    return row


def register():
    check(not any(p.exists() for p in (CACHE,DATA,COVERAGE,LOCK,RESULT,TRACE)),'transfer already started')
    design=spec()
    stamp=now()
    with LOCK.open('x') as f:
        f.write(canonical(dict(time=stamp,design=design,id=digest([stamp,design]))))
    print('Registered',registered()['id'],datetime.fromtimestamp(stamp/1000,UTC))


def project(sample,asof):
    signal=search.allocate(sample,asof)
    inputs=signal['inputs']
    names=sorted(inputs)
    policies={p:signal['policies'][p] for p in (NAME,*search.REFERENCE,'Crossover')}
    policies.update({PLAIN:{},PASSIVE:{}})
    if names:
        policies[PLAIN]={c:-BUDGET/len(names) if inputs[c]['trend']<0 else 0. for c in names}
        total=sum(1/inputs[c]['sigma'] for c in names)
        unscaled={c:-BUDGET/(inputs[c]['sigma']*total) for c in names}
        from math import log
        changes={}
        for c in names:
            closes=[x['c'] for x in sample[c][5::6]]
            changes[c]=[log(p/q) for p,q in zip(closes[-56:],closes[-57:-1])]
        risk=stdev(sum(w*changes[c][i] for c,w in unscaled.items()) for i in range(56))
        factor=min(1.,search.CAP/risk) if risk else 1.
        policies[PASSIVE]={c:w*factor for c,w in unscaled.items()}
    check(all(sum(map(abs,w.values()))<=BUDGET+1e-12 for w in policies.values())
          and all(v<=0 for v in policies[NAME].values()),'unexpected position')
    out=dict(asof=asof,last_label=asof,policies=policies,source=signal['source'],
             inputs=inputs,model=signal['id'])
    out['id']=digest(out)[:20]
    return out


def points(data):
    return {d:project({c:b[6*(d-60):6*d] for c,b in data.items()},START+d*DAY)
            for d in range(FIRST,DAYS,7)}


def validate(data):
    check(set(data)==set(LOTS),'unexpected markets')
    counts={}
    for c,rows in data.items():
        require_grid(rows,START,END,BAR,c)
        n=0
        for b in rows:
            check(all(type(b[k]) in (float,int) and isfinite(b[k]) for k in 'ohlcv') and
                  b['v']>=0 and 0<b['l']<=min(b['o'],b['c'])<=max(b['o'],b['c'])<=b['h'],
                  'invalid candle')
            rates=b['rates']
            check(len(rates)==(4 if b['t']>=RATES else 0) and
                  all(type(x) in (float,int) and abs(x)<=.005 for x in rates),'invalid hourly rates')
            n+=len(rates)
        counts[c]=dict(candles=len(rows),settlements=n,digest=digest(rows))
    return counts


def collect():
    reg=registered()
    check(not any(p.exists() for p in (DATA,COVERAGE,RESULT,TRACE)),'data already frozen')
    CACHE.mkdir(exist_ok=True)
    start=CACHE/'start.json'
    if not start.exists():
        check(not any(CACHE.iterdir()),'unbound files')
        write(start,canonical(dict(time=now(),plan=reg['id'])).encode())
    batch=json.loads(start.read_text())
    check(batch['plan']==reg['id'] and batch['time']>=reg['time'],'collection predates registration')
    data={'BTC':search.development()['BTC']}
    # Leave 240 units/minute for running paper observers and timing jitter.
    recent=[]
    def fetch(filename,weight,fn,*args):
        target=CACHE/filename
        if not target.exists():
            while True:
                t=time.monotonic()
                recent[:]=[(s,w) for s,w in recent if t-s<61]
                if sum(w for _,w in recent)+weight<=960:
                    break
                time.sleep(max(.05,61-(t-recent[0][0])))
            recent.append((time.monotonic(),weight))
            save(target,fn(*args))
        return load(target)
    for c in FRESH:
        data[c]=fetch(c+'.gz',104,market.candles,c,START,END)
        require_grid(data[c],START,END,BAR,c)
        print(c,len(data[c]),'closed bars',flush=True)
    hourly={c:{} for c in FRESH}
    for t in range(RATES,END,480*HOUR):
        stop=min(t+480*HOUR,END)
        for c in FRESH:
            rates=fetch(f'{c}-{t}.gz',45,market.funding,c,t+HOUR,stop+HOUR)
            require_grid(rates,t+HOUR,stop+HOUR,HOUR,c)
            hourly[c].update((x['t'],x['rate']) for x in rates)
        print('Through',datetime.fromtimestamp(stop/1000,UTC).date(),sum(map(len,hourly.values())),
              'hourly funding rates',flush=True)
    for c in FRESH:
        for b in data[c]:
            b['rates']=[hourly[c][b['t']+j*HOUR] for j in range(1,5)] if b['t']>=RATES else []
    stamp=dict(lock=reg['id'],started=batch['time'],coverage=validate(data),frozen=now(),source=digest(data))
    save(DATA,data)
    write(COVERAGE,canonical(stamp).encode())
    print('Complete',stamp['source'])


def read():
    reg=registered()
    proof=json.loads(COVERAGE.read_text())
    data=load(DATA)
    check(reg['time']<=proof['started']<=proof['frozen'] and proof['lock']==reg['id']
          and proof['coverage']==validate(data) and proof['source']==digest(data)
          and data['BTC']==search.development()['BTC'],'market record mismatch')
    return {c:data[c] for c in LOTS}


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif sys.argv[1:]==['collect']:
        collect()
    elif sys.argv[1:]==[]:
        print(validate(read()))
    else:
        raise SystemExit('usage: python3 research/residual/residual_transfer.py [register|collect]')
