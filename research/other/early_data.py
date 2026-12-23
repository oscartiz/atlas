"""Missing-funding amendment. Keep observed events and assumptions separable.

The original collector refuses an incomplete grid. This companion records which
observations are unavailable and explores both signs at the hourly funding cap.
It does not change the locked model, execution, time range, or controls.
"""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import itertools
import json
import sys
from datetime import datetime, UTC
import blind
from history import (EVIDENCE, ROOT, COINS, HOUR, load, save, digest, canonical,
                     write, now)
from evaluation import simulate
from challenger import NAME, WARM, generate
from research import compact
import market

AMENDMENT = EVIDENCE/'early-coverage.json'
SENSITIVITY = EVIDENCE/'early-sensitivity.json'
CACHE = ROOT.parents[1]/'work'/'early-pages'


def lock():
    protocol = blind.check()
    if AMENDMENT.exists() or blind.PRICES.exists() or blind.REPORT.exists():
        raise ValueError('amendment must precede price collection and evaluation')
    missing = {}
    for c in COINS:
        _,missing[c] = observed(c)
        if len(missing[c])>5:
            raise ValueError('too many missing records')
    rule = dict(t=now(),protocol=protocol,code=digest((ROOT/'early_data.py').read_text()),
        missing=missing,method='Unpublished hours carry no cash flow in base scenario. '
        'At each missing hour, independently apply both signs at the hourly cap, refitting '
        'the online model in every combination. No qualification on an incomplete grid.',
        cap=.005,eligible=False)
    write(AMENDMENT,canonical(rule).encode())
    print(canonical(rule))


def observed(coin):
    rates = {}
    for start in range(blind.FIRST,blind.END,480*HOUR):
        end = min(blind.END,start+480*HOUR)
        path = CACHE/f'{coin}-{start}-{end}.gz'
        if not path.exists():
            save(path,market.funding(coin,start+HOUR,end+HOUR))
        for r in load(path):
            stamp = r['t']
            if not start<stamp<=end or stamp%HOUR or stamp in rates:
                raise ValueError('bad event boundaries')
            rates[stamp] = r['rate']
    absent = sorted(set(range(blind.FIRST+HOUR,blind.END+HOUR,HOUR))-rates.keys())
    return rates,absent


def collect():
    amendment = verify()
    if blind.PRICES.exists():
        raise ValueError('frozen sample')
    data = {}
    for c in COINS:
        rates,absent = observed(c)
        if absent!=amendment['missing'][c]:
            raise ValueError('unexpected gaps')
        data[c] = blind.bars(c)
        for row in data[c]:
            hours = [row['t']+k*HOUR for k in range(1,9)]
            row['rates'] = [rates.get(h,0.) for h in hours]
            row['absent'] = [h for h in hours if h not in rates]
    save(blind.PRICES,data)
    print(digest(data))


def verify():
    a = json.loads(AMENDMENT.read_text())
    if a['protocol']!=blind.check() or a['code']!=digest((ROOT/'early_data.py').read_text()):
        raise ValueError('amendment differs from lock')
    return a


def run():
    a = verify()
    data = load(blind.PRICES)
    base = json.loads(blind.REPORT.read_text())
    if digest(data)!=base['history_sha256']:
        raise ValueError('data mismatch')
    missing = []
    for c in COINS:
        observed_missing = [t for row in data[c] for t in row['absent']]
        if observed_missing!=a['missing'][c]:
            raise ValueError('missingness mask differs from lock')
        for t in observed_missing:
            i,h = divmod((t-blind.FIRST)//HOUR-1,8)
            assert data[c][i]['rates'][h]==0.
            missing.append((c,i,h))
    outcomes = []
    for signs in itertools.product((-1,1),repeat=len(missing)):
        for sign,(c,i,h) in zip(signs,missing):
            data[c][i]['rates'][h] = sign*a['cap']
        fc = {d:{NAME:x} for d,x in generate(data,WARM,blind.N).items()}
        r = simulate(data,fc,NAME,WARM,blind.N,per_day=3)
        outcomes.append(dict(signs=signs,**compact(r)))
    summary = dict(amendment=digest(a),base=digest(base),eligible=False,scenarios=outcomes,
                   ranges={key:[min(x[key] for x in outcomes),max(x[key] for x in outcomes)]
                           for key in ('net','sharpe','trades','drawdown')})
    if SENSITIVITY.exists() and SENSITIVITY.read_text()!=canonical(summary):
        raise ValueError('sensitivity replay mismatch')
    if not SENSITIVITY.exists():
        write(SENSITIVITY,canonical(summary).encode())
    print(len(outcomes),summary['ranges'])


if __name__=='__main__':
    if sys.argv[1:]==['lock']:
        lock()
    elif sys.argv[1:]==['collect']:
        collect()
    elif len(sys.argv)==1:
        run()
    else:
        raise SystemExit('usage: python3 research/other/early_data.py [lock | collect]')
