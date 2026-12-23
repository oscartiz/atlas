"""Optional public Hyperliquid Watch aggregate. Never store identities or individual trades."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from datetime import datetime
from math import isfinite
import json
from urllib.request import urlopen
from history import COINS, now

URL = 'https://hyperliquidwatch.com/api/v1/liquidations/summary?window=1h'


def parse(raw, t):
    dt = int(datetime.fromisoformat(raw['asOf']).timestamp()*1000)
    if raw['window']!='1h' or raw['complete'] is not True or not -3000<=t-dt<=180000:
        raise ValueError('stale or incomplete liquidation summary')
    out = {c:dict(long=0.,short=0.) for c in COINS}
    for row in raw['byCoin']:
        if row['coin'] in COINS:
            values = dict(long=float(row['longUsd']), short=float(row['shortUsd']))
            if not all(0<=x and isfinite(x) for x in values.values()):
                raise ValueError('bad liquidation totals')
            out[row['coin']] = values
    return dict(t=dt,totals=out)


def fetch():
    with urlopen(URL,timeout=6) as r:
        if r.url!=URL:
            raise ValueError('unexpected redirect')
        return parse(json.loads(r.read(500_000)),now())
