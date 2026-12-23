"""Independent reconstruction of the weekly breadth signal and nine controls."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from fractions import Fraction
from itertools import pairwise
from math import fsum, isclose, isfinite, log, sqrt

from history import BAR, DAY, digest


MODEL = 'Majority short'
POLICIES = {MODEL, 'Cash', 'Always short', 'Downtrends only', 'Graded breadth',
            'Equal weights on majority', 'Fixed six percent short', 'Equal long',
            'Simple trend', 'Funding spread'}
FIELDS = {'asof', 'last_label', 'inputs', 'eligible', 'down', 'strength',
          'volatility', 'scale', 'policies', 'source', 'id'}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(x):
    return type(x) in (int, float) and isfinite(x)


def compare(actual, expected, label):
    require(number(actual) and isclose(actual, expected, rel_tol=2e-12, abs_tol=2e-14),
            'Incorrect ' + label)


def volatility(values):
    mean = fsum(values)/56
    return sqrt(fsum((v - mean)**2 for v in values)/55)


def observations(rows, cutoff, saved):
    require(len(rows) == 360 and all(type(b['t']) is int and b['t'] == cutoff - k*BAR
            and number(b['c']) and b['c'] > 0 and number(b['v']) and b['v'] >= 0
            for k, b in enumerate(reversed(rows), 1)), 'Incorrect signal history')
    closes = [b['c'] for b in rows if (b['t'] + BAR) % DAY == 0]
    week = [b for b in rows if b['t'] >= cutoff - 7*DAY]
    require(len(week) == 42 and all(len(b['rates']) == 4 and
            all(number(x) and abs(x) <= .005 for x in b['rates']) for b in week),
            'Incorrect funding inputs')
    funding = sum(Fraction(str(x)) for b in week for x in b['rates'])
    volume = fsum(b['c'] * b['v'] for b in week)/7
    fast, slow = fsum(closes[40:])/20, fsum(closes)/60
    returns = [log(q/p) for p, q in pairwise(closes[3:])]
    sigma = max(.015, volatility(returns))
    eligible, down = volume >= 2_000_000, fast < slow
    expected = dict(volume=volume, fast=fast, slow=slow, volatility=sigma, funding=float(funding))
    require(set(saved) == set(expected) | {'eligible', 'down'} and
            saved['eligible'] is eligible and saved['down'] is down, 'Incorrect market classification')
    for field, value in expected.items():
        compare(saved[field], value, field)
    return eligible, down, returns, 1/sigma, funding


def targets(sample, point, cutoff):
    require(set(point['inputs']) == set(sample), 'Incorrect input roster')
    active, bears, returns, inv, funding = [], set(), {}, {}, {}
    for c in sample:
        valid, down, returns[c], inv[c], funding[c] = observations(sample[c], cutoff, point['inputs'][c])
        if valid:
            active.append(c)
            if down:
                bears.add(c)
    n = len(active)
    require(point['eligible'] == active and type(point['down']) is int
            and point['down'] == len(bears), 'Incorrect vote')
    expected = {k:{} for k in POLICIES}
    full = scale = strength = 0.
    if n >= 4:
        normalizer = .12/fsum(inv[c] for c in active)

        def portfolio(selected):
            fractions = {c:-inv[c]*normalizer if c in selected else 0. for c in active}
            sigma = volatility([fsum(w*returns[c][i] for c,w in fractions.items()) for i in range(56)])
            multiplier = .003/sigma if sigma > .003 else 1.
            return {c:w*multiplier for c,w in fractions.items()}, sigma, multiplier

        passive, full, scale = portfolio(active)
        expected['Always short'] = passive
        expected['Downtrends only'] = portfolio(bears)[0]
        if len(bears) > n//2:
            strength = (len(bears) - (n - len(bears)))/n
            expected[MODEL] = passive
            expected['Graded breadth'] = {c:strength*w for c,w in passive.items()}
            expected['Equal weights on majority'] = dict.fromkeys(active, -.12*scale/n)
        expected['Fixed six percent short'] = dict.fromkeys(active, -.06/n)
        expected['Equal long'] = dict.fromkeys(active, .12/n)
        expected['Simple trend'] = {c:(-.12 if c in bears else .12)/n for c in active}
        # Inclusive rank counts omit everyone tied across the second-place cutoff.
        low = [c for c in active if sum(funding[j] <= funding[c] for j in active) <= 2]
        high = [c for c in active if sum(funding[j] >= funding[c] for j in active) <= 2]
        if len(low) == len(high) == 2:
            expected['Funding spread'] = dict.fromkeys(low, .03) | dict.fromkeys(high, -.03)
    for field, value in (('strength', strength), ('volatility', full), ('scale', scale)):
        compare(point[field], value, field)
    return expected


def _verify(data, signals, first, days):
    names = sorted(set(data) - {'BTC'})
    require(type(first) is type(days) is int and 60 <= first < days and len(names) >= 4
            and all(len(rows) == 6*days for rows in data.values()), 'Invalid calendar')
    start = data[names[0]][0]['t']
    require(type(start) is int and start % DAY == 0 and type(signals) is dict
            and all(type(d) is int for d in signals) and set(signals) == set(range(first, days, 7)),
            'Incorrect weekly schedule')
    traded = 0
    error = 0.
    for day in range(first, days, 7):
        point = signals[day]
        cutoff = start + day*DAY
        sample = {c:data[c][6*(day-60):6*day] for c in names}
        require(set(point) == FIELDS and type(point['asof']) is type(point['last_label']) is int
                and point['asof'] == point['last_label'] == cutoff, 'Incorrect forecast time')
        require(point['source'] == digest(sample) and
                point['id'] == digest({k:v for k,v in point.items() if k != 'id'})[:20],
                'Unbound signal')
        expected = targets(sample, point, cutoff)
        require(set(point['policies']) == POLICIES, 'Incorrect policy roster')
        for name, weights in expected.items():
            actual = point['policies'][name]
            require(type(actual) is dict and set(actual) == set(weights), 'Incorrect targets for ' + name)
            for c, target in weights.items():
                compare(actual[c], target, name + ' weight')
                error = max(error, abs(actual[c] - target))
            require(fsum(map(abs, actual.values())) <= .12 + 1e-12, 'Excess exposure')
        traded += int(bool(expected[MODEL]))
    return dict(weeks=len(signals), traded_weeks=traded, abstentions=len(signals)-traded,
                max_weight_error=error)


def verify(data, signals, first, days):
    """Verify every forecast before execution. A traded week means a nonempty model target."""
    try:
        return _verify(data, signals, first, days)
    except (ArithmeticError, TypeError, KeyError, IndexError, AttributeError) as exc:
        raise ValueError('Malformed breadth inputs or signals') from exc
