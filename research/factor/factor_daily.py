"""Cross-check all complete and partial UTC days from the JTO funding response."""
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
from decimal import Decimal
from datetime import datetime, UTC
import json
import factor_data as d
from history import EVIDENCE, HOUR
from residual_model import check

DAILY=EVIDENCE/'factor-jto-daily.json'


def verify(raw,doc):
    q=doc['query']
    check(q==dict(coin='JTO',start_ms=d.p.RATES+HOUR//2,end_ms=d.p.END+HOUR//2-1000),
          'wrong independent query interval')
    sums=defaultdict(list)
    for event in raw['rates'][q['coin']]:
        check(event['coin']==q['coin'] and q['start_ms']<=event['time']<=q['end_ms'],
              'incorrect comparison market or date')
        day=datetime.fromtimestamp(event['time']/1000,UTC).date().isoformat()
        sums[day].append(Decimal(event['fundingRate']))
    rows=doc['rows']
    check(len(rows)==len(sums) and [r['date'] for r in rows]==sorted(sums),'unmatched daily grid')
    for row in rows:
        items=sums[row['date']]
        check(row['n_events']==len(items) and
              abs(sum(items)-Decimal(str(row['funding_rate'])))<=Decimal('1e-10'),
              'reported daily aggregate differs')
    return len(rows),sum(len(v)==24 for v in sums.values())


if __name__=='__main__':
    raw,_=d.read()
    days,complete=verify(raw,json.loads(DAILY.read_text()))
    print('JTO daily aggregates agree on',days,'dates including',complete,'complete days')

