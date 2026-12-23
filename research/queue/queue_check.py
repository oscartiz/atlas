"""Rebuild every eligible and skipped opportunity from public events.

The audit uses exact rational arithmetic. It does not call the execution model.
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
from bisect import bisect_left, bisect_right
from collections import Counter
from decimal import Decimal
from fractions import Fraction as F
import re


_SIZE = {'BTC': F(2, 1000), 'ETH': F(6, 100)}
_HEAD = {'t', 'coin', 'side', 'reason'}
_DETAIL = {'initial', 'arrival', 'fallback', 'joined', 'at', 'through', 'late', 'paths'}
_FIELDS = {'maker', 'taker', 'left', 'fees', 'cost'}
_DECIMAL = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]{1,2})?')


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _number(text):
    _require(type(text) is str and len(text) <= 64 and _DECIMAL.fullmatch(text),
             'Expected decimal string')
    return F(Decimal(text))


def _tapes(sessions):
    """Index bid/ask changes on both clocks. A disconnection starts a new index."""
    tapes = []
    ids = set()
    previous = 0
    for session in sessions:
        start, end = session['start'], session['end']
        _require(type(start) is type(end) is int and previous <= start <= end,
                 'Overlapping or invalid session')
        quotes = {c: [] for c in _SIZE}
        prints = {c: [] for c in _SIZE}
        previous = start
        for e in session['events']:
            _require(type(e) is list and len(e) == 8, 'Bad public event')
            local, kind, coin, venue, a, b, c, d = e
            _require(type(local) is type(venue) is int and previous <= local <= end and
                     venue > 0 and -400 <= local-venue <= 1500 and coin in _SIZE,
                     'Bad event clock or contract')
            previous = local
            if kind == 'q':
                q = quotes[coin]
                _require(not q or venue > q[-1][3], 'Regressed quote')
                bid, bid_qty, ask, ask_qty = map(_number, e[4:])
                _require(0 < bid < ask and min(bid_qty, ask_qty) > 0, 'Bad quote')
                q.append(e)
            else:
                key = (coin, venue, d)
                _require(kind == 'p' and a in ('A', 'B') and key not in ids and
                         type(d) is int and d >= 0, 'Bad or repeated print')
                ids.add(key)
                px, qty = _number(b), _number(c)
                _require(min(px, qty) > 0, 'Bad print size or price')
                prints[coin].append((local, venue, a, px, qty))
        previous = end
        tapes.append((start, end, quotes, prints))
    return tapes


def _snapshot(t, tape, coin):
    if tape is None:
        return 'session', None
    q = tape[2][coin]
    # The reference quote must have been observable locally at the decision.
    # The two subsequent selections are by venue time, then checked for receipt.
    index = min(bisect_right(q, t, key=lambda e: e[0]),
                bisect_right(q, t, key=lambda e: e[3]))
    if not index or q[index-1][3] < t-1500:
        return 'initial', None
    frames = [q[index-1]]
    target = t+400
    for missing in ('arrival', 'fallback'):
        i = bisect_left(q, target, key=lambda e: e[3])
        if i == len(q) or max(q[i][0], q[i][3]) > target+1500:
            return missing, None
        frames.append(q[i])
        target = q[i][3]+4400
    return None, frames


def _execution(r, sign, frames, prints):
    _require(set(r) == _HEAD | _DETAIL, 'Unexpected opportunity fields')
    for key, event in zip(('initial', 'arrival', 'fallback'), frames, strict=True):
        _require(r[key] == event, 'Wrong '+key+' quote')
    own, other = (4, 6) if sign == 1 else (6, 4)
    decision, arrival, fallback = frames
    posted = _number(decision[own])
    reference = _number(decision[other])
    join = posted == _number(arrival[own])
    _require(r['joined'] is join, 'Wrong join decision')
    at = through = late = F(0)
    if join:
        for local, venue, aggressor, price, qty in prints:
            if local > r['t']+9000:
                break
            age = venue-arrival[3]
            if not 0 < age < 3400 or aggressor != ('A' if sign == 1 else 'B'):
                continue
            distance = sign*(posted-price)
            if distance < 0:
                continue
            if distance == 0:
                at += qty
            else:
                through += qty
            if age >= 3000:
                late += qty
    _require(tuple(map(_number, (r['at'], r['through'], r['late']))) ==
             (at, through, late), 'Disputed print volumes')
    # Through prints bypass the displayed queue. Only at-price prints incur
    # the modeled queue ahead of the post. Prices never move the post.
    capacity = {'Cross': F(0), 'Through': through, 'Front': through+at,
                'Queue': through+max(0, at-_number(arrival[own+1]))}
    _require(type(r['paths']) is dict and set(r['paths']) == set(capacity),
             'Incorrect set of execution paths')
    target = _SIZE[r['coin']]
    mid = (posted+reference)/2
    for name, available in capacity.items():
        path = r['paths'][name]
        _require(type(path) is dict and set(path) == _FIELDS, 'Invalid path fields')
        book = arrival if name == 'Cross' else fallback
        px, depth = _number(book[other]), _number(book[other+1])
        post = min(target, available)
        # Exactly five adverse basis points is inside the collar.
        blocked = 2000*sign*(px-reference) > reference
        cross = 0 if blocked else min(target-post, depth)
        remaining = target-post-cross
        fee = (3*posted*post + 9*px*cross)/20000
        shortfall = sign*(posted*post + px*cross - mid*(target-remaining))
        expected = dict(maker=post, taker=cross, left=remaining, fees=fee, cost=fee+shortfall)
        for field, value in expected.items():
            _require(_number(path[field]) == value, 'Incorrect '+name+' '+field)


def _verify(raw, plan, rows):
    first = plan['start']
    _require(type(first) is int and first > 0 and type(raw['sessions']) is list and
             type(rows) is list and len(rows) == 192, 'Wrong execution schedule')
    tapes = _tapes(raw['sessions'])
    counts = Counter()
    for i in range(48):
        t = first+i*10000
        tape = next((x for x in tapes if x[0] <= t-1500 and x[1] >= t+9000), None)
        for j, coin in enumerate(('BTC', 'ETH')):
            reason, frames = _snapshot(t, tape, coin)
            for k, side in enumerate(('buy', 'sell')):
                r = rows[4*i+2*j+k]
                _require(type(r) is dict and type(r['t']) is int and
                         (r['t'], r['coin'], r['side'], r['reason']) == (t, coin, side, reason),
                         'Wrong opportunity, ordering or skip reason')
                if reason is not None:
                    _require(set(r) == _HEAD, 'Skipped opportunity has execution data')
                    counts['skipped'] += 1
                else:
                    _execution(r, 1-2*k, frames, tape[3][coin])
                    counts['valid'] += 1
                    counts['joined'] += int(r['joined'])
                    counts['paths'] += len(r['paths'])
    return dict(slots=48, rows=len(rows), valid=counts['valid'], skipped=counts['skipped'],
                joined=counts['joined'], paths=counts['paths'])


def verify(raw, plan, rows):
    """Check the complete 48-decision replay of an already validated capture."""
    try:
        return _verify(raw, plan, rows)
    except (IndexError, KeyError, TypeError, AttributeError, ArithmeticError) as exc:
        raise ValueError('Malformed queue replay') from exc
