"""Weekly, prequential price-risk forecasts. No training outcome ends on decision day."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import isfinite, log, tanh
from statistics import fmean, stdev

import breadth as b
from history import DAY, BAR, digest
from residual_model import check

NAME = 'Squeeze filter'
MATCH = 'Same gross short'
SHORT = 'Equal short'
REFS = (MATCH, SHORT, b.NAME, *b.REFS)
ALL = (NAME, *REFS)
K = 32
PRIOR = 16


def features(bars, cutoff):
    check(len(bars)==168 and all(r['t']==cutoff-28*DAY+i*BAR
          and 0<r['c']<float('inf') and 0<r['o']<float('inf')
          and 0<=r['v']<float('inf') for i,r in enumerate(bars)), 'invalid feature window')
    prices=[bars[0]['o']]+[r['c'] for r in bars[5::6]]
    changes=[log(v/u) for u,v in zip(prices,prices[1:])]
    recent=sum(r['c']*r['v'] for r in bars[-42:])/7
    earlier=sum(r['c']*r['v'] for r in bars[:-42])/21
    return [tanh(log(prices[-1]/prices[-8])/.12),tanh(log(prices[-1]/prices[0])/.25),
            tanh(stdev(changes)/.04-1),tanh(log((1+recent)/(1+earlier))),
            tanh(max(changes[-7:])/.08)]


def label(bars, j):
    left,right=bars[j*6+1],bars[(j+7)*6+1]
    check(right['t']==left['t']+7*DAY and all(0<r['o']<float('inf') for r in (left,right)),
          'invalid weekly label')
    return int(right['o']/left['o']>=1.05)


def predict(rows, x, base):
    check(len(rows)>=K, 'too few mature outcomes')
    neighbors=sorted((sum((a-b)**2 for a,b in zip(x,z,strict=True)),j,c,y) for j,c,z,y in rows)[:K]
    return (sum(r[3] for r in neighbors)+PRIOR*base)/(K+PRIOR)


def allocate(reference, probs):
    active=reference['eligible']
    n=len(active)
    named={k:{} for k in (NAME,MATCH,SHORT)}
    if n>=4:
        keep=[c for c in active if probs[c]<1/3]
        named[SHORT]={c:-.12/n for c in active}
        named[NAME]={c:-.12/n for c in keep}
        if keep:
            named[MATCH]={c:-.12*len(keep)/(n*n) for c in active}
    return {**reference['policies'],**named}


def calendar(data, first, days):
    names=sorted(set(data)-{'BTC'})
    check(len(names)>=4 and first>=91 and first%7==0 and days>first and (days-first)%7==0
          and all(len(r)==days*6 for r in data.values()), 'invalid study size')
    origin=data[names[0]][0]['t']
    check(origin%DAY==0 and all(r['t']==origin+i*BAR for s in data.values() for i,r in enumerate(s)),
          'misaligned grid')
    inputs,signals={},{}
    for d in range(28,days,7):
        t=origin+d*DAY
        inputs[d]={c:features(data[c][(d-28)*6:d*6],t) for c in names}
        if d<first:
            continue
        ref=b.point({c:data[c][(d-60)*6:d*6] for c in names},t)
        rows=[[j,c,inputs[j][c],label(data[c],j)] for j in range(max(28,d-27*7),d-7,7)
              for c in names]
        base=fmean(x[-1] for x in rows)
        probs={c:predict(rows,x,base) for c,x in inputs[d].items()}
        check(all(isfinite(p) and 0<=p<=1 for p in probs.values()), 'invalid forecast')
        record=dict(asof=t,last_label=t-7*DAY+BAR,train=digest(rows),count=len(rows),
                    base=base,features=inputs[d],probability=probs,eligible=ref['eligible'],
                    policies=allocate(ref,probs),reference=ref['id'])
        signals[d]=dict(record,id=digest(record)[:20])
    return signals
