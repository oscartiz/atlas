"""Walk-forward allocation among four weekly policies. No exchange or portfolio authority."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import fsum, isfinite, sqrt
from statistics import fmean, variance
from history import DAY, digest
from residual_model import check


EXPERTS = ('Downtrends only','Funding spread','Crossover','Dollar hedge 12')
NAME = 'Adaptive mix'
MATCHED = 'Same cash, equal weights'
FIXED = 'Fixed quarters'
WEEKS = 26
WEEK = 7*DAY
FLOOR = .0025
CEILING = 2.
BUDGET = .12


def number(x):
    return type(x) in (int,float) and isfinite(x)


def combine(cutoff, targets, curves):
    """The only feedback accepted is 27 consecutive marked accounts per policy."""
    check(type(cutoff) is int and cutoff%DAY==0 and (cutoff//DAY+4)%7==0,
          'not a Sunday close')
    check(isinstance(targets,dict) and isinstance(curves,dict) and
          set(targets)==set(curves)==set(EXPERTS),'unknown policy set')
    scores = {}
    for k in EXPERTS:
        weights = targets[k]
        check(isinstance(weights,dict) and all(type(c) is str and c and number(x)
              for c,x in weights.items()) and fsum(map(abs,weights.values()))<=BUDGET+1e-12,
              'invalid policy target')
        history = curves[k]
        check(type(history) is list and len(history)==WEEKS+1, 'wrong feedback window')
        for j,p in enumerate(history):
            check(type(p) is dict and type(p.get('t')) is int and
                  p['t']==cutoff-(WEEKS-j)*WEEK and number(p.get('equity')) and p['equity']>0,
                  'invalid feedback timestamp or equity')
        r=[b['equity']/a['equity']-1 for a,b in zip(history,history[1:])]
        check(all(isfinite(x) for x in r),'nonfinite feedback')
        z = sqrt(WEEKS)*fmean(r)/sqrt(variance(r)+FLOOR**2)
        scores[k] = min(CEILING,max(0.,z))
    total = 1+fsum(scores.values())
    allocation = {k:v/total for k,v in scores.items()}
    equal = (1-1/total)/len(EXPERTS)
    symbols = sorted(set().union(*targets.values()))
    learned = {c:fsum(allocation[k]*targets[k].get(c,0.) for k in EXPERTS) for c in symbols}
    matched = {c:equal*fsum(targets[k].get(c,0.) for k in EXPERTS) for c in symbols}
    return dict(scores=scores,allocations=allocation,cash=1/total,weights=learned,matched=matched)


def decision(signal,curves,halted):
    """The policies use only data available by the cutoff, even at the weekly boundary."""
    t=signal['asof']
    check(signal['last_label']<=t and set(halted)<=set(EXPERTS),'bad decision boundary')
    targets={k:{} if k in halted else signal['policies'][k] for k in EXPERTS}
    learned=combine(t,targets,curves)
    static={c:fsum(targets[k].get(c,0.) for k in EXPERTS)/len(EXPERTS)
            for c in learned['weights']}
    policies={**signal['policies'], NAME:learned['weights'], MATCHED:learned['matched'], FIXED:static}
    check(all(fsum(map(abs,a.values()))<=BUDGET+1e-12 for a in policies.values()),
          'gross policy limit')
    point=dict(asof=t,last_label=t,policies=policies,model=signal['id'],inputs=digest(curves),
               allocation=learned['allocations'],cash=learned['cash'],scores=learned['scores'],
               halted=sorted(halted))
    point['id']=digest(point)[:20]
    return point
