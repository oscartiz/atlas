"""Locked earlier spot window. Public market data only, with no order interface."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal as D
import hashlib
import json
import math
import sys

from history import ROOT, EVIDENCE, DAY, BAR, HOUR, digest, load, save, canonical, now
import market
import pair_model as model
import carry_horizon
import hedge_cost
from hedge_precision import require

START=1749340800000
WARM=120
TEST=START+WARM*DAY
END=1764547200000
DAYS=(END-START)//DAY
SYMBOLS={'BTC':'@142','ETH':'@151','SOL':'@156'}
ADJUSTED='Duration adjusted'
RULES=(ADJUSTED,model.MODEL,model.ALWAYS,model.TRAIL,model.CASH)
PLAN=EVIDENCE/'hedge-window-plan.json'
SPOT=EVIDENCE/'hedge-window-spot.json.gz'
RECEIPT=EVIDENCE/'hedge-window-coverage.json'
REPORT=EVIDENCE/'hedge-window.json'
TRACES=EVIDENCE/'hedge-window-orders.json.gz'
CACHE=ROOT.parents[1]/'work'/'hedge-window-data'
CODE=('hedge_window.py','hedge_precision.py','hedge_cost.py','history.py','market.py',
      'carry_horizon.py','pair_model.py','model.py','risk.py')


def read(path):
    return json.loads(path.read_text())


def perpetuals():
    src=load()
    src['SOL']=load(EVIDENCE/'transfer-prices.json.gz')['SOL']['history']
    result={k:[x for x in src[k] if START<=x['t']<END] for k in SYMBOLS}
    for rows in result.values():
        require([x['t'] for x in rows]==list(range(START,END,BAR)),'perpetual grid differs')
        require(all(len(b['rates'])==4 and all(type(r) in (float,int) and abs(r)<=.005
                    for r in b['rates']) for b in rows),'incomplete funding')
    return result


def spec():
    require(TEST==1759708800000 and DAYS-WARM==56 and
            read(EVIDENCE/'unit-plan.json')['design']['start']==END,'overlap with later paired sample')
    return dict(symbols=SYMBOLS,start=START,test=TEST,end=END,days=56,warm_days=WARM,
        question='Does the existing duration-adjusted forecast survive stricter sizing and token fees on earlier spot histories?',
        prior='Known BTC, ETH and SOL perpetuals and funding. Previously examined later spot dates. No fresh-time or independent-market claim.',
        choice='Use the entire common archived perpetual prefix beginning with SOL coverage. Do not search the spot histories for an eligible period.',
        candidate=ADJUSTED,controls=list(RULES[1:]),initial_each=10000,
        coverage='All 1,056 four-hour spot bars per market required. Keep incomplete markets in cash and fail the group. No imputation, replacement or date change.',
        costs='Replay received-token buy fees, grossed up to a valid lot. No credit for spare tokens. Report one and two times the locked fee and slippage rates.',
        evaluation='Use all 56 aggregate daily returns at 365 days, sample volatility and zero cash rate. No annualized Sharpe for constant cash. No inference from two label horizons.',
        gates=['complete spot and perpetual data','20 completed matched hedges at base cost',
               'positive net in each cost scenario','higher net and Sharpe than every active rule and positive Sharpe at both costs',
               'no sampled control or candidate gross, symbol or leverage breach or halt'],
        authority='Disqualification test only. No model promotion, no exchange access beyond public candles, zero paper hours.',
        inputs=digest(perpetuals()),metadata=digest(read(EVIDENCE/'hedge-lots.json')),
        code={f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in CODE})


def create(path,data):
    with path.open('x') as file:
        file.write(canonical(data)+'\n')


def plan():
    row=read(PLAN)
    require(row['design']==spec() and row['id']==digest(dict(design=row['design'],created=row['created'])),
            'changed window or dependencies')
    return row


def register():
    require(not any(p.exists() for p in (PLAN,SPOT,CACHE,RECEIPT,REPORT,TRACES)),'existing study')
    row=dict(created=now(),design=spec())
    create(PLAN,dict(row,id=digest(row)))
    print(plan()['id'])


def coverage(raw,registered):
    require(set(raw)==set(SYMBOLS),'missing or extra instrument')
    summary={}
    for name,symbol in SYMBOLS.items():
        response=raw[name]
        require(response['symbol']==symbol and registered['created']<=response['start']<=response['received'],
                'spot identity or clock mismatch')
        rows=response['bars']
        stamps=[]
        for b in rows:
            require(set(b)=={'t','o','h','l','c','v'} and type(b['t']) is int and
                    START<=b['t']<END and b['t']%BAR==0 and
                    all(type(b[k]) in (int,float) and math.isfinite(b[k]) for k in ('o','h','l','c','v'))
                    and b['v']>=0 and 0<b['l']<=min(b['o'],b['c'])<=max(b['o'],b['c'])<=b['h'],
                    'invalid spot bar')
            stamps.append(b['t'])
        require(stamps==sorted(set(stamps)),'duplicate or unordered spot data')
        missing=sorted(set(range(START,END,BAR))-set(stamps))
        summary[name]=dict(bars=len(stamps),missing=len(missing),first_missing=missing[0] if missing else None,
                           complete=not missing,received=response['received'])
    return dict(plan=registered['id'],data=digest(raw),markets=summary)


def collect():
    registered=plan()
    require(not any(p.exists() for p in (SPOT,RECEIPT,REPORT,TRACES)),'study already collected')
    raw={}
    for name,symbol in SYMBOLS.items():
        path=CACHE/(name+'.gz')
        if not path.exists():
            start=now()
            bars=market.candles(symbol,START,END)
            save(path,dict(symbol=symbol,start=start,received=now(),bars=bars))
        raw[name]=load(path)
    evidence=coverage(raw,registered)
    save(SPOT,raw)
    create(RECEIPT,evidence)
    print(canonical(evidence))


def evaluate(rows,meta,rule,stress):
    info={i:v for i,v in model.generate(rows,WARM,DAYS)}
    if rule==ADJUSTED:
        info=carry_horizon.shrink(rows,info)
    name=model.MODEL if rule==ADJUSTED else rule
    summary,orders,balances=hedge_cost.replay(rows,info,name,meta,'received',stress)
    require(len(balances)==57 and all(TEST<=e['t']<=END for e in orders),'incorrect scoring window')
    return summary,dict(orders=orders,equity=[str(x) for x in balances],
                        points={str(i):p for i,p in info.items()}),balances


def assess(groups,summaries,complete):
    checks=dict(coverage=complete,episodes=groups['base'][ADJUSTED]['trades']>=20,
                positive=True,beats_controls=True,limits=True)
    for tag,group in groups.items():
        a=group[ADJUSTED]
        checks['positive'] &= a['net']>0
        for rule in RULES[1:]:
            b=group[rule]
            checks['beats_controls'] &= (a['sharpe'] is not None and a['sharpe']>0 and a['net']>b['net']
                and (rule==model.CASH or (b['sharpe'] is not None and a['sharpe']>b['sharpe'])))
        checks['limits'] &= all(not r['halt'] and not r['breach_marks']
            for market_rows in summaries[tag].values() for r in market_rows.values())
    return checks


def run():
    registered=plan()
    raw=load(SPOT)
    evidence=coverage(raw,registered)
    require(evidence==read(RECEIPT),'changed spot receipt')
    perps=perpetuals()
    markets=read(EVIDENCE/'hedge-lots.json')['markets']
    groups,details,tape={},{},{}
    for tag,stress in (('base',1),('stress',2)):
        groups[tag]={}
        details[tag]={k:{} for k in SYMBOLS}
        for rule in RULES:
            aggregate=[D(0)]*57
            count=0
            for coin,symbol in SYMBOLS.items():
                require(markets[coin]['pair']==symbol,'incorrect spot mapping')
                key='/'.join((tag,rule,coin))
                if evidence['markets'][coin]['complete']:
                    bars=[dict(t=p['t'],perp=p,spot=s,rates=p['rates']) for s,p in
                          zip(raw[coin]['bars'],perps[coin],strict=True)]
                    row,events,path=evaluate(bars,markets[coin],rule,stress)
                else:
                    path=[D(10000)]*57
                    row=dict(net=0,trades=0,halt=False,breach_marks=0,reason='incomplete spot history')
                    events=dict(orders=[],equity=[str(x) for x in path],points={})
                tape[key]=events
                details[tag][coin][rule]=row
                count+=row['trades']
                aggregate=[a+b for a,b in zip(aggregate,path,strict=True)]
            totals=hedge_cost.stats(aggregate)
            groups[tag][rule]=dict(**totals,trades=count,per_trade=round(totals['net']/count,6) if count else None,
                                  path=[str(x) for x in aggregate])
    gates=assess(groups,details,all(x['complete'] for x in evidence['markets'].values()))
    return dict(groups=groups,accounts=details,checks=gates,passed=all(gates.values()),
                plan=registered['id'],coverage=digest(evidence),traces=digest(tape),
                paper_hours=0,approved_for_trading=False),tape


if __name__=='__main__':
    args=sys.argv[1:]
    if args==['register']:
        register()
    elif args==['collect']:
        collect()
    elif args in ([],['record']):
        result,orders=run()
        if args:
            require(not REPORT.exists() and not TRACES.exists(),'existing result')
            save(TRACES,orders)
            create(REPORT,result)
        require(read(REPORT)==result and load(TRACES)==orders,'window replay differs')
        print(result['checks'])
        for tag,group in result['groups'].items():
            for name,row in group.items():
                print(tag,name,round(row['net'],4),row['sharpe'],row['trades'])
    else:
        raise SystemExit('usage: python3 -B hedge_window.py [register | collect | record]')
