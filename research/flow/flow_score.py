"""Fixed-window incremental P&L, forecast accuracy and paired validation."""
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
from decimal import Decimal as D
from math import sqrt
from random import Random
from statistics import fmean, stdev

from history import COINS, HOUR, digest
from flow_alpha import RICH, PLAIN, MODELS, CASH, CALIBRATION, check

DAYS=90
LENGTH=CALIBRATION+24*DAYS
MILESTONES=(30,90)
DRAWS=12000
SEED=315971
BLOCK=7


def lower(series):
    rng=Random(SEED)
    n=len(series)
    sums=[sum(series[(i+j)%n] for j in range(BLOCK)) for i in range(n)]
    k,tail=divmod(n,BLOCK)
    extra=[sum(series[(i+j)%n] for j in range(tail)) for i in range(n)]
    trials=sorted((sum(sums[rng.randrange(n)] for _ in range(k))+extra[rng.randrange(n)])/n
                  for _ in range(DRAWS))
    return trials[int(.05*DRAWS/(len(MODELS)-1))]


def reconcile(row):
    """Rebuild terminal inventory and cash using each filled notional and quantity."""
    qty=cash=fees=extra=D(0)
    for i,order in enumerate(row['orders']):
        q=D(order['filled'])
        signed=D(order['notional'])*(1 if q>0 else -1)
        fee=abs(signed)*D('.00045')
        shortfall=signed-q*D(order['mid'])
        check(i<4 and D(order['qty'])!=0 and (not i or (qty and D(order['qty'])==-qty)) and
              D(order['canceled'])>=0 and D(order['notional'])>=0 and bool(q)==bool(signed)
              and min(D(order['mid']),D(order['limit']),D(order['later_mid']))>0 and
              abs(D(order['qty']))==abs(q)+D(order['canceled']) and
              q*D(order['qty'])>=0 and signed<=q*D(order['limit']) and
              order['t']<order['stamp'] and order['t']<order['observed'] and
              (not i or order['t']>=row['orders'][i-1]['observed']),
              'order identity, limit or timing')
        check(D(order['fee'])==fee and D(order['cash'])==-signed-fee and
              D(order['shortfall'])==shortfall and D(order['stress'])==fee+max(0,shortfall),
              'fill cost mismatch')
        qty+=q
        cash-=signed
        fees+=fee
        extra+=max(0,shortfall)
    check(row['position'] is None or D(row['position'])==qty,'unreconciled position')
    check(fees==D(row['fees']) and extra+fees==D(row['stress_cost']),'incorrect charges')
    check(row['net'] is None if row['state']['unresolved'] else
          qty==0 and D(row['net'])==cash-fees, 'incorrect terminal P&L')


def path(rows):
    balance=10000.
    net=stress=fees=0.
    trades=abstentions=misses=stopped=0
    missing=0
    changes=[]
    start=balance
    worst=0.
    for j,r in enumerate(rows):
        if r is not None:
            reconcile(r)
        if r is None or r['net'] is None:
            missing+=1
        else:
            x=float(r['net'])
            net+=x
            stress+=x-float(r['stress_cost'])
            fees+=float(r['fees'])
            balance+=x
            trades+=int(any(D(o['filled']) for o in r['orders']))
            abstentions+=r['reason']=='abstain'
            misses+=r['reason'] in ('expired','market veto','thin book','below minimum')
            stopped+=int(r['state']['daily'] or r['state']['halt'])
            worst=max(worst,r['state']['worst'])
        if (j+1)%24==0:
            changes.append(balance/start-1)
            start=balance
    if missing:
        return dict(complete=False,missing=missing,trades=trades,net=None,daily=[],sharpe=None)
    vol=stdev(changes) if len(changes)>1 else 0.
    sharpe=sqrt(365)*fmean(changes)/vol if len(changes)>=10 and vol>0 else None
    return dict(complete=True,net=net,stress=stress,fees=fees,trades=trades,mean=net/trades if trades else None,
                abstentions=abstentions,stopped=stopped,misses=misses,worst=worst,daily=changes,sharpe=sharpe)


def compare(events):
    """Event n contains an as-of forecast and, when available, the outcome of n-1."""
    if not events:
        return dict(phase='scheduled',completed=0,scored=0,screen=False,approved_for_trading=False)
    n=len(events)-1
    check(n<=LENGTH and all(e['index']==j and e['t']==events[0]['t']+HOUR*j
                            for j,e in enumerate(events)), 'non-contiguous observation calendar')
    problems=sum(not e['valid'] for e in events)
    evaluations=events[CALIBRATION+1:]
    policies={name:path([e['outcome']['accounts'][name] if e.get('outcome') else None
                         for e in evaluations]) for name in MODELS}
    losses=defaultdict(list)
    for j,e in enumerate(evaluations,CALIBRATION+1):
        prev=events[j-1]['forecast']
        if prev and prev['ready'] and e['outcome']:
            y=e['outcome']['label']['y']
            for name in (RICH,PLAIN):
                stats=prev['policies'][name]['estimates']
                losses[name].extend(abs(y[c]-stats[c]['score']) for c in COINS)
    mae={k:fmean(v) for k,v in losses.items() if v}
    primary=policies[RICH]
    full=len(evaluations)==24*DAYS
    valid=(not problems and all(x['complete'] for x in policies.values())
           and len(losses[RICH])==2*len(evaluations))
    lower_bounds={}
    tests={}
    if valid and full:
        for name,r in policies.items():
            if name!=RICH:
                lower_bounds[name]=lower([x-y for x,y in zip(primary['daily'],r['daily'],strict=True)])
        tests=dict(sample=primary['trades']>=20,expectancy=primary['net']>0 and primary['mean']>0,
                   stressed=primary['stress']>0,accuracy=mae[RICH]<mae[PLAIN],
                   safety=all(r['stopped']==0 and r['worst']<.08 for r in policies.values()),
                   sharpe=bool(primary['sharpe'] and primary['sharpe']>0 and all(
                       r['sharpe'] is not None and primary['sharpe']>r['sharpe']
                       for name,r in policies.items() if name not in (CASH,RICH))),
                   bounds=min(lower_bounds.values())>0)
    return dict(phase='finished' if full else 'learning' if n<CALIBRATION else 'evaluation',
                through=events[-1]['t'],completed=n,scored=len(evaluations),valid_to_date=valid,
                issues=problems,paired_predictions=len(losses[RICH]),mae_bp=mae,policies=policies,
                tests=tests,lower_daily=lower_bounds,screen=bool(tests and all(tests.values())),
                approved_for_trading=False,source=digest([e['id'] for e in events]))

