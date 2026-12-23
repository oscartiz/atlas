"""Independent arithmetic check for the locked, matched 90-day paper trial.

The caller authenticates the ledger prefix and reconstructs each account's
daily dollar equity, closed episodes, stress charge and interruption flags.
This module reads no files and has no dependency on the registered scorer.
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
from functools import lru_cache
from hashlib import sha256
from heapq import nsmallest
from itertools import accumulate, combinations, pairwise
import json
from math import fsum, isclose, isfinite, sqrt
from random import Random
import re


DAY = 86_400_000
# SHA-256 of all prospective.json fields except the id and four timestamps.
# This pins the code, cohort, risk limits and statistical design independently.
DESIGN = 'f4a9649a254ee1b5bc5e79d1ef2dc493f032abc31b126ef26b596c0ba8255000'
DATES = {'created', 'start', 'interim', 'end'}
HEADER = {'id', 'start', 'interim', 'end', 'horizon', 'elapsed', 'days', 'asof',
          'errors', 'rows', 'phase', 'approved_for_trading', 'anchor', 'checksum'}
FLAGS = {'Risk halt', 'Forecast unavailable'}


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _number(x):
    return type(x) in (int, float) and isfinite(x)


def _digest(data, omit):
    body = {key: value for key, value in data.items() if key not in omit}
    return sha256(json.dumps(body, sort_keys=True, separators=(',', ':'),
                             allow_nan=False).encode()).hexdigest()


def _header(p, report):
    _check(type(p) is dict and p['id'] == _digest(p, {'id'})
           and _digest(p, DATES | {'id'}) == DESIGN, 'unregistered scoring design')
    _check(all(type(p[k]) is int and p[k] > 0 for k in DATES)
           and p['start'] == (p['created'] // DAY + 1) * DAY
           and p['interim'] == p['start'] + 30 * DAY
           and p['end'] == p['start'] + 90 * DAY, 'invalid review calendar')
    _check(type(report) is dict and set(report) == HEADER
           and report['checksum'] == _digest(report, {'checksum'}), 'invalid checkpoint')
    _check(report['id'] == p['id'] and all(type(report[k]) is int and report[k] == p[k]
           for k in ('start', 'interim', 'end', 'horizon')), 'checkpoint registration mismatch')
    anchor = report['anchor']
    _check(type(anchor) is list and len(anchor) == 2 and type(anchor[0]) is int
           and anchor[0] > 0 and re.fullmatch('[a-f0-9]{64}', anchor[1]), 'invalid mark anchor')
    days = report['days']
    _check(all(type(report[k]) is int for k in ('asof', 'elapsed', 'days'))
           and days == report['elapsed'] == min(90, (report['asof'] - p['start']) // DAY)
           and days > 0 and report['errors'] == [] and report['approved_for_trading'] is False
           and report['phase'] == ('complete' if days == 90 else 'observing'),
           'invalid observation window or trading approval')
    return days


def _sharpe(daily):
    # Pairwise squared differences give sample variance without subtracting
    # nearly equal moments, including the exactly constant series case.
    n = len(daily)
    if n < 10:
        return None
    variance = fsum((x - y) ** 2 for x, y in combinations(daily, 2)) / (n * (n - 1))
    return fsum(daily) / n * sqrt(365) / sqrt(variance) if variance else None


def _measure(account, days):
    _check(type(account) is dict and set(account) == {'equity', 'episodes', 'extra', 'flags'},
           'malformed account evidence')
    path, trades = account['equity'], account['episodes']
    extra, flags = account['extra'], account['flags']
    _check(type(path) is list and len(path) == days + 1
           and all(_number(x) and x > 0 for x in path), 'invalid equity path')
    _check(type(trades) is list and all(_number(x) for x in trades)
           and _number(extra) and extra >= 0, 'invalid episodes or stress cost')
    _check(type(flags) is list and flags == sorted(FLAGS.intersection(flags)),
           'invalid interruption flags')
    daily = [after / before - 1 for before, after in pairwise(path)]
    return dict(daily=daily, net=path[-1] / path[0] - 1,
                stress=(path[-1] - extra) / path[0] - 1,
                drawdown=1 - min(x / peak for x, peak in zip(path, accumulate(path, max))),
                sharpe=_sharpe(daily), trades=len(trades),
                expectancy=fsum(trades) / len(trades) if trades else None)


@lru_cache(maxsize=1)
def _indices():
    """Expand each draw into 90 individual days, truncating only its final block."""
    rng = Random(193037)
    draws = []
    for _ in range(12_000):
        sample = []
        for _ in range(0, 90, 7):
            start = rng.randrange(90)
            sample.extend((start + offset) % 90 for offset in range(7))
        draws.append(tuple(sample[:90]))
    return tuple(draws)


@lru_cache(maxsize=32)
def _bound(values):
    # Registered zero-based index floor(12000 * .05 / 24) = 25. Sum each
    # expanded sample directly, independently of the scorer's block totals.
    means = (fsum(map(values.__getitem__, sample)) / 90 for sample in _indices())
    return nsmallest(26, means)[-1]


def _gates(p, name, results, evidence):
    """Check each threshold separately so numerical tolerances cannot change a decision."""
    row = results[name]
    peers = p['controls'] + ([p['primary']] if name != p['primary'] else [])
    reasons = {
        'Too few completed positions': (row['trades'] < p['min_episodes'],),
        'Net expectancy or cost stress failed': (
            row['expectancy'] is None or row['expectancy'] <= 0, row['stress'] <= 0),
        'Drawdown limit reached': (row['drawdown'] >= p['limits']['max_drawdown'],),
        'Control interrupted': tuple(bool(evidence[c]['flags']) for c in p['controls']),
        'No risk-adjusted lead': (row['sharpe'] is None or row['sharpe'] <= 0,
            *(row['sharpe'] is None or results[c]['sharpe'] is None
              or row['sharpe'] <= results[c]['sharpe'] for c in peers)),
        'No adjusted statistical lead': tuple(row['adjusted_lower_daily'][c] <= 0
                                              for c in ['Cash', *p['controls']]),
    }
    return reasons


def _verify(p, report, evidence):
    days = _header(p, report)
    names = p['models'] + p['controls']
    _check(type(evidence) is dict and set(evidence) == set(names), 'evidence roster mismatch')
    _check(type(report['rows']) is list and len(report['rows']) == len(names)
           and all(type(r) is dict for r in report['rows'])
           and [r['name'] for r in report['rows']] == names, 'score roster mismatch')
    actual = {row['name']: row for row in report['rows']}
    expected = {name: _measure(evidence[name], days) for name in names}
    errors = []
    bounds = 0

    def compare(field, found, target, tolerance=2e-12):
        if target is None:
            _check(found is None, f'{field} must be undefined')
            return
        _check(_number(found) and _number(target)
               and isclose(found, target, abs_tol=tolerance, rel_tol=2e-12),
               f'{field} mismatch')
        errors.append(abs(found - target))

    for name in names:
        model = name in p['models']
        row, ref = actual[name], expected[name]
        fields = set(ref) | {'name', 'role', 'eligible', 'failures'}
        if model and days == 90:
            fields.add('adjusted_lower_daily')
        _check(set(row) == fields and row['role'] == ('model' if model else 'benchmark'),
               f'{name} fields or role mismatch')
        _check(type(row['trades']) is int and row['trades'] == ref['trades'],
               f'{name} episode count mismatch')
        _check(type(row['daily']) is list and len(row['daily']) == days,
               f'{name} daily length mismatch')
        for found, target in zip(row['daily'], ref['daily']):
            compare(f'{name} daily return', found, target)
        for metric in ('net', 'stress', 'sharpe', 'drawdown', 'expectancy'):
            compare(f'{name} {metric}', row[metric], ref[metric],
                    1e-8 if metric == 'expectancy' else 2e-12)
        if model and days == 90:
            claims = row['adjusted_lower_daily']
            _check(type(claims) is dict and set(claims) == {'Cash', *p['controls']},
                   f'{name} bound roster mismatch')
            lower = ref['adjusted_lower_daily'] = {}
            for control in claims:
                base = [0.] * days if control == 'Cash' else expected[control]['daily']
                lower[control] = _bound(tuple(x - y for x, y in zip(ref['daily'], base)))
                compare(f'{name} vs {control} lower bound', claims[control], lower[control])
                bounds += 1

    for name in names:
        row = actual[name]
        failures = list(evidence[name]['flags'])
        if name in p['models']:
            if days < 90:
                failures.append('Observation period incomplete')
            else:
                gates = _gates(p, name, expected, evidence)
                _check(_gates(p, name, actual, evidence) == gates, f'{name} threshold mismatch')
                failures.extend(reason for reason, tests in gates.items() if any(tests))
        eligible = name in p['models'] and not failures
        _check(row['failures'] == failures and row['eligible'] is eligible,
               f'{name} failures or eligibility mismatch')
    return dict(accounts=len(names), bounds=bounds, max_error=max(errors))


def verify(protocol, report, evidence):
    """Return checked account and bound counts and maximum absolute numerical error."""
    try:
        return _verify(protocol, report, evidence)
    except (ArithmeticError, KeyError, TypeError, IndexError, RecursionError) as exc:
        raise ValueError('malformed matched comparison') from exc
