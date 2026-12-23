"""Rebuild UTC closing equity and position P&L from signed quantities and cash flows.

The decision and execution replays validate the inputs first. This module never
uses reported realized P&L, entry prices, account balances or policy decisions.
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
from collections import defaultdict
from decimal import Decimal as D, localcontext
import json

from history import DAY, digest


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(x):
    require(type(x) in (int, float) and D(str(x)).is_finite(), 'Invalid cash flow')
    return D(str(x))


def unavailable(forecast):
    return bool(forecast.get('error') or forecast.get('version') == 'unavailable'
                or forecast['id'].startswith(('discovery-unavailable-', 'protect-'))
                or any(leg.get('regime') == 'Unavailable' for leg in forecast['legs'].values()))


def cashflow(kind, row):
    if kind == 'funding':
        return D(0), number(row['usd'])
    q = number(row['qty'])
    return q, -q * number(row['px']) - number(row['fee'])


def closed(events, start):
    # Funding can arrive after a reduction. Reassign it to the position that
    # was active at the settlement hour. At the same instant funding comes first.
    qty = net = D(0)
    result = []
    for stamp, priority, change, flow in sorted(events, key=lambda e: e[:2]):
        if not qty:
            require(priority == 1, 'Settlement without inventory')
            opened = stamp
        after = qty + change
        if abs(after) <= D('1e-10'):
            after = D(0)
        require(after * qty >= 0, 'Reversal without a closing fill')
        qty = after
        net += flow
        if not qty:
            if opened >= start:
                result.append(float(net))
            net = D(0)
    return result


def endpoints(db, p, cutoff):
    start = p['start']
    require(start <= cutoff <= p['end'] and cutoff % DAY == 0, 'Invalid comparison date')
    closes = {}
    prior = 0
    query = "SELECT id,t FROM ledger WHERE kind='mark' AND t>=? AND t<? ORDER BY id"
    for index, stamp in db.execute(query, (start - p['close_age_ms'], cutoff)):
        require(stamp > prior, 'Non-monotone comparison marks')
        prior = stamp
        closes[stamp - stamp % DAY + DAY] = (index, stamp)
    result = {}
    for boundary in range(start, cutoff + 1, DAY):
        require(boundary in closes, 'Missing UTC close')
        index, stamp = closes[boundary]
        require(0 < boundary - stamp <= p['close_age_ms'], 'Stale UTC close')
        result[index] = stamp
    return result


def reconstruct(db, p, cutoff):
    with localcontext() as context:
        context.prec = 40
        return _reconstruct(db, p, cutoff)


def _reconstruct(db, p, cutoff):
    ends = endpoints(db, p, cutoff)
    baseline = next(iter(ends))
    start = p['start']
    names = p['models'] + p['controls']
    cash = {name: D(10000) for name in names}
    pos = defaultdict(D)
    adjustments = defaultdict(D)
    funding = defaultdict(D)
    fees = defaultdict(D)
    events = defaultdict(list)
    path = defaultdict(list)
    flags = defaultdict(set)
    outages = set()
    active = {}
    dates, coverage = [], []
    count = 0
    query = """SELECT id,t,kind,coin,body FROM ledger WHERE t<? AND kind IN
        ('mark','fill','shadow.fill','funding','shadow.funding','control','model','shadow.model')
        ORDER BY id"""
    for index, stamp, kind, coin, body in db.execute(query, (cutoff,)):
        if kind == 'control':
            require(stamp < start, 'Operator intervention')
            continue
        if kind == 'mark':
            if stamp < start - p['close_age_ms']:
                continue
            mark = json.loads(body)
            require(mark['policy'] == p['code'] and cash.keys() <= mark['shadow_net'].keys(),
                    'Different policy or missing member')
            for name in mark.get('halted', []):
                flags[name].add('Risk halt')
            if index < baseline:
                continue
            require(not (mark.get('degraded') or mark.get('unsettled')), 'Incomplete input or funding')
            if index == baseline:
                require(cash.keys() <= active.keys(), 'Missing forecast at enrollment')
                outages.update(n for n in names if active[n])
            count += 1
            if index not in ends:
                continue
            covered = mark['covered']
            if dates:
                duration = stamp - dates[-1][0]
                fraction = (covered - dates[-1][1]) / duration
                require(p['day_minimum'] <= fraction <= 1, 'Insufficient observed time')
                coverage.append(fraction)
            dates.append([stamp, covered])
            prices = {c: number(mark['markets'][c]['mark']) for c in p['markets']}
            for n in names:
                equity = cash[n] + sum(pos[n, c] * prices[c] for c in prices)
                observed = 10000 * (1 + mark['shadow_net'][n])
                require(equity > 0 and abs(equity - number(observed)) <= D('0.000001'),
                        'Closing equity mismatch for ' + n)
                # Retain the exact recorded rounding for Sharpe on low-volatility paths.
                path[n].append(observed)
            continue
        row = json.loads(body)
        name = p['primary']
        if kind.startswith('shadow.'):
            name, row = row['name'], row['data']
            kind = kind[7:]
        if name not in cash:
            continue
        if kind == 'model':
            active[name] = unavailable(row)
            if stamp >= start:
                if active[name]:
                    outages.add(name)
                if row.get('error') or row.get('version') == 'unavailable':
                    flags[name].add('Forecast unavailable')
            continue
        require(coin in p['markets'], 'Unregistered asset')
        quantity, flow = cashflow(kind, row)
        cash[name] += flow
        pos[name, coin] += quantity
        if abs(pos[name, coin]) <= D('1e-10'):
            pos[name, coin] = D(0)
        when = row['h'] if kind == 'funding' else stamp
        require(when <= stamp, 'Future settlement')
        events[name, coin].append((when, int(kind == 'fill'), quantity, flow))
        if stamp >= start:
            if kind == 'funding':
                funding[name] += flow
            else:
                fees[name] += number(row['fee'])
                adjustments[name] += max(D(0), number(row['slippage']))
    require(len(dates) == len(ends), 'Missing closing equity')
    evidence, costs = {}, {}
    for n in names:
        episodes = [x for c in p['markets'] for x in closed(events[n, c], start)]
        evidence[n] = dict(equity=path[n], episodes=episodes, extra=float(fees[n] + adjustments[n]),
                           flags=sorted(flags[n]))
        costs[n] = dict(fees=float(fees[n]), slippage=float(adjustments[n]), funding=float(funding[n]))
    holds = {n: ['Forecast unavailable'] for n in sorted(outages)}
    summary = dict(baseline=dates[0][0], close=dates[-1][0], marks=count, holds=holds,
                   minimum_coverage=min(coverage, default=None), observed_ms=dates[-1][1]-dates[0][1],
                   costs=costs, endpoints=digest(dates), evidence=digest(evidence))
    return evidence, summary
