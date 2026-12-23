"""Prequential challenger forecasts. Mirrors share market data, never capital or trades."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from history import COINS, BAR, DAY, digest
from model import signals, PRIORS, BENCH, VERSION
from risk import INITIAL

CONTROL = BENCH[1]
# Fixed challenger. A trend/relative mix minus carry exposure on aligned momentum.
NEW = 'Trend consensus'


def forecasts(data, incumbent):
    start = data[COINS[0]][0]['t']
    end = data[COINS[0]][-1]['t'] + BAR
    d = (end-start-BAR)//DAY
    _, raw = next(signals(data,d,d))
    out = {k:v for k,v in raw.items() if k in PRIORS or k==CONTROL}
    for leg in out[CONTROL]['legs'].values():
        leg.update(reason='20/60 moving average control',confidence=1.,regime='Control')
    top = out['Adaptive trend']['legs']
    legs = {}
    for c,leg in top.items():
        x = leg['features']
        score = .55*x['trend']+.25*x['relative']+.2*x['ridge']
        legs[c] = dict(fraction=round(score*min(.20,.0045/x['vol'])/.025)*.025 if abs(score)>=.3 else 0.,
                       regime=leg['regime'],reason='Predeclared shadow trend mix',confidence=abs(score))
    out[NEW] = dict(legs=legs)
    for name,x in out.items():
        x.update(name=name,asof=start+d*DAY,version=VERSION)
        x['id'] = digest(x)[:16]
    return {incumbent:out[incumbent], **out}


def review(books, marks, covered, t):
    """Prospective paper comparison against simultaneous controls. Never deploys."""
    from risk import portfolio
    result = []
    for name,b in books.items():
        a = b['a']
        p = portfolio(a,marks)
        result.append(dict(name=name,started=b.get('started',next(iter(books.values())).get('started')),
                    hours=(covered-b.get('covered_at_start',0))/3600000,
                    version=b.get('tag'),net=p['equity']/INITIAL-1,
                    worst=b.get('worst',0.),fees=a['fees'],funding=a['funding'],
                    fills=b.get('fills',0),round_trips=b.get('trades',0),halt=a['halt']))
    return dict(t=t,covered_hours=covered/3600000,rows=result)
