"""Causal expert aggregation with a pooled, rolling ridge return model.
A day indexed d is forecast using candles strictly before d 00:00 UTC.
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
import math
from statistics import fmean

from history import BAR, DAY, COINS, digest

VERSION = "atlas-1.0"
EXPERTS = ("trend", "relative", "carry", "pullback", "ridge")
PRIORS = {
    "Adaptive trend": (.64, .08, .08, .08, .12),
    "Relative value": (.06, .66, .1, .06, .12),
    "Carry blend": (.1, .12, .54, .10, .14),
    "Ridge blend": (.14, .08, .08, .10, .60),
    "Balanced": (.25, .20, .18, .17, .20),
}
BENCH = ('Equal buy & hold', '20/60 trend', 'Cash')
WARMUP = 400
FOLDS = 3
VALID = 80
HOLDOUT = 160


def dot(a, b):
    return sum(x*y for x,y in zip(a,b))


def fit(rows):
    # Solve (X'X + lambda I)b=X'y via Cholesky. All features are bounded.
    n = len(rows[0][0])
    g = [[120.*(i==j) for j in range(n)] for i in range(n)]
    v = [0.] * n
    for x,y in rows:
        for i,a in enumerate(x):
            v[i] += a*y
            for j in range(i+1):
                g[i][j] += a*x[j]
    for i in range(n):
        for j in range(i+1):
            z = g[i][j] - dot(g[i][:j],g[j][:j])
            g[i][j] = math.sqrt(z) if i==j else z/g[j][j]
        v[i] = (v[i] - dot(g[i][:i],v[:i]))/g[i][i]
    for i in reversed(range(n)):
        v[i] = (v[i] - sum(g[j][i]*v[j] for j in range(i+1,n)))/g[i][i]
    return v


def clip(x, limit=1.):
    return min(limit,max(-limit,x))


def features(bars, i):
    close = bars[i-1]['c']
    changes = [math.log(bars[j]['c']/bars[j-1]['c']) for j in range(i-120,i)]
    vol = max(.009, math.sqrt(6*fmean(x*x for x in changes)))
    def move(d):
        return math.tanh(math.log(close/bars[i-1-6*d]['c'])/(vol*math.sqrt(d)))
    fast, mid, slow = (move(d) for d in (7,28,90))
    trend = .25*fast+.4*mid+.35*slow
    recent = sum(b['v'] for b in bars[i-6:i])
    norm = sum(b['v'] for b in bars[i-126:i-6])/20
    surge = math.tanh(math.log(max(1.,recent)/max(1.,norm)))
    funding = sum(sum(b['rates']) for b in bars[i-42:i])/7
    carry = -math.tanh(funding/.0005)
    deviation = move(2)
    pullback = -.7*deviation + .3*trend
    short = fmean(b['c'] for b in bars[i-120:i])
    long = fmean(b['c'] for b in bars[i-360:i])
    regime = ('High volatility' if vol>.045 else
              'Uptrend' if trend>.36 else 'Downtrend' if trend<-.36 else 'Range')
    return dict(close=close,vol=vol,trend=trend,carry=carry,pullback=pullback,
                regime=regime,ma=1 if short>long else -1,
                x=[fast,mid,slow,deviation,surge,carry,mid*surge,carry*mid,
                   deviation*surge,math.tanh(vol/.03-1)])


def signals(data, first, last):
    """Yield daily forecasts indexed by UTC day (day zero = corpus start).
    Computing the signal for d never indexes a candle from day d or later.
    """
    if first < 390:
        raise ValueError('not enough training history')
    f, rows, predictions = {}, {}, {}
    for d in range(first-280, last+1):
        i = 6*d
        fs = f[d] = {c:features(data[c], i) for c in COINS}
        for c, other in zip(COINS, reversed(COINS)):
            s = fs[c]
            s['relative'] = clip(1.7*(s['trend']-fs[other]['trend']))
            s['x'].append(s['relative'])
            if d >= first-277:
                old = f[d-3][c]
                rate = sum(sum(b['rates']) for b in data[c][i-18:i])
                y = (s['close']/old['close']-1-rate)/(old['vol']*math.sqrt(3))
                rows.setdefault(d,[]).append((old['x'],clip(y,2.5)))
        if d < first-90:
            continue
        beta = fit([r for day in range(d-179,d+1) for r in rows[day]])
        for c in COINS:
            s = fs[c]
            s['ridge'] = math.tanh(4*dot(s['x'], beta))
            s['trend'] = clip(s['trend']*1.5)
            s['scale'] = min(.20, .0045/s['vol'])
        predictions[d] = {c:[fs[c][k]*fs[c]['scale'] for k in EXPERTS] for c in COINS}
        if d<first:
            continue
        # Mirror descent on 89 fully observed daily returns. Cost for target turnover.
        reward = [0.]*len(EXPERTS)
        for j in range(d-90,d-1):
            for c in COINS:
                bars = data[c]
                a = 6*j+1  # delayed execution at 04:00
                ret = bars[a+6]['o']/bars[a]['o']-1 - sum(sum(b['rates']) for b in bars[a:a+6])
                prev = predictions[j-1][c] if j>d-90 else [0.]*len(EXPERTS)
                for k,w in enumerate(predictions[j][c]):
                    reward[k] += w*ret - .00075*abs(w-prev[k])
        out = {}
        for name,prior in PRIORS.items():
            raw = [p*math.exp(clip(12*r,1.5)) for p,r in zip(prior,reward)]
            weights = [r/sum(raw) for r in raw]
            legs = {}
            for c,s in fs.items():
                score = dot(weights, predictions[d][c])/s['scale']
                # Shrink noisy estimates to zero. Coarse steps to control turnover.
                frac = round(clip(score*1.65)*s['scale']/.025)*.025 if abs(score)>=.17 else 0.
                top = max(EXPERTS,key=lambda k:abs(weights[EXPERTS.index(k)]*s[k]))
                legs[c] = dict(fraction=frac, confidence=abs(score), regime=s['regime'],
                    reason=(f"{top.capitalize()} leads, score {score:+.2f}" if frac else
                            f"Weak agreement ({score:+.2f}), abstain"),
                    features={k:s[k] for k in (*EXPERTS,'vol','x')})
            out[name] = dict(legs=legs, weights=weights, beta=beta, reward=reward)
        for name in BENCH:
            out[name] = dict(legs={c:dict(fraction=.2*(1 if name==BENCH[0] else
                fs[c]['ma'] if name==BENCH[1] else 0)) for c in COINS})
        yield d, out


def current(data, family):
    start = data[COINS[0]][0]['t']
    end = data[COINS[0]][-1]['t']+BAR
    d = (end-start-BAR)//DAY  # one full candle embargo
    _, models = next(signals(data,d,d))
    chosen = models[family]
    chosen.update(name=family, asof=start+d*DAY, version=VERSION)
    chosen['id'] = digest(chosen)[:16]
    return chosen
