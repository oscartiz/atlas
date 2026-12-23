"""Additional diagnostic controls, with the same entry/cost/stop treatment as the model."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import json
from history import DAY, HOUR, COINS, EVIDENCE, canonical, digest, write, load
from hourly import PRICES, DIAGNOSTIC
from research import compact, interval, PLAN
from evaluation import simulate
from model import signals, HOLDOUT, BENCH


def run():
    report = json.loads(DIAGNOSTIC.read_text())
    plan = json.loads(PLAN.read_text())
    data, prices = load(), load(PRICES)
    if digest(data)!=report['data_sha256'] or digest(prices)!=report['hourly_sha256']:
        raise ValueError("corpus checksum")
    cut = plan['cut']
    for c in COINS:
        for j,b in enumerate(prices[c]):
            b['rates'] = [data[c][cut*6+j//4]['rates'][j%4]]
    fc = {d-cut:v for d,v in signals(data,cut,cut+HOLDOUT-1)}
    for m in fc.values():
        m['Capped trend'] = m[BENCH[1]]
        m['Capped long'] = m[BENCH[0]]
    base = report['rows'][0]
    rows = []
    for control in ('Capped trend','Capped long'):
        row = simulate(prices,fc,control,0,HOLDOUT,per_day=24)
        delta = [a-b for a,b in zip(base['daily'],row['daily'],strict=True)]
        rows.append(dict(**compact(row),model_minus_control_daily_95=interval(delta)))
    pnl = base['net']*10000
    attrib = dict(price_before_costs=pnl-base['funding']+base['fees']+base['slippage'],
                  fees=-base['fees'],slippage=-base['slippage'],funding=base['funding'],net=pnl)
    result = dict(controls=rows,attribution=attrib,source=digest(report))
    path = EVIDENCE/'controls.json'
    if path.exists() and path.read_text()!=canonical(result):
        raise ValueError('diagnostic replay changed')
    write(path,canonical(result).encode())
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    run()
