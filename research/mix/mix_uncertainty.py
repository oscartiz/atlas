"""Ancillary paired resampling of differences in annualized daily Sharpe ratios."""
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
from random import Random
from statistics import fmean,stdev
from residual_model import check


def statistic(xs):
    sd=stdev(xs)
    return sqrt(365)*fmean(xs)/sd if sd else 0.


def block_sums(values,length):
    size=len(values)
    check(0<=length<=size,'bad block length')
    data=list(values)*2
    return [fsum(data[i:i+length]) for i in range(size)]


def sharpes(values,windows):
    """All portfolios receive the same time blocks, even when a book was flat."""
    check(len(values)>=2 and all(isfinite(x) for x in values),'invalid daily returns')
    out=[]
    flat=0
    for total,squares in windows:
        centered=squares-total*total/len(values)
        if centered<=1e-14*squares:
            flat+=1
            out.append(0.)
        else:
            out.append(sqrt(365)*total/len(values)/sqrt(centered/(len(values)-1)))
    return out,flat


def resample(values,windows,k):
    n=len(values)
    tail=n%k
    total=block_sums(values,k)
    squares=block_sums([x*x for x in values],k)
    last=block_sums(values,tail)
    sq_last=block_sums([x*x for x in values],tail)
    def moments():
        for starts,t in windows:
            yield (fsum(total[i] for i in starts)+last[t],fsum(squares[i] for i in starts)+sq_last[t])
    return sharpes(values,moments())


def paired(accounts,name,controls,config):
    check(set(accounts)=={name,*controls} and len(controls)==config['tests'],'comparison set changed')
    n=len(accounts[name]['daily'])
    k=config['block_days']
    chunks,tail=divmod(n,k)
    rng=Random(config['seed'])
    windows=[([rng.randrange(n) for _ in range(chunks)],rng.randrange(n) if tail else 0)
             for _ in range(config['draws'])]
    v=accounts[name]['daily']
    learned,flat=resample(v,windows,k)
    results={}
    for target in controls:
        w=accounts[target]['daily']
        check(len(w)==n,'unpaired daily returns')
        reference,empty=resample(w,windows,k)
        changes=sorted(a-b for a,b in zip(learned,reference,strict=True))
        results[target]=dict(gap=statistic(v)-statistic(w),
                             lower=changes[int(len(changes)*config['alpha']/len(controls))],
                             upper=changes[-1-int(len(changes)*config['alpha']/len(controls))],
                             flat_candidate=flat,flat_control=empty)
    return results
