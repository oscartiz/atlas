"""Causal funding forecasts for a paired long spot, short perpetual experiment."""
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
from statistics import fmean, median
from model import fit, dot
from history import DAY, HOUR, BAR, digest

MODEL = 'Forecast carry'
ALWAYS = 'Continuous hedge'
TRAIL = 'Trailing seven days'
CASH = 'Cash'
POLICIES = (MODEL,ALWAYS,TRAIL,CASH)
HORIZON = 28
COST = 2*(.0007+.00045+.0004+.0002)


def total(bars):
    return sum(r for b in bars for r in b['rates'] if r is not None)


def scaled(x,limit=3.):
    return max(-limit,min(limit,x))


def obs(bars,d):
    """Daily inputs through 00:00 UTC. Never include the 00:00–04:00 action bar."""
    i = d*6
    if d<30 or i>len(bars):
        raise ValueError('incomplete daily inputs')
    tail = bars[i-168:i]
    r1,r7,r28 = (total(tail[-6*w:])/w for w in (1,7,28))
    basis = [b['perp']['c']/b['spot']['c']-1 for b in tail]
    daily = [math.log(tail[j]['spot']['c']/tail[j-6]['spot']['c']) for j in range(11,168,6)]
    vol = math.sqrt(fmean(v*v for v in daily))
    spot_dollars = sum(b['spot']['v']*b['spot']['c'] for b in tail[-6:])
    perp_dollars = sum(b['perp']['v']*b['perp']['c'] for b in tail[-6:])
    # Features are scaled before ridge regularization. One basis point = 1e-4.
    x = [scaled(2000*r1),scaled(2000*r7),scaled(2000*r28),
         scaled(median(basis[-6:])*1000),scaled(sum(daily[-7:])*5),
         scaled((vol-.04)*25),scaled(2000*(r7-r28))]
    return dict(x=x,trailing7=r7,trailing28=r28,rate1=r1,vol=vol,basis=basis[-1],
                basis_median=median(basis),liquidity=min(spot_dollars,perp_dollars),
                missing=sum(r is None for b in tail for r in b['rates']))


def generate(bars,first,last):
    if first<120 or last<first:
        raise ValueError('insufficient training prefix')
    info = {d:obs(bars,d) for d in range(max(30,first-300),last)}
    for d in range(first,last):
        # A label for day j spans j 04:00 through j+28 04:00. Exclude any
        # label that has not fully settled before decision-day midnight.
        observations=[]
        for j in range(max(30,d-300),d-HORIZON):
            tail=bars[j*6+1:(j+HORIZON)*6+1]
            if info[j]['missing'] or any(None in b['rates'] for b in tail):
                continue
            observations.append((info[j]['x'],scaled(total(tail),.04)))
        if len(observations)<50:
            raise ValueError('too few complete training labels')
        base=fmean(y for x,y in observations)
        beta=fit([(x,y-base) for x,y in observations])
        recent=info[d]
        predicted=base+dot(beta,recent['x'])
        # Predeclared shrinkage to recent observations guards against regime shifts.
        forecast=.6*predicted+.4*HORIZON*recent['trailing7']
        edge=forecast+scaled(recent['basis']-recent['basis_median'],.001)
        record=dict(**recent,asof=bars[0]['t']+DAY*d,expected_funding=forecast,
                    edge=edge,intercept=base,beta=beta,samples=len(observations),
                    last_label_before=bars[0]['t']+(d-1)*DAY+BAR)
        record['id']=digest(record)[:16]
        yield d,record


def decide(policy,point,holding):
    if policy not in POLICIES:
        raise ValueError('unknown policy')
    if policy==CASH:
        return False,'Cash control'
    if point['missing'] or point['liquidity']<2e6 or abs(point['basis'])>.005:
        return False,'Incomplete or dislocated market'
    if policy==ALWAYS:
        return True,'Maintain hedged inventory'
    if policy==TRAIL:
        return point['trailing7']>0,'Trailing funding sign'
    if holding:
        keep = point['edge']>0 and point['trailing7']>-.00010
        return keep,'Hold positive carry' if keep else 'Funding deterioration'
    enter = (point['edge']>1.25*COST and point['trailing7']>0
             and point['rate1']>-.00025 and point['vol']<.10)
    return enter,'Forecast clears cost reserve' if enter else 'Insufficient edge'
