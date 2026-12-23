"""One cross-market transfer test. The two index keys are slots, never traded symbols."""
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
import sys
from datetime import datetime,timezone
from history import (COINS, DAY, HOUR, ROOT, EVIDENCE, STATE, download, save, load,
                     digest, canonical, write, require_grid, now)
import market
import research
import evaluation
import model

PROTOCOL = EVIDENCE/'transfer-plan.json'
DATA = EVIDENCE/'transfer-prices.json.gz'
SUMMARY = EVIDENCE/'transfer-result.json'
TRACE = EVIDENCE/'transfer-trace.json.gz'
ANCHOR = 1797724800000
START = ANCHOR - 560*DAY
CUT = ANCHOR - 160*DAY
ASSETS = ['SOL','XRP']
DECIMALS = [2,0]


def specification():
    return dict(assets=ASSETS,decimals=DECIMALS,family='Carry blend',first=START,cut=CUT,
        end=ANCHOR,checks=['positive net','Sharpe above all three controls','20 round trips',
            'positive net at double costs','positive lower bootstrap bound','no drawdown halt'],
        monitoring='1h',train='400 days for rolling features, no selection',
        controls=model.BENCH,slippage=research.SLIPPAGE,fee=research.FEE,original=research.code_id(),
        code=digest([(ROOT/f).read_text() for f in ('replication.py','evaluation.py')]))


def collect():
    if PROTOCOL.exists():
        if digest(json.loads(PROTOCOL.read_text())['spec'])!=digest(specification()):
            raise ValueError('locked protocol changed')
    else:
        write(PROTOCOL,canonical(dict(t=now(),spec=specification())).encode())
    if DATA.exists():
        raise ValueError('transfer prices already frozen')
    cache = STATE.parent/'bootstrap-transfer' if STATE.parent.name=='work' else ROOT.parents[1]/'work'/'bootstrap-transfer'
    data = {}
    for coin in ASSETS:
        history = download(coin,START,ANCHOR,cache)
        prices = market.candles(coin,CUT,ANCHOR,interval='1h')
        require_grid(prices,CUT,ANCHOR,HOUR,coin)
        data[coin] = dict(history=history,hourly=prices)
    save(DATA,data)
    print('Frozen transfer data',digest(data))


def run():
    plan = json.loads(PROTOCOL.read_text())
    if digest(plan['spec'])!=digest(specification()):
        raise ValueError('frozen transfer protocol differs')
    stored = load(DATA)
    fingerprint = digest(stored)
    pairs = dict(zip(COINS,ASSETS))
    train,quotes = {},{}
    for slot,c in pairs.items():
        train[slot] = stored[c]['history']
        quotes[slot] = stored[c]['hourly']
        require_grid(train[slot],START,ANCHOR,4*HOUR,c)
        require_grid(quotes[slot],CUT,ANCHOR,HOUR,c)
        for j,b in enumerate(quotes[slot]):
            parent = train[slot][400*6+j//4]
            if j%4==3 and abs(b['c']/parent['c']-1)>.0001:
                raise ValueError('inconsistent price resolution')
            b['rates'] = [parent['rates'][j%4]]
    fc = {d-400:m for d,m in model.signals(train,400,559)}
    name = plan['spec']['family']
    def simulate(key,**kw):
        return evaluation.simulate(quotes,fc,key,0,160,per_day=24,
            decimals=dict(zip(COINS,DECIMALS)),**kw)
    audit = []
    s = simulate(name,audit=audit)
    base = [simulate(n) for n in model.BENCH]
    high = simulate(name,stress=2.)
    ci = research.interval(s['daily'])
    passed = (s['net']>0 and s['sharpe']>max(r['sharpe'] for r in base) and
              s['trades']>=20 and high['net']>0 and ci[0]>0 and not s['halt'])
    for x in audit:
        if 'coin' in x:
            x['coin'] = pairs[x['coin']]
        if 'model' in x:
            x['model']['legs'] = {pairs.get(c,c):v for c,v in x['model']['legs'].items()}
    result = dict(protocol=digest(plan),start=CUT,end=ANCHOR,assets=ASSETS,sha256=fingerprint,
        rows=[s,*base],stress=research.compact(high),mean_daily_95=ci,passed=passed,trace=digest(audit))
    if SUMMARY.exists():
        if SUMMARY.read_text()!=canonical(result) or digest(load(TRACE))!=digest(audit):
            raise ValueError('replication changed')
    else:
        save(TRACE,audit)
        write(SUMMARY,canonical(result).encode())
    print('Transfer',research.compact(s),'stress',research.compact(high),'CI',ci,'pass',passed)
    print('Controls',[research.compact(x) for x in base])


if __name__=='__main__':
    if sys.argv[1:]==['collect']:
        collect()
    else:
        run()
