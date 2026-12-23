"""Predeclared transfer of the HYPE carry forecast. Public data, no account access."""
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
import math
import sys

import history
from history import ROOT,EVIDENCE,BAR,HOUR,DAY,canonical,digest,load,save,write,now,require_grid
import market
import pair_model

END=1797724800000
DAYS=384
WARM=120
START=END-DAYS*DAY
TEST=START+WARM*DAY
# Pair index, token index, spot decimals, perpetual decimals, perpetual index.
SLOTS={'BTC':(142,197,5,5,0),'ETH':(151,221,4,4,1),'SOL':(156,254,3,2,5),
       'PUMP':(188,299,0,0,200),'ENA':(206,338,1,0,122),'XPL':(210,343,1,0,203),
       'WLD':(224,358,1,1,31)}
NEW=('PUMP','ENA','XPL','WLD')
KNOWN=('BTC','ETH','SOL')
WORK=ROOT.parents[1]/'work'/'paired-review'
CACHE=WORK/'raw'
PLAN=EVIDENCE/'unit-plan.json'
DATA=EVIDENCE/'unit-pairs.json.gz'
COVERAGE=EVIDENCE/'unit-coverage.json'


def check(value,msg):
    if not value:
        raise ValueError(msg)


def metadata():
    spot=json.loads((WORK/'spotMeta.json').read_text())
    perp=json.loads((WORK/'perps.json').read_text())
    links={}
    for coin,(index,token,sd,pd,slot) in SLOTS.items():
        pair=next(p for p in spot['universe'] if p['index']==index)
        base=spot['tokens'][token]
        check(pair['tokens']==[token,0] and pair['name']==f'@{index}' and
              spot['tokens'][0]['name']=='USDC' and base['index']==token and
              base['name']=='U'+coin and base['fullName'].startswith('Unit ') and
              base['szDecimals']==sd and perp[slot]==[coin,pd,slot,False],
              'Incorrect spot or perpetual identifier for '+coin)
        links[coin]=dict(symbol=pair['name'],token=base['name'],token_id=base['tokenId'],
                        full_name=base['fullName'],quote='USDC',spot_decimals=sd,
                        perp_decimals=pd,common_decimals=min(sd,pd),perp_index=slot)
    return links


def design():
    sources=('unit_data.py','history.py','market.py','pair_model.py','pair_sim.py',
             'pair_history.py','model.py','pair_check.py','risk.py')
    return dict(version=1,start=START,test=TEST,end=END,first=WARM,days=DAYS-WARM,
        choice='First seven Unit-prefixed USDC listings with direct ticker correspondence to an active native perpetual, in spot index order. Known surviving universe.',
        primary=list(NEW),diagnostic=list(KNOWN),prior_hype=digest(json.loads(
            (EVIDENCE/'pair-protocol.json').read_text())),
        selection='No optimization. Repeat the previously frozen HYPE strategy on each pair with the common lot precision. No cross-pair capital movement.',
        coverage='No filling missing prices or funding. An incomplete instrument holds its initial cash throughout and prevents its group from passing. An illiquid but complete instrument follows the original entry and exit rules.',
        capital_usd_per_pair=10000,policies=list(pair_model.POLICIES),
        costs='Base model per side 7 plus 4 bp spot and 4.5 plus 2 bp perpetual, fees plus slippage. Stress reruns every policy at double cost.',
        statistic='Sum matched daily closing equity of the original fixed accounts. Sharpe uses 365 and sample daily volatility. No active benchmark may have undefined Sharpe.',
        inference=dict(draws=12000,block_days=28,seed=310889,one_sided=.05,comparisons=3,
                       rule='Lower percentiles for paired daily excess over continuous hedge, trailing sign, and cash. Same block indices across dates for all accounts.'),
        gates=['all histories complete','at least 20 closed model episodes across group',
               'positive net expectancy','positive net at twice costs',
               'higher daily Sharpe than each active control and positive Sharpe',
               'all three simultaneous lower bounds positive','no halt or sampled exposure breach on either cost path for any policy',
               'at least two model accounts profitable','positive net with each instrument left out'],
        scope='Only the four new underlyings can supply primary evidence. Known dates and current membership limit inference. No orders, promotion or paper-hour credit.',
        code=digest({p:(ROOT/p).read_text() for p in sources}))


