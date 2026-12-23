"""One frozen, paired test on an unused instrument. No strategy optimization."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from dataclasses import asdict
from random import Random
from statistics import fmean
import json
import sys

from history import EVIDENCE,ROOT,DAY,canonical,digest,load,save,write,now
from pair_history import DATA,ORIGIN,CUTOFF,END,SPOT,PERP,DECIMALS,WARM,check
from pair_model import MODEL,ALWAYS,TRAIL,CASH,POLICIES,generate,HORIZON
from pair_sim import simulate,SPOT_FEE,SPOT_SLIP,PERP_SLIP,WEIGHT
from pair_check import verify
from risk import FEE,LIMITS,INITIAL

PLAN=EVIDENCE/'pair-protocol.json'
RESULT=EVIDENCE/'pair-result.json'
TRACE=EVIDENCE/'pair-audit.json.gz'
STRESS=2
END_INDEX=(END-ORIGIN)//DAY


def spec():
    paths=('pair_model.py','pair_sim.py','pair_study.py','pair_check.py','pair_history.py',
           'model.py','market.py','risk.py')
    return dict(origin=ORIGIN,first=CUTOFF,end=END,spot=SPOT,perp=PERP,decimals=DECIMALS,
                min_episodes=20,horizon=HORIZON,base=INITIAL,max_fraction_per_leg=WEIGHT,
                policies=POLICIES,spot_fee=SPOT_FEE,perp_fee=FEE,spot_slip=SPOT_SLIP,
                perp_slip=PERP_SLIP,stress=STRESS,policy=asdict(LIMITS),block_days=28,
                block_draws=12000,seed=731,
                checks=['no missing rates','positive mean net trade','20 completed episodes',
                        'positive mean lower bound','greater Sharpe than every control',
                        'positive lower bound vs both active controls','positive stress result',
                        'no risk halts','active controls completed without risk halt'],
                caveats='Simultaneous leg prices are bar proxies. Flat cash earns zero. Research only.',
                code=digest({p:(ROOT/p).read_text() for p in paths}))


def bounds(xs):
    """Two-sided 95% circular block interval on mean daily return or paired excess."""
    rng=Random(731)
    n=len(xs)
    blocks,tail=divmod(n,28)
    whole=[sum(xs[(i+j)%n] for j in range(28)) for i in range(n)]
    spare=[sum(xs[(i+j)%n] for j in range(tail)) for i in range(n)]
    means=sorted((sum(whole[rng.randrange(n)] for _ in range(blocks))+spare[rng.randrange(n)])/n
                 for _ in range(12000))
    return [means[300],means[11699]]


def register():
    if PLAN.exists() or RESULT.exists():
        raise FileExistsError('this test is already registered')
    definition=spec()
    write(PLAN,canonical(dict(created=now(),spec=definition,hash=digest(definition))).encode())
    print('locked',digest(definition))


def run():
    locked=json.loads(PLAN.read_text())
    if digest(locked['spec'])!=locked['hash'] or locked['hash']!=digest(spec()):
        raise ValueError('definition differs from registration')
    bars=load(DATA)
    check(bars)
    missing=sum(r is None for b in bars for r in b['rates'])
    points=dict(generate(bars,WARM,END_INDEX))
    audit=dict(predictions=points,traces={})
    def replay(key,stress=1.,gap=0.):
        row,events=simulate(bars,points,key,WARM,END_INDEX,stress=stress,gap_rate=gap)
        row['verified']=verify(events,row,DECIMALS,stress=stress)
        tag=f'{key}-{stress}-{gap}'
        audit['traces'][tag]=events
        row['trace']=digest(events)
        return row
    rows=[replay(p) for p in POLICIES]
    high=replay(MODEL,STRESS)
    adverse=replay(MODEL,gap=-.005) if missing else None
    main=rows[0]
    ci=bounds(main['daily'])
    pairs={r['name']:bounds([a-b for a,b in zip(main['daily'],r['daily'],strict=True)])
           for r in rows[1:] if r['name']!=CASH}
    gates=dict(complete_data=missing==0,positive_net=(main['expectancy'] or 0)>0,
               episodes=main['trades']>=20,positive_mean=ci[0]>0,
               risk_adjusted=main['sharpe']>max(b['sharpe'] for b in rows[1:]),
               paired=all(v[0]>0 for v in pairs.values()),stress=high['net']>0,
               no_halt=not main['halt'] and not high['halt'],
               controls_intact=not any(r['halt'] for r in rows[1:]))
    result=dict(plan=digest(locked),data=digest(bars),audit=digest(audit),first=CUTOFF,end=END,
                rows=rows,stress=high,missing_hours=missing,missing_adverse=adverse,checks=gates,
                passed=all(gates.values()),mean_daily_95=ci,excess_daily_95=pairs)
    if RESULT.exists():
        if canonical(result)!=RESULT.read_text() or digest(load(TRACE))!=result['audit']:
            raise ValueError('paired research replay mismatch')
    else:
        save(TRACE,audit)
        write(RESULT,canonical(result).encode())
    for x in rows+[high]:
        print({k:v for k,v in x.items() if k not in ('trace','curve','daily')})
    print(ci,pairs,gates)


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif len(sys.argv)==1:
        run()
    else:
        raise SystemExit('usage: python3 research/pair/pair_study.py [register]')
