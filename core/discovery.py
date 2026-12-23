"""Weekly bounded strategy search. Eligibility is for one isolated shadow account only."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import statistics as st
from math import sqrt
from history import COINS, DAY, HOUR, digest
from model import PRIORS, BENCH, signals
from research import compact
from evaluation import simulate
from risk import INITIAL

NAME = 'Discovery'
WINDOW = 60
CANDIDATES = 3*len(PRIORS)


def variant(model, threshold):
    """Vary abstention and position caps, preserving the learned forecast sign."""
    out = {}
    for c,leg in model['legs'].items():
        weight = leg['fraction']
        if leg['confidence']<threshold:
            weight = 0.
        elif threshold>=.30:
            weight = max(-.125,min(.125,weight))
        out[c] = dict(leg,fraction=weight)
    return dict(legs=out)


def grid(daily):
    return {f'{name} / {k}':variant(daily[name],k/100)
            for name in PRIORS for k in (17,25,35)}


def propose(train, split, feedback):
    """No validation bars allowed. Prefer stability and penalize negative forward evidence."""
    if any(len(train[c])!=6*split for c in COINS):
        raise ValueError('training slice must end at validation boundary')
    forecasts = {d:grid(m) for d,m in signals(train,split-3*WINDOW,split-1)}
    prior = {x['name']:x for x in feedback.get('rows',[]) if x['round_trips']>=10}
    rows = []
    for name in forecasts[split-1]:
        folds = [compact(simulate(train,forecasts,name,d,d+WINDOW))
                 for d in range(split-3*WINDOW,split,WINDOW)]
        values = [min(4,max(-4,r['sharpe'])) for r in folds]
        score = st.median(values)-.35*st.pstdev(values)-8*max(x['drawdown'] for x in folds)
        if sum(r['trades'] for r in folds)<12 or any(r['halt'] for r in folds):
            score -= 4
        observed = prior.get(name.split(' / ')[0])
        if observed:
            score += max(-.5,min(.5,observed['net']*5))
        rows.append(dict(name=name,score=score,folds=folds))
    return sorted(rows,key=lambda x:-x['score'])


def run(data, review):
    # End the historical diagnostic at the most recent completed Sunday, UTC.
    start = data[COINS[0]][0]['t']//DAY
    end = len(data[COINS[0]])//6
    end -= (start+end+3)%7
    split = end-WINDOW
    # Feedback must predate validation. The historical portion never sees paper outcomes
    # arriving during validation. Latest results may veto a shadow hypothesis later.
    train = {c:data[c][:split*6] for c in COINS}
    earlier = review if review and review['t']<(start+split)*DAY else {}
    ranking = propose(train,split,earlier)
    chosen = ranking[0]['name']
    sample = {c:data[c][:end*6] for c in COINS}
    forecasts = {d:{**m,**grid(m)} for d,m in signals(sample,split,end-1)}
    base = compact(simulate(sample,forecasts,chosen,split,end))
    high = compact(simulate(sample,forecasts,chosen,split,end,stress=2.))
    controls = [compact(simulate(sample,forecasts,n,split,end)) for n in BENCH]
    history_ok = (base['net']>0 and not base['halt'] and high['net']>0 and not high['halt']
                  and base['trades']>=5 and base['sharpe']>max(r['sharpe'] for r in controls))
    trial = dict(week=(start+end)*DAY,validation_start=(start+split)*DAY,
        ranking=ranking,chosen=chosen,base=base,stress=high,controls=controls,
        historical_pass=history_ok,data_sha256=digest(sample))
    trial['id'] = digest(trial)[:16]
    return trial


def attach(fc, trial, review):
    family, cut = trial['chosen'].split(' / ')
    leg = variant(fc[family],float(cut)/100)
    last = next((x for x in (review or {}).get('rows',[]) if x['name']==family),None)
    veto = bool(last and (last['halt'] or (last['round_trips']>=10 and last['net']<0)))
    if not trial['historical_pass'] or veto:
        for x in leg['legs'].values():
            x.update(fraction=0.,reason="Shadow validation failed" if not veto else "Paper performance veto")
    leg.update(name=NAME,asof=fc[family]['asof'],trial=trial['id'],parent=fc[family]['id'],
               hypothesis=trial['chosen'],veto=veto)
    leg['id'] = digest(leg)[:16]
    fc[NAME] = leg


def assessment(db, t):
    """Daily-close Sharpe of simultaneous accounts. Exclude today's incomplete interval."""
    daily = {}
    import json
    for stamp,raw in db.execute("""SELECT t,body FROM ledger WHERE id IN
        (SELECT max(id) FROM ledger WHERE kind='mark' AND t<? GROUP BY t/86400000) ORDER BY t""",
        (t//DAY*DAY,)):
        p = json.loads(raw)
        daily[stamp//DAY] = p.get('shadow_net') or p['shadow_equity']
    samples = {}
    for d, rows in daily.items():
        for name,x in rows.items():
            prior = daily.get(d-1,{}).get(name)
            if prior is not None and prior>-1:
                samples.setdefault(name,[]).append((1+x)/(1+prior)-1)
    out = {}
    for name,xs in samples.items():
        sd = st.stdev(xs) if len(xs)>=2 else 0
        out[name] = dict(days=len(xs),sharpe=st.fmean(xs)*sqrt(365)/sd if len(xs)>=10 and sd else None)
    return out
