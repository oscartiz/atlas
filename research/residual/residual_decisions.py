"""Reconcile weekly mark-to-market contributions to the recorded equity curve."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal as D

from history import BAR, DAY, digest, load
from residual_model import check
from residual_transfer import NAME, TEST, END, FIRST, TRACE, LOTS, read
import residual_score as score
import residual_search as search


def value(x):
    return D(str(x))


def reconstruct(data, signals, reviews, events, base):
    """Funding at midnight belongs to the previous week. An opening fill starts a new one."""
    check(len(signals)==len(reviews)==104 and len(base['curve'])==729 and
          base['trace']==digest(events), 'unverified weekly ledger')
    names=sorted(set(data)-{'BTC'})
    quantities={c:D(0) for c in names}
    totals=dict(quantities)
    weeks=[[] for _ in signals]
    for e in events:
        kind,t=e['kind'],e['t']
        check(TEST<=t<=END,'event outside study')
        if kind in ('signal','funding','fill'):
            at_close=kind=='funding' or t==END
            idx=(t-TEST-int(at_close))//(7*DAY)
            check(0<=idx<len(weeks),'wrong event bucket')
            weeks[idx].append(e)
    rows=[]
    for i,((day,point),review,week) in enumerate(zip(signals.items(),reviews,weeks,strict=True)):
        start=TEST+7*DAY*i
        check(day==FIRST+7*i and point['asof']==start,'unexpected decision date')
        execution=start+BAR
        def empty():
            return dict.fromkeys(names,D(0))
        funding=empty()
        costs=empty()
        change=empty()
        result={c:-quantities[c]*value(data[c][day*6-1]['c']) for c in names}
        after=quantities.copy()
        decision=None
        for e in week:
            if e['kind']=='signal':
                check(decision is None and e['id']==point['id'] and e['t']==execution and
                      e['weights']==point['policies'][NAME],'unexpected signal')
                decision=e
                continue
            c=e['coin']
            check(c in quantities,'unapproved asset')
            quantity=value(e['qty'])
            if e['kind']=='funding':
                check(quantity==quantities[c],'wrong funding inventory')
                result[c]+=value(e['usd'])
                funding[c]+=value(e['usd'])
            else:
                quantities[c]+=quantity
                check(quantities[c]<=0,'long leg')
                result[c]-=quantity*value(e['px'])+value(e['fee'])
                costs[c]+=value(e['fee'])+value(e['slip'])
                if e['t']<=execution:
                    after[c]=quantities[c]
                if e['t']==execution:
                    change[c]+=quantity
        check(decision is not None,'missing signal')
        entries={}
        for c in names:
            result[c]+=quantities[c]*value(data[c][(day+7)*6-1]['c'])
            totals[c]+=result[c]
            entries[c]=[round(review['trend'][c],7),round(review['estimates'][c],7),
                        point['policies'][NAME].get(c),float(change[c]),float(after[c]),
                        float(funding[c]),float(costs[c]),float(result[c])]
        actual=base['curve'][7*(i+1)]['equity']-base['curve'][7*i]['equity']
        check(abs(float(sum(result.values()))-actual)<1e-6,'incorrect weekly result')
        rows.append(dict(id=point['id'],veto=decision['veto'],scale=review['scale'],assets=entries))
    check(not any(quantities.values()),'unclosed positions')
    for c in names:
        check(abs(float(totals[c])-base['assets'].get(c,{}).get('net',0.))<1e-6,'incorrect market result')
    return rows


def report(primary,held):
    data,precision=(read(),LOTS) if held else (search.development(),search.KNOWN)
    check(primary['source']==digest(data),'history changed')
    signals,review=score.calendar(data)
    base=primary['paths'][NAME]
    if held:
        saved=load(TRACE)
        check(digest(saved)==primary['trace'] and saved['signals']==list(signals.values()) and
              saved['audits']==review,'decision trace mismatch')
        events=saved['events'][NAME]
    else:
        replay,events=score.replay(data,signals,precision,NAME)
        check(replay==base,'development evidence changed')
    return reconstruct(data,signals,review,events,base)
