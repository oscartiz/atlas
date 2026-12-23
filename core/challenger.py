"""A causal online ensemble of price trends, relative strength, and breakouts.

Training happens inside each prefix. A forecast made for UTC midnight uses only
information through the previous 16:00 UTC. Execution has an eight-hour embargo.
No fitted parameters carried over from the later Atlas study.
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
from math import exp, sqrt, log, tanh
from statistics import fmean

from history import COINS, DAY, digest
from risk import FEE

NAME = "Adaptive breakout"
EXPERTS = ("fast trend", "medium trend", "slow trend", "channel", "relative strength")
PRIOR = (.10, .20, .30, .20, .20)
ONE_WAY = FEE + .00030
WARM = 128
WINDOW = 60


def features(series, d):
    stop = d*3-1
    daily = [series[stop-1-k*3]['c'] for k in range(60)]
    mean = lambda n: fmean(daily[:n])
    returns = [log(a/b) for a,b in zip(daily[:20],daily[1:21])]
    vol = max(.010, sqrt(fmean(r*r for r in returns)))
    # A soft crossover avoids assigning a full vote to a near-tie.
    trend = [tanh(log(mean(short)/mean(long))/(vol*sqrt(long/12)))
             for short,long in ((5,20),(10,40),(20,60))]
    tail = series[stop-1-3*30:stop-1]
    low,high = min(b['l'] for b in tail),max(b['h'] for b in tail)
    channel = max(-1.,min(1.,2*(daily[0]-low)/max(high-low,1e-9)-1))
    momentum = log(daily[0]/daily[28]) / (vol*sqrt(28))
    rate = sum(sum(r['rates']) for r in series[stop-9:stop])/3.
    return dict(vol=vol,trend=trend,channel=channel,momentum=momentum,rate=rate)


def observations(data,d):
    x = {c:features(data[c],d) for c in COINS}
    for c,peer in zip(COINS,reversed(COINS)):
        a = x[c]
        spread = tanh(a['momentum']-x[peer]['momentum'])
        a['votes'] = [*a['trend'],a['channel'],spread]
    return x


def forecast(data,d,history):
    """Exponentially discounted, risk-normalized net specialist returns.

    Each reward uses an executed daily open to the following daily open. The
    latest label ends at day d-1, so the current opening print is never used.
    """
    if d < WARM:
        raise ValueError("insufficient signal history")
    legs = {}
    for c in COINS:
        series = data[c]
        values = [0.]*len(EXPERTS)
        for j in range(d-WINDOW-1,d-1):
            i = j*3
            realized = series[i+3]['o']/series[i]['o']-1
            realized -= sum(sum(b['rates']) for b in series[i:i+3])
            previous, current = history[j-1][c],history[j][c]
            decay = .5**((d-2-j)/30)
            for k,vote in enumerate(current['votes']):
                net = vote*realized-abs(vote-previous['votes'][k])*ONE_WAY
                values[k] += decay*max(-3.,min(3.,net/current['vol']))
        # Bound the influence of any short sequence of returns.
        raw = [p*exp(max(-1.25,min(1.25,r*.15))) for p,r in zip(PRIOR,values)]
        weights = [x/sum(raw) for x in raw]
        point = history[d][c]
        contributions = [w*v for w,v in zip(weights,point['votes'])]
        consensus = sum(contributions)
        # Funding is a hurdle for crowded trades. Receiving it cannot generate an entry.
        hurdle = .22 + min(.30,max(0.,point['rate']*(1 if consensus>=0 else -1)*200))
        size = min(.20,.004/point['vol'])
        target = 0.
        if abs(consensus)>=hurdle:
            target = round(size*max(-1.,min(1.,consensus*1.65))/.025)*.025
        top = EXPERTS[max(range(len(values)),key=lambda k:abs(contributions[k]))]
        legs[c] = dict(fraction=target,confidence=abs(consensus),weights=weights,
                    features=point,rewards=values,hurdle=hurdle,
                    regime='Trend' if abs(consensus)>=hurdle else 'Mixed',
                    reason=f"{top.capitalize()} leads at {consensus:+.2f}" if target else
                           f"Agreement {abs(consensus):.2f} below {hurdle:.2f}")
    model = dict(name=NAME,version='breakout-1',asof=data[COINS[0]][0]['t']+d*DAY,legs=legs)
    model['id']=digest(model)[:16]
    return model


def generate(data,first,end):
    if first<WARM or end<first:
        raise ValueError('not enough observations')
    x = {j:observations(data,j) for j in range(first-WINDOW-2,end)}
    return {d:forecast(data,d,x) for d in range(first,end)}
