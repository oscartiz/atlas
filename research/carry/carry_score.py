"""Causal forecasts and matched evaluation of the frozen duration hypothesis."""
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

import carry_horizon
import pair_check
import pair_model as pm
import unit_audit
import unit_study as study
from history import DAY,BAR,digest
from unit_data import check

POLICIES={'adjusted':pm.MODEL,'original':pm.MODEL,'continuous':pm.ALWAYS,
          'trailing':pm.TRAIL,'cash':pm.CASH}
BENCHMARKS=('original','continuous','trailing','cash')
INFERENCE=dict(draws=12000,block_days=28,seed=831017,one_sided=.05,comparisons=4)


def number(x):
    return type(x) in (int,float) and math.isfinite(x)


def validate(bars):
    try:
        check(bars and len(bars)%6==0 and bars[0]['t']%DAY==0,'Incomplete UTC days')
        for i,b in enumerate(bars):
            t=bars[0]['t']+i*BAR
            check(type(b['t']) is int and b['t']==t and len(b['rates'])==4 and
                  all(number(r) and abs(r)<=.005 for r in b['rates']),'Bad funding grid')
            for leg in ('spot','perp'):
                x=b[leg]
                check(type(x['t']) is int and x['t']==t and all(number(x[k]) for k in 'ohlcv')
                      and x['v']>=0 and 0<x['l']<=min(x['o'],x['c'])<=max(x['o'],x['c'])<=x['h'],
                      'Invalid candle')
    except (KeyError,TypeError,IndexError,OverflowError) as exc:
        raise ValueError('Malformed paired market history') from exc


def forecast(bars):
    """Input ends just before the day being predicted. Never read an action bar."""
    validate(bars)
    d=len(bars)//6
    points=dict(pm.generate(bars,d,d+1))
    adjusted=carry_horizon.shrink(bars,points)
    return dict(original=points[d],adjusted=adjusted[d])


def assess(bars,forecasts,quotes,decimals):
    """Walk the entire prefix to preserve interday positions and funding obligations."""
    validate(bars)
    n=len(forecasts)
    last=len(bars)//6
    first=last-n
    check(n>0 and first>=120 and len(quotes)==n and all(type(q) is bool for q in quotes),
          'Invalid evidence window or quote flags')
    baseline=dict(pm.generate(bars,first,last))
    adjusted=carry_horizon.shrink(bars,baseline)
    quoted=set()
    for i,report in enumerate(forecasts):
        d=i+first
        expected=dict(original=baseline[d],adjusted=adjusted[d])
        check(digest(report)==digest(expected),'Issued forecast differs from causal refit')
        if quotes[i]:
            quoted.add(bars[6*d]['t']+BAR)
    paths={}
    simulate=study.engine(decimals)
    for kind,multiplier in (('base',1),('stress',2)):
        paths[kind]={}
        for label,model in POLICIES.items():
            points=adjusted if label=='adjusted' else baseline
            r,events=simulate(bars,points,model,first,last,stress=multiplier)
            flow=pair_check.verify(events,r,decimals,stress=multiplier)
            limits=unit_audit.audit(bars,points,model,first,last,events,r,decimals,multiplier)
            episodes=study.episodes(events,10**decimals)
            check(len(episodes)==r['trades'] and abs(sum(x['net'] for x in episodes)
                  -flow['net_usd'])<1e-6,'Trade identity failure')
            fills=[e for e in events if e['kind']=='fill']
            paths[kind][label]=dict(net=r['net'],trades=r['trades'],fees=r['fees'],
                slippage=r['slippage'],funding=r['funding'],halt=r['halt'],
                closing_equity=[x['equity'] for x in r['curve']],exposure=limits,verified=flow,
                trace=digest(events),episodes=episodes,unquoted_fills=sum(e['t'] not in quoted for e in fills),
                paired_adjustments=len(fills))
    return paths


def compare(accounts,days,final):
    """One predeclared candidate. The original forecast is an additional benchmark."""
    check(len(accounts)==6 and days>=INFERENCE['block_days'],'Incomplete review group')
    paths={}
    for path in ('base','stress'):
        paths[path]={}
        for name in POLICIES:
            rows={c:a[path][name] for c,a in accounts.items()}
            totals=study.pool(tuple(accounts),rows,days)
            totals['unquoted_fills']=sum(r['unquoted_fills'] for r in rows.values())
            totals['paired_adjustments']=sum(r['paired_adjustments'] for r in rows.values())
            paths[path][name]=totals
    focus=paths['base']['adjusted']
    original=paths['base']
    lower={k:study.lower([x-y for x,y in zip(focus['daily'],original[k]['daily'],strict=True)],INFERENCE)
           for k in BENCHMARKS}
    pnl={c:a['base']['adjusted']['net']*10000 for c,a in accounts.items()}
    checks=dict(complete=final,episodes=focus['trades']>=20,positive=(focus['expectancy'] or 0)>0,
        stress=paths['stress']['adjusted']['net']>0,paired=min(lower.values())>0,
        breadth=sum(v>0 for v in pnl.values())>=2,exclusion=sum(pnl.values())-max(pnl.values())>0,
        risk_adjusted=focus['sharpe'] is not None and focus['sharpe']>0 and all(
            original[k]['sharpe'] is not None and focus['sharpe']>original[k]['sharpe']
            for k in BENCHMARKS if k!='cash'),
        exposure=not any(r['violations'] for pp in paths.values() for r in pp.values()),
        collateral=all(x['exposure']['min_spot_cash']>=0 and x['exposure']['min_perp_equity']>0 and
                       not x['exposure']['above_volume_fill_bars']
                       for a in accounts.values() for path in a.values() for x in path.values()))
    return dict(days=days,paths=paths,lower_daily=lower,contributions=pnl,checks=checks,
                passes_statistical_screen=all(checks.values()),approved_for_trading=False)
