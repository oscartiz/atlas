"""Reprice the four input policies from closed bars, without the forecast code."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import fsum, isfinite, log, sqrt

from history import BAR, DAY, digest
from policy_mix import EXPERTS


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(x):
    return type(x) in (int, float) and isfinite(x)


def compare(observed, expected, label):
    require(type(observed) is dict and observed.keys()==expected.keys() and
            all(number(observed[k]) and abs(observed[k]-v)<=1e-12 for k,v in expected.items()),
            'incorrect '+label)


def centered(series):
    mean = fsum(series)/len(series)
    return [v-mean for v in series]


def sigma(series):
    return sqrt(fsum(v*v for v in centered(series))/(len(series)-1))


def features(sample, cutoff):
    closes, changes, costs, liquid = {}, {}, {}, set()
    for c, bars in sample.items():
        require(len(bars)==360 and all(type(b['t']) is int and
                b['t']==cutoff+(i-360)*BAR and number(b['c']) and b['c']>0 and
                number(b['v']) and b['v']>=0 for i,b in enumerate(bars)),
                'invalid four-hour history')
        week = bars[-42:]
        require(all(len(b['rates'])==4 and all(number(r) and abs(r)<=.005 for r in b['rates'])
                    for b in week), 'incomplete funding history')
        # Preserve four-hour grouping for exact comparisons at the rank boundaries.
        costs[c] = sum(sum(b['rates']) for b in week)
        if sum(b['c']*b['v'] for b in week)/7 >= 2_000_000:
            liquid.add(c)
        p = closes[c] = [bars[i*6-1]['c'] for i in range(1,61)]
        changes[c] = [log(p[i]/p[i-1]) for i in range(4,60)]

    names = sorted(liquid-{'BTC'})
    inputs = {}
    if 'BTC' in liquid and len(names)>=4:
        x = centered(changes['BTC'])
        shrink = 14*.015**2
        for c in names:
            p = closes[c]
            spread = fsum(p[-20:])/20 - fsum(p)/60
            votes = [(p[-1]>p[-1-n])-(p[-1]<p[-1-n]) for n in (7,28,56)]
            y = centered(changes[c])
            slope = (fsum(a*b for a,b in zip(x,y))+shrink)/(fsum(a*a for a in x)+shrink)
            inputs[c] = dict(trend=(spread>0)-(spread<0),vote=sum(votes)/3,week=log(p[-1]/p[-8]),
                             month=log(p[-1]/p[-29]),carry=-costs[c],
                             sigma=max(.015,sigma(changes[c])),beta=min(2.5,max(.25,slope)))
    return inputs, changes


def targets(inputs, changes):
    books = {k:{} for k in EXPERTS}
    scales = {}
    if not inputs:
        return books, scales
    books['Dollar hedge 12'] = {'BTC':.06, **{c:-.06/len(inputs) for c in inputs}}
    # A tie wholly inside a selected pair is harmless. Only a cutoff tie vetoes both legs.
    ranked = sorted(inputs,key=lambda c:inputs[c]['carry'])
    if all(inputs[ranked[i-1]]['carry']!=inputs[ranked[i]]['carry'] for i in (2,-2)):
        books['Funding spread'] = {c:(-.03 if i<2 else .03)
                                   for i,c in enumerate(ranked[:2]+ranked[-2:])}
    norm = fsum(1/v['sigma'] for v in inputs.values())
    for name in ('Downtrends only','Crossover'):
        raw = {}
        for c,v in inputs.items():
            direction = min(v['trend'],0) if name=='Downtrends only' else v['trend']
            raw[c] = direction*.12/(norm*v['sigma'])
        portfolio = [fsum(w*changes[c][j] for c,w in raw.items()) for j in range(56)]
        scales[name] = .003/max(.003,sigma(portfolio))
        books[name] = {c:w*scales[name] for c,w in raw.items()}
    return books, scales


def verify(data, day, signal):
    """Verify a Sunday projection, reading only bars whose close is at or before cutoff."""
    try:
        require(type(day) is int and day>=60 and 'BTC' in data and len(data)>=5,
                'invalid decision history')
        cutoff = data['BTC'][0]['t']+day*DAY
        require(type(cutoff) is int and cutoff%(7*DAY)==3*DAY and
                type(signal['asof']) is type(signal['last_label']) is int and
                signal['asof']==signal['last_label']==cutoff, 'wrong decision time')
        sample = {c:bars[6*day-360:6*day] for c,bars in data.items()}
        require(digest(sample)==signal['source'], 'different market inputs')
        require(digest({k:v for k,v in signal.items() if k!='id'})[:20]==signal['id'],
                'different projection identity')
        inputs, changes = features(sample,cutoff)
        require(signal['inputs'].keys()==inputs.keys(),'different eligible markets')
        for c,values in inputs.items():
            compare(signal['inputs'][c],values,'features for '+c)
        books, scales = targets(inputs,changes)
        for name in EXPERTS:
            compare(signal['policies'][name],books[name],name+' targets')
        return dict(eligible=list(inputs),scale=scales)
    except (KeyError,IndexError,TypeError,AttributeError,ArithmeticError) as exc:
        raise ValueError('malformed policy projection') from exc