def plan():
    p=json.loads(PLAN.read_text())
    check(p['id']==digest({k:v for k,v in p.items() if k!='id'}) and p['design']==design()
          and set(p['markets'])==set(SLOTS),'Protocol or frozen dependency changed')
    for c,(idx,_,sd,pd,slot) in SLOTS.items():
        row=p['markets'][c]
        check(row['symbol']==f'@{idx}' and row['token']=='U'+c and row['quote']=='USDC'
              and row['common_decimals']==min(sd,pd) and row['perp_index']==slot,'Metadata changed')
    return p


def register():
    check(not any(p.exists() for p in (DATA,COVERAGE,PLAN,CACHE)),'Study already initialized')
    p=dict(created=now(),design=design(),markets=metadata())
    p['id']=digest(p)
    write(PLAN,canonical(p).encode())
    print('Registered',plan()['id'],datetime.fromtimestamp(p['created']/1000,UTC))


def validate(market_data):
    check(set(market_data)==set(SLOTS),'Unexpected instruments')
    counts={}
    for coin,history_ in market_data.items():
        check(set(history_)=={'spot','perp','rates'},'Unexpected row group')
        coverage={}
        for key in ('spot','perp','rates'):
            rows=history_[key]
            last=START-1
            for row in rows:
                t=row['t']
                check(type(t) is int and t>last,'Duplicate or unordered row')
                last=t
                if key=='rates':
                    check(START<t<=END and t%HOUR==0 and type(row['rate']) in (float,int)
                          and abs(row['rate'])<=.005,'Invalid settlement')
                else:
                    check(START<=t<END and t%BAR==0 and
                          all(type(row[k]) in (int,float) and math.isfinite(row[k]) for k in 'ohlcv')
                          and row['v']>=0 and 0<row['l']<=min(row['o'],row['c'])
                          <=max(row['o'],row['c'])<=row['h'],'Invalid candle')
            coverage[key]=len(rows)
        counts[coin]=dict(coverage,complete=coverage['spot']==coverage['perp']==DAYS*6
                          and coverage['rates']==DAYS*24)
    return counts


def cached(name,fetch):
    p=CACHE/(name+'.gz')
    if not p.exists():
        save(p,fetch())
    return load(p)


def collect():
    p=plan()
    check(not DATA.exists() and not COVERAGE.exists(),'Already collected')
    out={}
    old=load()
    old['SOL']=load(EVIDENCE/'transfer-prices.json.gz')['SOL']['history']
    for c in SLOTS:
        symbol=p['markets'][c]['symbol']
        spot=cached(c+'-spot',lambda:market.candles(symbol,START,END))
        if c in KNOWN:
            rows=[b for b in old[c] if START<=b['t']<END]
            perp=[{k:v for k,v in b.items() if k!='rates'} for b in rows]
            rates=[dict(t=b['t']+n*HOUR,rate=r) for b in rows
                   for n,r in enumerate(b['rates'],1) if r is not None]
        else:
            perp=cached(c+'-perp',lambda:market.candles(c,START,END))
            rates=[]
        out[c]=dict(spot=spot,perp=perp,rates=rates)
        print(c,'spot and perpetual coverage',len(spot),len(perp),flush=True)
    for t in range(START,END,480*HOUR):
        stop=min(t+480*HOUR,END)
        for c in NEW:
            out[c]['rates'].extend(cached(f'{c}-{t}',lambda:market.funding(c,t+HOUR,stop+HOUR)))
        print('Settlements through',datetime.fromtimestamp(stop/1000,UTC).date(),flush=True)
    report=dict(created=now(),plan=p['id'],counts=validate(out),data=digest(out))
    save(DATA,out)
    write(COVERAGE,canonical(report).encode())
    print(report)


def read():
    p=plan()
    report=json.loads(COVERAGE.read_text())
    data=load(DATA)
    check(report['plan']==p['id'] and report['created']>=p['created']
          and report['data']==digest(data) and report['counts']==validate(data),'Coverage changed')
    return data,report


def bars(data,coin):
    row=data[coin]
    require_grid(row['spot'],START,END,BAR,'spot')
    require_grid(row['perp'],START,END,BAR,'perp')
    require_grid(row['rates'],START+HOUR,END+HOUR,HOUR,'funding')
    return [dict(t=spot['t'],spot=spot,perp=row['perp'][i],
                 rates=[r['rate'] for r in row['rates'][4*i:4*i+4]])
            for i,spot in enumerate(row['spot'])]


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif sys.argv[1:]==['collect']:
        collect()
    elif len(sys.argv)==1:
        print(read()[1])
    else:
        raise SystemExit('usage: python3 research/unit/unit_data.py [register|collect]')
