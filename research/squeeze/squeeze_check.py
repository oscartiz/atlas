"""Audit weekly squeeze forecasts independently of the fitted selector."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from functools import cache
from heapq import nsmallest
from itertools import pairwise
from math import fsum, log, tanh
from statistics import stdev

import breadth
from breadth_check import compare, number, require
from history import BAR, DAY, digest


FIELDS = {'id', 'asof', 'last_label', 'train', 'count', 'base', 'features',
          'probability', 'eligible', 'policies', 'reference'}
WEEK = 7*DAY


def _vector(ticks, cutoff):
    """Use UTC ends to identify daily closes. Preserve float order for the training digest."""
    sample = [ticks[t] for t in range(cutoff-4*WEEK, cutoff, BAR)]
    require(all(number(b['o']) and b['o'] > 0 and number(b['c']) and b['c'] > 0
                and number(b['v']) and b['v'] >= 0 for b in sample), 'Invalid price or volume')
    prices = [sample[0]['o']] + [b['c'] for b in sample if (b['t']+BAR) % DAY == 0]
    moves = [log(q/p) for p,q in pairwise(prices)]
    split = cutoff-WEEK
    old = sum(b['v']*b['c'] for b in sample if b['t'] < split)/21
    new = sum(b['v']*b['c'] for b in sample if b['t'] >= split)/7
    return [tanh(log(prices[28]/prices[21])/.12), tanh(log(prices[28]/prices[0])/.25),
            tanh(stdev(moves)/.04-1), tanh(log((new+1)/(old+1))), tanh(max(moves[21:])/.08)]


def _training(ticks, vector, origin, cutoff):
    rows = []
    # Count backwards from the decision, embargoing the unfinished holding week.
    for lag in range(27, 1, -1):
        t = cutoff-lag*WEEK
        if t < origin+4*WEEK:
            continue
        for coin, history in ticks.items():
            entry, exit_ = history[t+BAR], history[t+WEEK+BAR]
            require(exit_['t'] < cutoff and all(number(b['o']) and b['o'] > 0
                    for b in (entry, exit_)), 'Invalid label prices or lookahead')
            y = int(exit_['o']/entry['o'] >= 1.05)
            rows.append([(t-origin)//DAY, coin, vector(coin,t), y])
    require(len(rows) >= 32, 'Too few matured observations')
    return rows


def _probability(rows, vector, prior):
    # The training sequence is in date and symbol order, so a stable tie goes to the first row.
    def distance(row):
        return sum((row[2][i]-vector[i])**2 for i in range(5))

    positives = sum(r[3] for r in nsmallest(32, rows, key=distance))
    return (positives+16*prior)/48


def _positions(record, ref, probs):
    active = ref['eligible']
    require(record['reference'] == ref['id'] and record['eligible'] == active,
            'Mismatched eligibility or breadth reference')
    full = dict.fromkeys(active, -.12/len(active)) if len(active) >= 4 else {}
    kept = {c:w for c,w in full.items() if probs[c] < 1/3}
    matched = dict.fromkeys(active, fsum(kept.values())/len(active)) if kept else {}
    expected = ref['policies'] | {'Equal short':full, 'Squeeze filter':kept,
                                  'Same gross short':matched}
    policies = record['policies']
    require(type(policies) is dict and set(policies) == set(expected), 'Incorrect strategy roster')
    for name, weights in expected.items():
        actual = policies[name]
        require(type(actual) is dict and set(actual) == set(weights), 'Incorrect targets for '+name)
        for c,w in weights.items():
            compare(actual[c], w, name+' weight')
        require(fsum(map(abs,actual.values())) <= .12+1e-12, 'Excess gross exposure')
    return len(full), len(kept)


def _verify(data, records, first, days):
    require(type(first) is type(days) is int and 91 <= first < days and first%7 == days%7 == 0
            and type(data) is dict and type(records) is dict and all(type(d) is int for d in records)
            and set(records) == set(range(first, days, 7)), 'Incorrect forecast schedule')
    names = sorted(set(data)-{'BTC'})
    require(len(names) >= 4 and all(type(c) is str and c for c in names), 'Invalid market set')
    origin = data[names[0]][0]['t']
    require(type(origin) is int and origin%DAY == 0 and all(len(series) == 6*days and
            all(type(b['t']) is int and b['t'] == origin+i*BAR for i,b in enumerate(series))
            for series in data.values()), 'Incorrect UTC grid')
    ticks = {c:{b['t']:b for b in data[c]} for c in names}

    @cache
    def vector(coin, t):
        return _vector(ticks[coin], t)

    active = kept = available = training = 0
    for day in range(first, days, 7):
        cutoff = origin+day*DAY
        r = records[day]
        require(type(r) is dict and set(r) == FIELDS and type(r['asof']) is type(r['last_label']) is int
                and r['asof'] == cutoff and r['last_label'] == cutoff-WEEK+BAR, 'Invalid forecast clock')
        require(r['id'] == digest({k:v for k,v in r.items() if k != 'id'})[:20], 'Unbound forecast')
        rows = _training(ticks, vector, origin, cutoff)
        base = sum(row[3] for row in rows)/len(rows)
        require(type(r['count']) is int and r['count'] == len(rows) and r['train'] == digest(rows)
                and number(r['base']) and r['base'] == base, 'Incorrect training history or prior')
        inputs = {c:vector(c,cutoff) for c in names}
        require(type(r['features']) is dict and all(type(v) is list for v in r['features'].values())
                and digest(inputs) == digest(r['features']), 'Incorrect forecast inputs')
        probs = {c:_probability(rows, x, base) for c,x in inputs.items()}
        stored = r['probability']
        require(type(stored) is dict and set(stored) == set(names)
                and all(number(stored[c]) and stored[c] == p for c,p in probs.items()),
                'Incorrect nearest-neighbor forecast')
        ref = breadth.point({c:[ticks[c][t] for t in range(cutoff-60*DAY, cutoff, BAR)]
                             for c in names}, cutoff)
        pool, selected = _positions(r, ref, probs)
        training += len(rows)
        active += int(selected>0)
        kept += selected
        available += pool
    return dict(weeks=len(records), forecasts=len(names)*len(records), training_rows=training,
                active=active, abstentions=len(records)-active, eligible_slots=available,
                retained=kept, filtered=available-kept)


def verify(data, records, first, days):
    """Rebuild all features, matured labels, neighbor votes and targets before simulation."""
    try:
        return _verify(data, records, first, days)
    except (ArithmeticError, TypeError, KeyError, IndexError, AttributeError) as exc:
        raise ValueError('Malformed squeeze history or forecast') from exc
