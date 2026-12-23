"""Diagnostics on the original paired fills. No strategy refit or new orders."""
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
from history import canonical, digest, write, load, EVIDENCE, BAR, HOUR
from pair_history import DATA
from pair_study import TRACE, RESULT
from pair_model import MODEL
from risk import LIMITS

REPORT=EVIDENCE/'pair-sensitivity.json'


def calculate(rows, events, adverse_bps=0., *, path_extreme=False, funding_error=0.):
    """Assume segregated wallets, no auto transfers or borrowing. Stress short leg second."""
    spot_cash=3500.
    perp_cash=6500.
    inventory=0.
    min_spot,min_margin=spot_cash,perp_cash
    max_leverage=max_notional=0.
    max_gross=max_stale_gross=0.
    max_adverse=0.
    stale_bars=0
    last=0
    fills=0
    by_time={r['t']:r for r in rows}
    for i,e in enumerate(events):
        when=e['t']
        if e['kind']=='fill':
            q=e['dq']
            # Additional price movement from first leg to second leg. Both sides adverse.
            pp=e['perp_px']*(1-adverse_bps/1e4 if q>0 else 1+adverse_bps/1e4)
            if path_extreme and when in by_time:
                b=by_time[when]['perp']
                pp=min(pp,b['l']*.9998) if q>0 else max(pp,b['h']*1.0002)
            max_adverse=max(max_adverse,abs(q*(e['perp_px']-pp)))
            spot_cash-=q*e['spot_px']+e['spot_fee']
            perp_cash+=q*pp-abs(q)*pp*.00045
            inventory=round(inventory+q,2)
            fills+=1
            if inventory<0:
                raise ValueError('spot borrowing')
            min_spot=min(min_spot,spot_cash)
        elif e['kind']=='funding':
            # Adversarial conversion-price perturbation reduces inflows and increases debits.
            perp_cash+=e['usd']-abs(e['usd'])*funding_error
        elif e['kind']=='mark':
            # Entry proceeds were in the synthetic balance. Subtract the entire
            # current short liability to recover independent collateral equity.
            collateral=perp_cash-inventory*e['perp']
            min_margin=min(min_margin,collateral)
            max_gross=max(max_gross,inventory*(e['spot']+e['perp']))
            max_notional=max(max_notional,inventory*max(e['perp'],e['spot']))
            max_leverage=max(max_leverage,inventory*e['perp']/max(.01,collateral))
            if not (adverse_bps or funding_error or path_extreme):
                if abs(collateral+spot_cash+inventory*e['spot']-e['equity'])>1e-5:
                    raise ValueError('segregated accounting disagrees')
            # Last mark at a timestamp represents inventory after all actions.
            if (i+1==len(events) or events[i+1]['t']!=when) and when in by_time:
                bar=by_time[when]
                adverse=perp_cash-inventory*bar['perp']['h']
                min_margin=min(min_margin,adverse)
                max_leverage=max(max_leverage,inventory*bar['perp']['h']/max(.01,adverse))
                gross=inventory*(bar['spot']['h']+bar['perp']['h'])
                max_stale_gross=max(max_stale_gross,gross)
                if gross>LIMITS.max_gross:
                    stale_bars+=1
    if inventory:
        raise ValueError('non-flat terminal state')
    return dict(additional_bps=adverse_bps,extreme=path_extreme,oracle_error=funding_error,
        net=(spot_cash+perp_cash)/10000-1,lowest_spot_cash=min_spot,lowest_perp_equity=min_margin,
        worst_perp_leverage=max_leverage,largest_marked_leg=max_notional,
        max_gross_at_marks=max_gross,intrabar_gross_upper=max_stale_gross,
        bars_possibly_over_gross_cap=stale_bars,max_single_delay_cost=max_adverse,
        paired_fills=fills)


def run():
    result=json.loads(RESULT.read_text())
    data=load(DATA)
    audit=load(TRACE)
    if digest(data)!=result['data'] or digest(audit)!=result['audit']:
        raise ValueError('sample or trace changed')
    events=audit['traces'][MODEL+'-1.0-0.0']
    base=calculate(data,events)
    tests=[calculate(data,events,b) for b in (5,10,25,50,100,150)]
    tests.append(calculate(data,events,0.,path_extreme=True))
    tests.append(calculate(data,events,0.,funding_error=.005))
    break_even=100*base['net']/(base['net']-tests[4]['net'])
    out=dict(base=base,scenarios=tests,break_even_bps=break_even,result=digest(result))
    if REPORT.exists() and REPORT.read_text()!=canonical(out):
        raise ValueError('diagnostic replay mismatch')
    if not REPORT.exists():
        write(REPORT,canonical(out).encode())
    print(base)
    print([r['net'] for r in tests],break_even)


if __name__=='__main__':
    run()
