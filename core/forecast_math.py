"""Independent numerical replay of Atlas 1.0's five learned daily forecasts.

Only the immutable pre-cutoff history and the supplied model records are inputs.
This module does not call the fitted model, its feature pipeline or its solver.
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
from math import exp, fsum, isfinite, log, sqrt, tanh

from history import BAR, COINS, DAY, digest


# Keep the audit specification separate from production defaults.
PRIORS = {
    'Adaptive trend': (.64, .08, .08, .08, .12),
    'Relative value': (.06, .66, .10, .06, .12),
    'Carry blend': (.10, .12, .54, .10, .14),
    'Ridge blend': (.14, .08, .08, .10, .60),
    'Balanced': (.25, .20, .18, .17, .20),
}
EXPERTS = ('trend', 'relative', 'carry', 'pullback', 'ridge')
TOLERANCE = 2e-11
TRAIN_DAYS = 180
DIM = 11
REWARD_DAYS = range(-90, -1)


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _prefix(data, cutoff):
    _check(type(cutoff) is int and cutoff > 0 and cutoff % DAY == 0, 'invalid UTC cutoff')
    _check(set(data) == set(COINS), 'invalid forecast universe')
    start = data[COINS[0]][0]['t']
    _check(type(start) is int and start >= 0 and start % DAY == 0 and
           cutoff - start >= 390 * DAY, 'insufficient or misaligned forecast history')
    count = (cutoff - start) // BAR
    result = {}
    for coin in COINS:
        rows = data[coin][:count]
        _check(len(rows) == count, 'missing pre-cutoff bars')
        for i, b in enumerate(rows):
            _check(type(b['t']) is int and b['t'] == start + i * BAR, 'invalid forecast grid')
            _check(all(_number(b[k]) for k in ('o', 'h', 'l', 'c', 'v'))
                   and 0 < b['l'] <= min(b['o'], b['c'])
                   and b['h'] >= max(b['o'], b['c']) and b['v'] >= 0, 'invalid candle')
            _check(isinstance(b['rates'], (list, tuple)) and len(b['rates']) == 4
                   and all(_number(x) and abs(x) <= .005 for x in b['rates']),
                   'invalid hourly funding')
        result[coin] = rows
    return result


def _bounded(x, bound=1.):
    return max(-bound, min(bound, x))


def _funding(bars, start, end):
    return fsum(r for bar in bars[start:end] for r in bar['rates'])


def _inputs(bars, day):
    """Day zero is the cutoff. Each input ends just before its own midnight."""
    end = len(bars) + 6 * day
    close = bars[end-1]['c']
    prices = [b['c'] for b in bars[end-121:end]]
    squared = fsum(log(b/a)**2 for a, b in zip(prices, prices[1:]))
    vol = max(.009, sqrt(squared / 20))
    fast, mid, slow, move2 = (
        tanh(log(close / bars[end-1-6*n]['c']) / (vol * sqrt(n))) for n in (7, 28, 90, 2)
    )
    trend = (.25 * fast + .40 * mid + .35 * slow)
    volume = fsum(b['v'] for b in bars[end-6:end])
    previous = fsum(b['v'] for b in bars[end-126:end-6]) / 20
    surprise = tanh(log(max(1., volume) / max(1., previous)))
    carry = -tanh(_funding(bars, end-42, end) / .0035)
    regime = ('High volatility' if vol > .045 else 'Uptrend' if trend > .36
              else 'Downtrend' if trend < -.36 else 'Range')
    return dict(close=close, raw_trend=trend, trend=_bounded(trend*1.5), vol=vol,
                carry=carry, pullback=.3*trend - .7*move2, regime=regime,
                x=[fast, mid, slow, move2, surprise, carry, mid*surprise,
                   carry*mid, move2*surprise, tanh(vol/.03 - 1)])


def _solve(matrix):
    """Gaussian elimination with partial pivoting on a copy of the augmented matrix."""
    a = [row[:] for row in matrix]
    for j in range(DIM):
        pivot = max(range(j, DIM), key=lambda i: abs(a[i][j]))
        a[j], a[pivot] = a[pivot], a[j]
        _check(abs(a[j][j]) > 1e-12, 'singular penalized regression')
        for i in range(j+1, DIM):
            factor = a[i][j] / a[j][j]
            for k in range(j+1, DIM+1):
                a[i][k] -= factor * a[j][k]
    beta = [0.] * DIM
    for i in reversed(range(DIM)):
        rhs = a[i][-1] - fsum(a[i][k] * beta[k] for k in range(i+1, DIM))
        beta[i] = rhs / a[i][i]
    return beta


def _rebuild(data):
    """Update sufficient statistics as each three-day label matures or expires."""
    first_label = REWARD_DAYS.start - TRAIN_DAYS + 1
    features = {}
    for day in range(first_label-3, 1):
        f = {coin: _inputs(data[coin], day) for coin in COINS}
        a, b = COINS
        relative = _bounded((f[a]['raw_trend'] - f[b]['raw_trend']) * 1.7)
        for coin, value in ((a, relative), (b, -relative)):
            f[coin]['relative'] = value
            f[coin]['x'].append(value)
        features[day] = f

    gram = [[120. if i == j else 0. for j in range(DIM+1)] for i in range(DIM)]

    def update(day, direction):
        for coin, bars in data.items():
            source = features[day-3][coin]
            end = len(bars) + 6*day
            change = features[day][coin]['close'] / source['close'] - 1
            net = change - _funding(bars, end-18, end)
            label = _bounded(net / (source['vol'] * sqrt(3)), 2.5)
            x = source['x']
            augmented = x + [label]
            for row, coeff in zip(gram, x, strict=True):
                factor = direction * coeff
                for j, value in enumerate(augmented):
                    row[j] += factor * value

    last = first_label-1
    performance = [[] for _ in EXPERTS]
    prev = {coin: [0.]*len(EXPERTS) for coin in COINS}
    for day in (*REWARD_DAYS, 0):
        for stamp in range(last+1, day+1):
            if stamp - TRAIN_DAYS >= first_label:
                update(stamp-TRAIN_DAYS, -1)
            update(stamp, 1)
        last = day
        beta = _solve(gram)
        for coin, bars in data.items():
            f = features[day][coin]
            f['ridge'] = tanh(4 * fsum(x*w for x, w in zip(f['x'], beta, strict=True)))
            f['scale'] = min(.20, .0045/f['vol'])
            if day == 0:
                continue
            # Only fully observed 04:00-to-04:00 returns earn a reward.
            entry = len(bars) + 6*day + 1
            outcome = bars[entry+6]['o']/bars[entry]['o'] - 1 - _funding(bars, entry, entry+6)
            for i, name in enumerate(EXPERTS):
                target = f[name] * f['scale']
                performance[i].append(target*outcome - .00075*abs(target-prev[coin][i]))
                prev[coin][i] = target
    return features[0], beta, [fsum(xs) for xs in performance]


def _verify(data, cutoff, forecasts):
    _check(isinstance(forecasts, dict) and forecasts and forecasts.keys() <= PRIORS.keys(),
           'expected at least one known learned forecast')
    data = _prefix(data, cutoff)
    inputs, beta, reward = _rebuild(data)
    errors = {}
    checked = 0

    def compare(field, values, expected):
        nonlocal checked
        _check(isinstance(values, list) and len(values) == len(expected), 'invalid '+field+' length')
        for value, reference in zip(values, expected, strict=True):
            _check(_number(value) and _number(reference), 'nonfinite '+field)
            gap = abs(value-reference)
            _check(gap <= TOLERANCE, 'forecast '+field+' mismatch')
            errors[field] = max(gap, errors.get(field, 0.))
            checked += 1

    for family, model in forecasts.items():
        _check(set(model) == {'name','asof','version','id','reward','beta','weights','legs'}
               and model['name'] == family and model['version'] == 'atlas-1.0'
               and type(model['asof']) is int and model['asof'] == cutoff
               and set(model['legs']) == set(COINS), 'forecast metadata mismatch')
        payload = {k:v for k,v in model.items() if k != 'id'}
        _check(model['id'] == digest(payload)[:16], 'invalid forecast ID')
        compare('beta', model['beta'], beta)
        compare('reward', model['reward'], reward)
        strength = [p*exp(_bounded(12*r, 1.5)) for p,r in zip(PRIORS[family],reward,strict=True)]
        weights = [x / fsum(strength) for x in strength]
        compare('weights', model['weights'], weights)
        for coin, f in inputs.items():
            leg = model['legs'][coin]
            _check(set(leg) == {'regime','confidence','fraction','reason','features'}
                   and leg['regime'] == f['regime'], 'forecast regime or schema mismatch')
            observed = leg['features']
            fields = (*EXPERTS, 'vol')
            _check(set(observed) == {*fields, 'x'}, 'forecast feature schema mismatch')
            compare('features', [observed[k] for k in fields], [f[k] for k in fields])
            compare('features', observed['x'], f['x'])
            parts = {key: w*f[key] for key,w in zip(EXPERTS,weights,strict=True)}
            score = fsum(parts.values())
            compare('confidence', [leg['confidence']], [abs(score)])
            steps = round(_bounded(score * 1.65) * f['scale'] / .025) if abs(score) >= .17 else 0
            _check(_number(leg['fraction']) and leg['fraction'] == steps*.025,
                   'forecast allocation mismatch')
            driver = max(parts, key=lambda k: abs(parts[k]))
            reason = (f'{driver.capitalize()} leads, score {score:+.2f}' if steps
                      else f'Weak agreement ({score:+.2f}), abstain')
            _check(leg['reason'] == reason, 'forecast rationale mismatch')
    return dict(asof=cutoff, last_bar_open=cutoff-BAR, latest_reward_end=cutoff-DAY+BAR,
                models=len(forecasts), legs=len(forecasts)*len(COINS),
                ridge_fits=len(REWARD_DAYS)+1, rows_per_fit=TRAIN_DAYS*len(COINS),
                reward_days=len(REWARD_DAYS), values_checked=checked,
                max_abs_error=max(errors.values()), max_errors=errors)


def verify(data, cutoff, forecasts):
    """Validate a nonempty subset of logged learned models or raise ValueError.

    Times asof, last_bar_open and latest_reward_end are UTC epoch milliseconds.
    Counts include model records, legs, distinct ridge fits, pooled rows per fit,
    reward days and scalar values compared with tolerance. max_errors gives the
    largest absolute difference per numeric field and max_abs_error the overall
    maximum. Metadata, IDs, regimes, target fractions and explanations must agree
    exactly. Bars starting at or after cutoff are never supplied to the fit.
    """
    try:
        return _verify(data, cutoff, forecasts)
    except (KeyError, TypeError, IndexError, AttributeError, ArithmeticError) as exc:
        raise ValueError('invalid forecast evidence') from exc
