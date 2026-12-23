"""Post-selection sensitivity analysis of the weekly funding control. No deployment."""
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
from datetime import datetime,UTC
from basket_data import ASSETS,PRECISION,WARM,DAYS,read
from basket_model import CARRY,spread
from basket_study import TRACE,REPORT,locked
from basket_sim import simulate
from basket_check import verify
from basket_diagnostics import attribution
from cohort import lower_bound
from history import EVIDENCE,digest,load,canonical,write

OUTPUT=EVIDENCE/'funding-concentration.json'


def summarize(data,points,stress):
    s,events=simulate(data,points,CARRY,WARM,DAYS,stress)
    proof=verify(events,s,PRECISION,stress)
    positions,assets=attribution(events,s)
    best=max(positions,key=lambda x:x['net'],default=None)
    without=s['net']*10000-(best['net'] if best else 0.)
    tail=lower_bound(s['daily'],dict(alpha=.05,tests=5,block_days=14,seed=481288,draws=12000))
    detail=dict(row={k:v for k,v in s.items() if k not in ('curve','daily')},verification=proof,
                trace_sha256=digest(events),best_position=best,ex_best_usd=without,asset=assets,
                profitable=sum(e['net']>0 for e in positions),daily_lower=tail)
    return s,detail


def exclusion(data,forecasts,c):
    points={}
    for d,p in forecasts.items():
        eligible=[name for name in p['eligible'] if name!=c]
        values={name:p['inputs'][name]['carry'] for name in eligible}
        weights=spread(values,eligible)
        points[d]=dict(asof=p['asof'],last_label=p['asof'],id=digest([p['id'],c])[:20],
                       policies={CARRY:weights})
    s,events=simulate(data,points,CARRY,WARM,DAYS)
    if any(x.get('coin')==c for x in events):
        raise ValueError('omitted coin in replay')
    proof=verify(events,s,PRECISION)
    return dict(excluded=c,net=s['net'],sharpe=s['sharpe'],trades=s['trades'],halt=s['halt'],
                drawdown=s['drawdown'],trace_sha256=digest(events),audit=proof)


def run():
    data=read()
    report=json.loads(REPORT.read_text())
    prior=load(TRACE)
    if report['lock']!=locked()['id'] or digest(prior)!=report['record'] or digest(data)!=report['data']:
        raise ValueError('original results changed')
    forecasts={p['day']:p for p in prior['predictions']}
    base,analysis=summarize(data,forecasts,1)
    if (base!=next(x for x in report['rows'] if x['name']==CARRY)
            or analysis['trace_sha256']!=report['audits'][CARRY]['trace']):
        raise ValueError('unreconciled comparison')
    _,stress=summarize(data,forecasts,2)
    removals=[exclusion(data,forecasts,c) for c in ASSETS]
    result=dict(source=digest(report),selected_after_evaluation=True,approved_for_trading=False,
                base=analysis,stress=stress,exclusions=removals)
    if OUTPUT.exists():
        if OUTPUT.read_text()!=canonical(result):
            raise ValueError('diagnostic mismatch')
    else:
        write(OUTPUT,canonical(result).encode())
    print('Best position',analysis['best_position'])
    print('Net USD after subtracting the best episode',analysis['ex_best_usd'])
    print('Double cost return',stress['row']['net'])
    print('Returns after reranking without each market',[(r['excluded'],r['net']) for r in removals])
    return result


if __name__=='__main__':
    run()
