"""Translate 4h paper history to a separate eight-hour breakout simulation."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from challenger import NAME, generate, WARM
from history import BAR, DAY, COINS, digest, require_grid


def prepare(data,cutoff):
    end = cutoff+BAR
    out = {}
    for c in COINS:
        bars = data[c][-WARM*6:]
        require_grid(bars,end-WARM*DAY,end,BAR,c)
        rows = []
        for a,b in zip(bars[::2],bars[1::2],strict=True):
            if len(a['rates'])!=4 or len(b['rates'])!=4:
                raise ValueError('incomplete settlement window')
            rows.append(dict(t=a['t'],o=a['o'],h=max(a['h'],b['h']),l=min(a['l'],b['l']),
                             c=b['c'],v=a['v']+b['v'],rates=a['rates']+b['rates']))
        out[c] = rows
    return out


def attach(fc,data,cutoff):
    if NAME in fc or not fc:
        raise ValueError('invalid or duplicate account')
    try:
        model = generate(prepare(data,cutoff),WARM,WARM+1)[WARM]
        if model['asof']!=cutoff+BAR:
            raise ValueError('unexpected decision schedule')
        # Paper forecasts use the 00 UTC reference followed by a 04 UTC action.
        model['decision_time'] = model['asof']
        model['observed_through'] = model['decision_time']-2*BAR
        model['asof'] = cutoff
    except Exception as exc:
        # Keep this failure out of the incumbent. Leave a durable zero-target decision.
        model = dict(name=NAME,asof=cutoff,version='unavailable',error=str(exc)[:120],
            legs={c:dict(fraction=0.,confidence=0.,regime='Unavailable',
                    reason='Breakout forecast unavailable') for c in COINS})
    model['id'] = digest({k:v for k,v in model.items() if k!='id'})[:16]
    fc[NAME] = model
