"""One weekly cross-sectional return model, with seven staggered training calendars."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import log,sqrt
from statistics import fmean,median,pstdev

from basket_data import ASSETS,START
from history import DAY,BAR,digest
from model import dot,fit

NAME='Weekly relative value'
CASH,LONG,TREND,MOMENTUM,CARRY='Cash','Equal long','20/60 trend','28-day momentum spread','7-day funding spread'
CONTROLS=(CASH,LONG,TREND,MOMENTUM,CARRY)
GROSS=.30
MEMBERS=7
SAMPLES=20
SLIP=.001
FEE=.00045
FLOOR=4*(SLIP+FEE)
TERMS=('2d reversal','28d momentum','28d volatility','7d dollar volume change',
       '7d funding advantage','1d funding reversal','momentum x volume','carry x volatility')


def bounded(x,limit):
    return max(-limit,min(limit,x))


def factors(data,d):
    """All features stop at the previous day's close, four hours before execution."""
    if d<30:
        raise ValueError('insufficient history')
    result={}
    i=6*d
    for c in ASSETS:
        b=data[c]
        if len(b)<i or b[i-1]['t']+BAR!=START+d*DAY:
            raise ValueError('feature cutoff mismatch')
        history=b[i-6*30:i]
        closes=[row['c'] for row in history[5::6]]
        vol=sqrt(fmean(log(x/y)**2 for x,y in zip(closes[-28:],closes[-29:-1])))
        turnover=[row['v']*row['c'] for row in history]
        week=sum(turnover[-42:])/7
        prior=sum(turnover[-168:-42])/21
        rates=[r for row in history[-42:] for r in row['rates']]
        if len(rates)!=168 or any(r is None or not -.005<=r<=.005 for r in rates):
            raise ValueError('incomplete features')
        funding=sum(rates)
        momentum=log(closes[-1]/closes[-29])
        raw=[log(closes[-3]/closes[-1]),momentum,vol,log(max(1.,week)/max(1.,prior)),
             -funding,-sum(rates[-24:])]
        result[c]=dict(raw=raw,turnover=week,momentum=momentum,carry=-funding)
    # These scalings use contemporaries only. A constant factor carries zero information.
    scales=[]
    for j in range(6):
        column=[result[c]['raw'][j] for c in ASSETS]
        scales.append((fmean(column),max(1e-10,pstdev(column))))
    for row in result.values():
        z=[bounded((x-mu)/sd,2.5) for x,(mu,sd) in zip(row['raw'],scales)]
        row['x']=z+[bounded(z[1]*z[3],2.5),bounded(z[4]*z[2],2.5)]
    return result


def label(data,j,cutoff):
    """Forward one-week return per long dollar, at the same delayed opens as the test."""
    start,end=6*j+1,6*(j+7)+1
    if end>=6*cutoff:
        raise ValueError('label has not matured')
    changes={}
    for c in ASSETS:
        b=data[c]
        if b[end]['t']!=START+(j+7)*DAY+BAR or b[start]['t']!=START+j*DAY+BAR:
            raise ValueError('misaligned training window')
        carry=0.
        for row in b[start:end]:
            if len(row['rates'])!=4 or None in row['rates']:
                raise ValueError('incomplete label funding')
            carry+=row['c']*sum(row['rates'])
        changes[c]=(b[end]['o']-carry)/b[start]['o']-1
    center=fmean(changes.values())
    return {c:bounded(changes[c]-center,.25) for c in ASSETS}


def spread(scores,eligible):
    if len(eligible)<4:
        return {}
    order=sorted(eligible,key=lambda c:(scores[c],c))
    if scores[order[-2]]<=scores[order[1]]:
        return {}
    return {c:(GROSS/4 if c in order[-2:] else -GROSS/4) for c in order[:2]+order[-2:]}


def edge(scores,weights):
    return 2*sum(scores[c]*w for c,w in weights.items())/GROSS


def build(data,d,cache=None):
    if d<8+SAMPLES*7-1+30:
        raise ValueError('insufficient training prefix')
    # Stagger the starting weekday. Each individual fit has 20 non-overlapping
    # one-week labels per asset. The seven fits are correlated.
    if cache is None:
        cache={}
    features=factors(data,d)
    votes=[]
    for offset in range(MEMBERS):
        weeks=[d-8-offset-7*k for k in range(SAMPLES)]
        training=[]
        for j in weeks:
            if j not in cache:
                x=factors(data,j)
                y=label(data,j,d)
                cache[j]=[(x[c]['x'],y[c]) for c in ASSETS]
            training.extend(cache[j])
        beta=fit(training)
        estimates={c:dot(beta,features[c]['x']) for c in ASSETS}
        votes.append(dict(first=weeks[-1],last=weeks[0],beta=beta,scores=estimates))
    eligible=[c for c in ASSETS if features[c]['turnover']>=1e6]
    scores={c:median(v['scores'][c] for v in votes) for c in ASSETS}
    proposed=spread(scores,eligible)
    advantage=edge(scores,proposed)
    support=sum(edge(v['scores'],proposed)>FLOOR for v in votes)
    if len(eligible)<4:
        reason='Insufficient prior turnover'
    elif not proposed or advantage<=FLOOR:
        reason='Insufficient forecast after round-trip costs'
    elif support<5:
        reason='Staggered training samples disagree'
    else:
        reason='Forecast and cost checks passed'
    selected=proposed if advantage>FLOOR and support>=5 else {}
    policies={NAME:selected,CASH:{},LONG:{},TREND:{},MOMENTUM:{},CARRY:{}}
    if len(eligible)>=4:
        for c in eligible:
            past=[data[c][6*k-1]['c'] for k in range(d-59,d+1)]
            policies[LONG][c]=GROSS/len(eligible)
            policies[TREND][c]=policies[LONG][c]*(1 if fmean(past[-20:])>fmean(past) else -1)
        policies[MOMENTUM]=spread({c:x['momentum'] for c,x in features.items()},eligible)
        policies[CARRY]=spread({c:x['carry'] for c,x in features.items()},eligible)
    row=dict(asof=START+d*DAY,last_label=START+(d-1)*DAY+BAR,eligible=eligible,
             inputs=features,scores=scores,fits=votes,spread=advantage,support=support,
             confidence=support/MEMBERS,policies=policies,reason=reason)
    row['id']=digest(row)[:20]
    return row


def generate(data,first,end):
    cache={}
    for d in range(first,end,7):
        yield d,build(data,d,cache)
        cache={k:v for k,v in cache.items() if k>=d-140}
