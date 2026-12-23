"""Reconcile a flat, single-entry testnet rehearsal against the owner's information API.

Only capture() uses the already connected read client. The replay path takes saved
data and cannot sign, place orders, retrieve credentials or contact the exchange.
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
from collections import Counter
from decimal import Decimal as D, DecimalException, localcontext
import json

from gateway import CANCELED, REJECTED, GuardError, _decimal, _require

HOUR = 3_600_000
MAX_HOURS = 499
MODE = 'disabled'


def review(reason, **values):
    return dict(state='review_required', reason=reason, **values)


def _timestamp(t):
    _require(type(t) is int and t > 0, 'invalid exchange timestamp')
    return t


def _window(start, end):
    _require(0 <= _timestamp(end) - _timestamp(start) <= MAX_HOURS * HOUR,
             'ambiguous or excessive history window')


def _page(rows, cap=500):
    # Never silently accept pagination. This controller serves one small IOC
    # and a bounded set of reductions, under the range API's smallest page cap.
    _require(type(rows) is list and len(rows) < cap, 'incomplete history page')
    return rows


def capture(session):
    """Return a bounded, read-only account history once confirmed flat."""
    session._check_endpoint()
    row = session.db.execute(
        "SELECT detail FROM events WHERE kind='equity' ORDER BY id LIMIT 1").fetchone()
    start = json.loads(row[0])['account_ms']
    end = session.flat_snapshot['time']
    _window(start, end)
    api, owner = session.info, session.account
    mode = api.query_user_abstraction_state(owner)
    if mode != MODE:
        return dict(block='unsupported closing account mode')
    changes = api.user_non_funding_ledger_updates(owner, start, end)
    _require(type(changes) is list, 'missing ledger updates')
    # A dedicated account cannot have any of these updates, even if they net
    # to zero. Do not save counterparties or wait for other history calls.
    if changes:
        return dict(block='non-funding ledger activity', non_funding_updates=len(changes))
    data = dict(version=1, start=start, end=end, abstraction=mode, orders=[], fills=[],
                funding=[], non_funding_updates=0)
    try:
        orders = _page(api.historical_orders(owner), 2000)
        # Omit unrelated prior history. An order opened earlier but updated inside
        # this window must be retained so it can block reconciliation.
        for row in orders:
            if max(_timestamp(row['statusTimestamp']), _timestamp(row['order']['timestamp'])) >= start:
                data['orders'].append(row)
        data['fills'] = _page(api.user_fills_by_time(owner, start, end, aggregate_by_time=False))
        data['funding'] = _page(api.user_funding_history(owner, start, end))
    except GuardError:
        data['block'] = 'invalid or potentially truncated history'
    except Exception as exc:
        # Preserve observed orders and fills through a later endpoint outage.
        data['incomplete'] = type(exc).__name__
    return data


def _orders(data, intents, start, end):
    actual = {}
    for row in _page(data['orders'], 2000):
        order = row['order']
        oid = order['oid']
        _require(type(oid) is int and oid > 0 and oid not in actual,
                 'invalid or duplicate historical order')
        actual[oid] = row
    expected = []
    last = start
    for intent in intents:
        plan, result = json.loads(intent['plan']), json.loads(intent['result'])
        if 'oid' not in result:
            _require(intent['state'] == 'rejected', 'missing execution identifier')
            continue
        oid = result['oid']
        _require(type(oid) is int and oid in actual, 'missing historical order')
        row = actual.pop(oid)
        order, status = row['order'], row['status']
        created = _timestamp(order['timestamp'])
        settled = _timestamp(row['statusTimestamp'])
        qty = _decimal(plan['qty'])
        _require(start < created and last <= created <= settled <= end
                 and created == result['order_time'] and settled == result['settled_ms']
                 and plan['account_ms'] <= created <= plan['expiry']
                 and status == result['exchange_status']
                 and order['cloid'] == plan['cloid'] and order['coin'] == plan['coin']
                 and order['reduceOnly'] is plan['reduce_only'] and order['tif'] == 'Ioc'
                 and order['isTrigger'] is False and order['orderType'] == 'Limit'
                 and order['side'] == ('B' if qty > 0 else 'A')
                 and _decimal(order['origSz']) == abs(qty)
                 and _decimal(order['limitPx']) == _decimal(plan['price']),
                 'historical order disagrees with intent or settlement')
        filled = abs(_decimal(result['qty']))
        remaining = _decimal(order['sz'])
        _require((status in REJECTED and not filled and 0 <= remaining <= abs(qty)
                  and result['state'] == 'rejected')
                 or ((status in CANCELED or (status == 'filled' and filled > 0))
                     and remaining == abs(qty) - filled
                     and (filled or result['state'] == 'canceled')),
                 'historical order status or residual mismatch')
        expected.extend(result['fills'])
        last = settled
    _require(not actual, 'unrelated historical order')
    return expected


def _trades(rows, expected, start, end):
    """Check *all* fills and independently compute gross P&L from signed notional."""
    def key(f):
        _require(type(f['oid']) is int and type(f['tid']) is int
                 and start < _timestamp(f['time']) <= end, 'invalid trade identity')
        return f['coin'], f['time'], f['tid']

    rows = _page(rows)
    actual = {key(f): f for f in rows}
    _require(len(actual) == len(rows) == len(expected), 'missing, duplicate or unrelated fill')
    gross = fees = position = D(0)
    transitions = []
    for item in expected:
        f = actual.pop(key(item), None)
        _require(f is not None and f == item and f['crossed'] is True
                 and f['feeToken'] == 'USDC' and f['side'] in ('A', 'B')
                 and _decimal(f['startPosition']) == position,
                 'account history differs from execution fill')
        signed = _decimal(f['sz']) * (1 if f['side'] == 'B' else -1)
        position += signed
        transitions.append((f['time'], position))
        gross -= signed * _decimal(f['px'])
        fees += _decimal(f['fee'])
    _require(not position and not actual, 'remaining exposure or unmatched fills')
    return gross, fees, transitions


def _payments(rows, coin, start, end, transitions):
    # Require a venue payment for each UTC boundary held. Never infer funding
    # from a cash residual or interpolate an unavailable oracle price.
    by_hour = {}
    for item in _page(rows):
        time = _timestamp(item['time'])
        hour = time // HOUR * HOUR
        _require(start < time <= end and time - hour < 60_000 and hour not in by_hour,
                 'duplicate or misplaced funding payment')
        by_hour[hour] = item
    total = D(0)
    cursor = 0
    held = D(0)
    for hour in range((start // HOUR + 1) * HOUR, end + 1, HOUR):
        while cursor < len(transitions) and transitions[cursor][0] < hour:
            held = transitions[cursor][1]
            cursor += 1
        item = by_hour.pop(hour, None)
        _require(bool(held) == bool(item), 'missing or unearned funding payment')
        _require(cursor == len(transitions) or
                 transitions[cursor][0] > (item['time'] if item else hour),
                 'funding and fills overlap')
        if item is None:
            continue
        delta = item['delta']
        amount, rate = _decimal(delta['usdc']), _decimal(delta['fundingRate'])
        _require(delta['type'] == 'funding' and delta['coin'] == coin
                 and _decimal(delta['szi']) == held and (not amount or amount * held * rate < 0),
                 'funding instrument, size or sign mismatch')
        total += amount
    _require(not by_hour, 'unmatched funding payment')
    return total


def _reconcile(data, observations, confirmation, intents, coin, gross, fees):
    start, end = data['start'], data['end']
    _window(start, end)
    _require(type(data['version']) is int and data['version'] == 1
             and data['abstraction'] == MODE and intents
             and json.loads(intents[0]['plan'])['abstraction'] == MODE,
             'no eligible entry or unsupported account mode')
    _require(type(data['non_funding_updates']) is int and data['non_funding_updates'] == 0,
             'non-funding ledger activity')
    samples = [json.loads(x['detail']) for x in observations]
    stamps = [_timestamp(x['account_ms']) for x in samples]
    closing = json.loads(confirmation['detail'])
    initial, final = (_decimal(s['equity']) for s in (samples[0], samples[-1]))
    entry = json.loads(intents[0]['plan'])
    _require(stamps == sorted(stamps) and start == stamps[0] <= entry['account_ms']
             and end == stamps[-1] == closing['account_ms']
             and initial == _decimal(entry['equity']) and final == _decimal(closing['cash']),
             'flat cash or time evidence mismatch')
    expected = _orders(data, intents, start, end)
    pnl, cost, path = _trades(data['fills'], expected, start, end)
    _require(pnl == gross and cost == fees, 'trade cash disagrees with realized P&L or fees')
    funding = _payments(data['funding'], coin, start, end, path)
    net = pnl - cost + funding
    residual = final - initial - net
    values = dict(start_ms=start, end_ms=end, fills=len(path), round_trip=bool(path),
                  funding_entries=len(data['funding']),
                  opening_equity=str(initial), closing_equity=str(final), gross=str(pnl),
                  fees=str(cost), funding=str(funding), net=str(net), unexplained=str(residual))
    if residual:
        return review('unexplained cash movement', **values)
    return dict(state='reconciled', **values)


def _check_history(events, latest):
    """A retry can add late rows. It cannot retract incompatible earlier observations."""
    def counts(rows):
        return Counter(json.dumps(row,sort_keys=True,allow_nan=False) for row in rows)

    known = {key:counts(latest[key]) for key in ('orders','fills','funding')}
    previous_end = latest['start']
    flat_id = None
    previous_cash = None
    for e in events:
        if e['kind'] == 'stop':
            _require(json.loads(e['detail'])['reason'] != 'unsupported account mode',
                     'unsupported account mode observed during hold')
        elif e['kind'] == 'confirmed_flat':
            flat_id = e['id']
            snap = json.loads(e['detail'])
            cash = _decimal(snap['cash'])
            _require(previous_cash is None or cash == previous_cash,
                     'cash changed between flat observations')
            previous_cash = cash
            _require(previous_end <= _timestamp(snap['account_ms']) <= latest['end'],
                     'closing account clock regressed')
            previous_end = snap['account_ms']
        elif e['kind'] == 'account_history':
            record = json.loads(e['detail'])
            _require(flat_id is not None and record['flat_id'] == flat_id,
                     'unbound account history')
            flat_id = None
            if 'error' in record and 'evidence' not in record:
                continue
            data = record['evidence']
            _require('block' not in data and data['non_funding_updates'] == 0
                     and data['abstraction'] == MODE, 'disqualifying account activity observed')
            _require(data['start'] == latest['start'] and data['end'] == previous_end,
                     'inconsistent history window')
            for key in known:
                _require(counts(data[key]) <= known[key], 'history contradicts earlier observation')


def replay(events, observations, confirmation, intents, coin, gross, fees):
    """Use only evidence tied to the most recent flat observation."""
    if confirmation is None:
        return review('no confirmed flat account')
    rows = [e for e in events if e['id'] > confirmation['id'] and e['kind'] == 'account_history']
    if len(rows) != 1 or events[-1]['id'] != rows[0]['id']:
        return review('missing or superseded account history')
    try:
        record = json.loads(rows[0]['detail'])
        _require(record['flat_id'] == confirmation['id'], 'account history bound to another snapshot')
        if 'error' in record:
            return review('account history unavailable')
        latest = record['evidence']
        if 'incomplete' in latest:
            return review('account history unavailable')
        if 'block' in latest:
            if latest['block'] == 'non-funding ledger activity':
                return review('non-funding ledger activity')
            return review('incompatible account history')
        _check_history(events, latest)
        with localcontext() as ctx:
            ctx.prec = 60
            return _reconcile(latest, observations, confirmation, intents, coin, gross, fees)
    except GuardError as exc:
        return review(str(exc))
    except (KeyError, IndexError, DecimalException, ValueError, TypeError):
        return review('malformed account evidence')
