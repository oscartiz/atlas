"""Independent check of the weekly BTC regression, voting and portfolio weights."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from itertools import combinations, pairwise
from math import fsum, log

import breadth_check
from breadth_check import compare, number, require
from history import BAR, DAY, digest


FIELDS = {'asof', 'last_label', 'source', 'id', 'base', 'raw_beta', 'beta',
          'btc_volume', 'usable', 'permitted', 'policies'}
POLICIES = breadth_check.POLICIES | {
    'Fitted hedge', 'Always hedged', 'Dollar hedge', 'Matched short', 'BTC leg'}


def _slope(sample, names, cutoff):
    """Pairwise differences eliminate the intercept without fitting sample means."""
    def series(coin):
        prices = [b['c'] for b in sample[coin] if
                  (b['t']+BAR) % DAY == 0 and b['t'] >= cutoff-57*DAY]
        require(len(prices) == 57, 'Incomplete closing prices')
        return [log(p1/p0) for p0,p1 in pairwise(prices)]

    alt = [series(c) for c in names]
    x = series('BTC')
    y = [fsum(row)/len(names) for row in zip(*alt, strict=True)]
    pairs = list(combinations(range(56), 2))
    norm = fsum((x[i]-x[j])**2 for i,j in pairs)
    return fsum((x[i]-x[j])*(y[i]-y[j]) for i,j in pairs)/norm if norm else 0.


def _targets(sample, point, cutoff):
    btc = sample['BTC']
    require(len(btc) == 360 and all(type(b['t']) is int and b['t'] == cutoff-i*BAR and
            number(b['c']) and b['c'] > 0 and number(b['v']) and b['v'] >= 0
            for i,b in enumerate(reversed(btc), 1)), 'Invalid BTC history')
    turnover = fsum(b['c']*b['v'] for b in btc if b['t'] >= cutoff-7*DAY)/7
    compare(point['btc_volume'], turnover, 'BTC turnover')
    # breadth_check.verify independently validated the votes and the ten base controls.
    base = point['base']
    names = base['eligible']
    n = len(names)
    usable = n >= 4 and turnover >= 2_000_000
    permit = usable and base['down'] > n//2
    require(point['usable'] is usable and point['permitted'] is permit, 'Wrong permission')
    expected = {k:{} for k in POLICIES}
    if not usable:
        require(point['raw_beta'] is None and point['beta'] is None, 'Unexpected hedge fit')
        return expected

    expected.update(base['policies'])
    raw = _slope(sample, names, cutoff)
    beta = min(2., max(0., raw))
    compare(point['raw_beta'], raw, 'regression slope')
    compare(point['beta'], beta, 'constrained slope')
    require(0 <= point['beta'] <= 2, 'Out-of-bounds hedge ratio')
    gross = -fsum(expected['Always short'].values())
    # Match the passive short budget until both sides together would exceed 2G.
    size = gross if beta <= 1 else 2*gross/(1+beta)
    short = dict.fromkeys(names, -size/n)
    hedge = {'BTC': size*beta} if beta else {}
    expected['Always hedged'] = short | hedge
    if permit:
        expected['Fitted hedge'] = short | hedge
        expected['Dollar hedge'] = dict.fromkeys(names, -gross/n) | {'BTC': gross}
        expected['Matched short'] = short
        expected['BTC leg'] = hedge
    return expected


def _verify(data, signals, first, days):
    require(type(data) is dict and 'BTC' in data and type(signals) is dict and
            type(first) is type(days) is int and first >= 60 and days > first and
            (days-first)%7 == 0, 'Invalid factor calendar')
    base_audit = breadth_check.verify(data, {d:p['base'] for d,p in signals.items()}, first, days)
    start = data['BTC'][0]['t']
    require(type(start) is int and start%DAY == 0, 'Invalid BTC start')
    active = usable = 0
    error = base_audit['max_weight_error']
    for day in range(first, days, 7):
        p = signals[day]
        cutoff = start + day*DAY
        require(type(p) is dict and set(p) == FIELDS and
                type(p['asof']) is type(p['last_label']) is int and
                p['asof'] == p['last_label'] == p['base']['asof'] == cutoff,
                'Incorrect hedge fields or clock')
        sample = {c:rows[(day-60)*6:day*6] for c,rows in data.items()}
        require(p['source'] == digest(sample) and
                p['id'] == digest({k:v for k,v in p.items() if k != 'id'})[:20],
                'Unbound hedge signal')
        expected = _targets(sample, p, cutoff)
        require(type(p['policies']) is dict and set(p['policies']) == POLICIES, 'Incorrect policy roster')
        for name, weights in expected.items():
            actual = p['policies'][name]
            require(type(actual) is dict and set(actual) == set(weights), 'Wrong positions in '+name)
            for coin,target in weights.items():
                compare(actual[coin], target, name+' weight')
                error = max(error, abs(actual[coin]-target))
            require(fsum(map(abs,actual.values())) <= .24+1e-12, 'Gross exposure exceeded')
        active += p['permitted']
        usable += p['usable']
    return dict(weeks=len(signals), active=active, usable=usable, max_weight_error=error)


def verify(data, signals, first, days):
    """Validate every scheduled record using only observations before its cutoff."""
    try:
        return _verify(data, signals, first, days)
    except (ArithmeticError, TypeError, KeyError, IndexError, AttributeError) as exc:
        raise ValueError('Malformed factor data or signal') from exc
