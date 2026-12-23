"""One weekly short basket. Only closed four-hour bars enter the risk estimate."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal
from math import isfinite, log
from statistics import fmean, stdev
from history import BAR, DAY, digest
from residual_model import check

NAME = 'Majority short'
CASH = 'Cash'
PASSIVE = 'Always short'
SELECT = 'Downtrends only'
GRADED = 'Graded breadth'
EQUAL = 'Equal weights on majority'
FIXED = 'Fixed six percent short'
LONG = 'Equal long'
TREND = 'Simple trend'
FUND = 'Funding spread'
REFS = (CASH, PASSIVE, SELECT, GRADED, EQUAL, FIXED, LONG, TREND, FUND)
GROSS = .12
VOL = .003
FLOOR = .015
MIN_VOLUME = 2_000_000


def risk(weights, changes):
    return stdev(sum(w*changes[c][i] for c,w in weights.items()) for i in range(56))


def point(sample, cutoff):
    """The BTC history required by the shared engine carries no vote, allocation or filter."""
    check(type(cutoff) is int and cutoff % DAY == 0, 'UTC cutoff')
    names = sorted(set(sample) - {'BTC'})
    check(len(names) >= 4, 'At least four contracts required')
    inputs, changes, funding = {}, {}, {}
    for c in names:
        rows = sample[c]
        check(len(rows) == 360 and all(b['t'] == cutoff-60*DAY+i*BAR and
              0 < b['c'] < float('inf') and 0 <= b['v'] < float('inf') for i,b in enumerate(rows)),
              'Incomplete or misaligned 60 day sample')
        week = rows[-42:]
        check(all(len(b['rates']) == 4 and all(type(r) in (int,float) and abs(r)<=.005
                  for r in b['rates']) for b in week), 'Missing trailing funding')
        volume = sum(b['c'] * b['v'] for b in week)/7
        prices = [b['c'] for b in rows[5::6]]
        changes[c] = [log(x/y) for x,y in zip(prices[-56:],prices[-57:-1],strict=True)]
        funding[c] = sum(Decimal(str(r)) for b in week for r in b['rates'])
        fast, slow = fmean(prices[-20:]), fmean(prices)
        inputs[c] = dict(volume=volume, eligible=volume>=MIN_VOLUME, fast=fast, slow=slow,
                         down=fast<slow, volatility=max(FLOOR,stdev(changes[c])),
                         funding=float(funding[c]))
    active = [c for c in names if inputs[c]['eligible']]
    policies = {p:{} for p in (NAME,*REFS)}
    n = len(active)
    bears = sum(inputs[c]['down'] for c in active)
    strength = max(0., (2*bears-n)/n) if n>=4 else 0.
    full_risk = scale = 0.
    if n >= 4:
        denom = sum(1/inputs[c]['volatility'] for c in active)
        raw = {c:-GROSS/(denom*inputs[c]['volatility']) for c in active}
        full_risk = risk(raw,changes)
        scale = min(1., VOL/full_risk) if full_risk else 1.
        policies[PASSIVE] = {c:w*scale for c,w in raw.items()}
        if strength > 0:
            policies[GRADED] = {c:w*strength for c,w in policies[PASSIVE].items()}
            policies[NAME] = dict(policies[PASSIVE])
            policies[EQUAL] = {c:-GROSS*scale/n for c in active}
        policies[FIXED] = {c:-.06/n for c in active}
        direct = {c:w if inputs[c]['down'] else 0. for c,w in raw.items()}
        vol = risk(direct,changes)
        factor = min(1., VOL/vol) if vol else 1.
        policies[SELECT] = {c:w*factor for c,w in direct.items()}
        policies[LONG] = {c:GROSS/n for c in active}
        policies[TREND] = {c:(-1 if inputs[c]['down'] else 1)*GROSS/n for c in active}
        by_rate = sorted(active,key=funding.get)
        if funding[by_rate[1]] < funding[by_rate[2]] and funding[by_rate[-3]] < funding[by_rate[-2]]:
            policies[FUND] = {c:s*GROSS/4 for s,side in [(1,by_rate[:2]),(-1,by_rate[-2:])] for c in side}
    check(all(sum(abs(x) for x in v.values()) <= GROSS+1e-12 and all(map(isfinite,v.values()))
              for v in policies.values()), 'Invalid budget')
    out = dict(asof=cutoff, last_label=cutoff, inputs=inputs, eligible=active, down=bears,
               strength=strength, volatility=full_risk, scale=scale, policies=policies,
               source=digest({c:sample[c] for c in names}))
    return dict(out,id=digest(out)[:20])


def calendar(data, first, days):
    check(first>=60 and days>first and all(len(rows)==6*days for rows in data.values()), 'Wrong dates')
    start = next(iter(data.values()))[0]['t']
    return {d:point({c:r[(d-60)*6:d*6] for c,r in data.items()}, start+d*DAY)
            for d in range(first,days,7)}
