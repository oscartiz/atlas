"""Cost-aware 24-hour signal calibration. Read-only research, never a trade instruction."""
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

from history import DAY, COINS
from model import EXPERTS
from research import SLIPPAGE
from risk import FEE

FAMILY = 'Carry blend'
THRESHOLDS = (.17, .25, .35)
WINDOW = 180
PRIOR = 30


def check(ok, message):
    if not ok:
        raise ValueError(message)


def number(x):
    return type(x) in (float, int) and math.isfinite(x)


def band(score):
    check(number(score) and 0 <= score <= 1, 'invalid strength')
    return sum(score >= t for t in THRESHOLDS)


def label(side, entry, exit, settlements):
    """Hypothetical unit-notional round trip. Funding values are signed cash flows."""
    check(number(side) and side in (-1, 1), 'invalid direction')
    check(all(number(p) and p > 0 for p in (entry, exit)), 'invalid price')
    check(isinstance(settlements, (list, tuple)) and len(settlements) == 24,
          'require 24 hourly settlements')
    for pair in settlements:
        check(isinstance(pair, (list, tuple)) and len(pair)==2 and number(pair[0])
              and abs(pair[0]) <= .005 and number(pair[1]) and pair[1]>0, 'invalid settlement')
    gross = side * (exit - entry) / entry
    funding = -side * math.fsum(r*p for r,p in settlements) / entry
    slippage = SLIPPAGE * (entry + exit) / entry
    fees = FEE * (entry*(1+side*SLIPPAGE) + exit*(1-side*SLIPPAGE)) / entry
    net = gross + funding - slippage - fees
    check(number(net), 'invalid profit')
    return dict(gross=gross, funding=funding, slippage=slippage, fees=fees, net=net, win=int(net>0))


def fit(rows, cutoff):
    """At midnight d, d-1's 24-hour outcome is unavailable until after 04 UTC."""
    check(type(cutoff) is int and cutoff % DAY == 0, 'cutoff must be UTC midnight')
    by_band = [[] for _ in range(4)]
    seen = set()
    for item in rows:
        day = item['day']
        check(type(day) is int, 'invalid outcome day')
        if not cutoff-(WINDOW+1)*DAY <= day <= cutoff-2*DAY:
            continue
        i, coin, ret = item['band'], item['coin'], item['net']
        check(day % DAY == 0 and coin in COINS and type(i) is int and 0 <= i <= 3
              and number(ret), 'invalid calibration row')
        check((day,coin) not in seen, 'duplicate calibration row')
        seen.add((day,coin))
        by_band[i].append(ret)
    active = [x for sample in by_band[1:] for x in sample]
    n = len(active)
    baseline = (sum(x>0 for x in active)+1)/(n+2)
    mean = fmean(active) if active else 0.
    bands = [dict(n=len(sample),
                  probability=(sum(x>0 for x in sample)+PRIOR*baseline)/(len(sample)+PRIOR),
                  expectancy=(math.fsum(sample)+PRIOR*mean)/(len(sample)+PRIOR))
             for sample in by_band]
    return dict(n=n, baseline=baseline, mean=mean, bands=bands)


def accept(band, probability, expectancy):
    check(type(band) is int and 0<=band<=3 and number(probability)
          and 0<=probability<=1 and number(expectancy), 'invalid estimate')
    return band > 0 and probability > .5 and expectancy > 0


def predict(model, coin, fitted):
    """Recover direction even for a weak score where the portfolio abstained."""
    leg = model['legs'][coin]
    score = sum(w*leg['features'][k] for w,k in zip(model['weights'], EXPERTS, strict=True))
    strength = leg['confidence']
    group = band(strength)
    check(math.isclose(abs(score), strength, rel_tol=0, abs_tol=1e-12) and score != 0,
          'ambiguous signal direction')
    fraction = leg['fraction']
    check(number(fraction) and (fraction==0 or (group>0 and score*fraction>0)),
          'signal disagrees with abstention rule')
    if fraction==0:
        group = 0  # A volatility-scaled target may also round down to zero.
    est = fitted['bands'][group]
    p, mu = est['probability'], est['expectancy']
    return dict(coin=coin, score=strength, fraction=fraction, side=1 if score>0 else -1,
                band=group, probability=p, expectancy=mu, n=est['n'], baseline=fitted['baseline'],
                eligible=accept(group,p,mu))


def summary(rows):
    """Score active recommendations. Band 0 describes hypothetical abstained signals."""
    def metrics(xs):
        if not xs:
            return dict(n=0, wins=0, win_rate=None, predicted=None, mean=None,
                        expected=None, brier=None, reference=None, improvement=None)
        wins = sum(x['win'] for x in xs)
        score = fmean((x['probability']-x['win'])**2 for x in xs)
        base = fmean((x['baseline']-x['win'])**2 for x in xs)
        return dict(n=len(xs), wins=wins, win_rate=wins/len(xs),
                    predicted=fmean(x['probability'] for x in xs),
                    mean=fmean(x['net'] for x in xs), expected=fmean(x['expectancy'] for x in xs),
                    brier=score, reference=base, improvement=base-score)
    return dict(active=metrics([r for r in rows if r['band']]),
                kept=metrics([r for r in rows if r['eligible']]),
                bands=[metrics([r for r in rows if r['band']==i]) for i in range(4)])
