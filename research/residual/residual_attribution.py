"""Separate exposure timing from market selection. No change to the primary test."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import fsum
from statistics import fmean
import json
import sys

from cohort import lower_bound
from history import DAY,EVIDENCE,now,digest,canonical,load
import residual_score as score
import residual_search as search
from residual_transfer import NAME,LOTS,RESULT,TRACE,TEST,END,read,COVERAGE
from residual_model import check

FIXED='Constant short exposure'
MATCH='Same short exposure'
CONFIG=dict(draws=24000,block_days=28,seed=430127,alpha=.05,tests=2)
PLAN=EVIDENCE/'residual-attribution-plan.json'
EVIDENCE_PATH=EVIDENCE/'residual-attribution.json'


def spec():
    return dict(protocol=score.locked()['id'],code=search.fingerprint(['residual_attribution.py']),
        intent='Additional diagnostics defined after development replay. No change to the registered strategy, controls, or pass decision.',
        target='Short every eligible contract in inverse volatility proportions at the selected gross exposure. Compare with constant 6% exposure, half the 12% budget.',
        periods='104 consecutive seven-day periods. Classify using BTC 20-day mean versus 60-day mean through the decision cutoff.',
        comparisons=['Candidate minus same exposure','Same exposure minus fixed 6%'],paired=CONFIG)


def register():
    check(not any(x.exists() for x in (PLAN,EVIDENCE_PATH,COVERAGE,RESULT)),'diagnostic lock closed')
    stamp=now()
    record=spec()
    with PLAN.open('x') as f:
        f.write(canonical(dict(created=stamp,design=record,id=digest([stamp,record]))))


def locked():
    row=json.loads(PLAN.read_text())
    check(row['design']==spec() and row['id']==digest([row['created'],row['design']])
          and row['created']>=json.loads(score.SCORE_LOCK.read_text())['created'],'attribution changed')
    if COVERAGE.exists():
        check(row['created']<json.loads(COVERAGE.read_text())['frozen'],'late diagnostic')
    return row


def control_weights(point,gross):
    names=sorted(point['inputs'])
    if not names:
        check(not gross,'unexpected exposure during abstention')
        return {}
    check(0<=gross<=.120000001 and len(names)>=4,'invalid matched allocation')
    inv={c:1/point['inputs'][c]['sigma'] for c in names}
    check(all(0<x<=1/.015 for x in inv.values()),'unexpected volatility')
    total=fsum(inv.values())
    return {c:-gross*v/total for c,v in inv.items()}


def controls(signals):
    out={}
    for day,point in signals.items():
        target=point['policies'][NAME]
        gross=fsum(map(abs,target.values()))
        same=control_weights(point,gross)
        fixed=control_weights(point,.06 if point['inputs'] else 0.)
        check(abs(sum(same.values())+gross)<1e-12,'gross exposure differs')
        row=dict(asof=point['asof'],last_label=point['last_label'],source=point['id'],
                 policies={MATCH:same,FIXED:fixed})
        row['id']=digest(row)[:20]
        out[day]=row
    return out


def inputs(heldout):
    if heldout:
        record=json.loads(RESULT.read_text())
        primary=record['result']
        check(record['id']==digest([record['created'],primary]),'transfer digest changed')
        data,precision=read(),LOTS
    else:
        primary=json.loads((EVIDENCE/'residual-development.json').read_text())
        data,precision=search.development(),search.KNOWN
    check(primary['source']==digest(data) and primary['lock']==score.locked()['id'],'wrong source')
    signals,checks=score.calendar(data)
    if heldout:
        saved=load(TRACE)
        check(digest(saved)==primary['trace'] and list(signals.values())==saved['signals']
              and checks==saved['audits'],'stored decision differs')
    return primary,data,precision,signals


def evaluate(heldout):
    report,data,precision,signals=inputs(heldout)
    adjusted=controls(signals)
    rows={NAME:report['paths'][NAME]}
    for name in (FIXED,MATCH):
        rows[name],_=score.replay(data,adjusted,precision,name)
    weekly=[]
    for index,(d,point) in enumerate(signals.items()):
        start=TEST+index*7*DAY
        check(point['asof']==start,'wrong weekly time')
        closes=[b['c'] for b in data['BTC'][(d-60)*6:d*6][5::6]]
        trend=fmean(closes[-20:])/fmean(closes)-1
        gross=-sum(point['policies'][NAME].values())
        values={}
        for k,row in rows.items():
            before,after=(row['curve'][j] for j in (7*index,7*index+7))
            check(before['t']==start and after['t']==start+7*DAY<=END,'wrong weekly boundary')
            values[k]=dict(pnl=after['equity']-before['equity'],net=after['equity']/before['equity']-1)
        weekly.append(dict(day=d,asof=start,id=point['id'],gross=gross,btc_trend=trend,
                           regime='Below' if trend<0 else 'At or above',values=values))
    grouped={}
    for regime in ('Below','At or above'):
        samples=[w for w in weekly if w['regime']==regime]
        grouped[regime]=dict(weeks=len(samples),target=fmean(x['gross'] for x in samples) if samples else None,
            pnl={name:sum(x['values'][name]['pnl'] for x in samples) for name in rows})
    for name,row in rows.items():
        check(abs(sum(r['pnl'][name] for r in grouped.values())-10000*row['net'])<1e-6,
              'weekly cash flows do not add up')
    comparisons={}
    for a,b in ((NAME,MATCH),(MATCH,FIXED)):
        daily=[x-y for x,y in zip(rows[a]['daily'],rows[b]['daily'],strict=True)]
        comparisons[a]=dict(reference=b,net=rows[a]['net']-rows[b]['net'],
                           daily=fmean(daily),lower=lower_bound(daily,CONFIG))
    return dict(primary=digest(report),signals=digest(list(adjusted.values())),weeks=weekly,
                groups=grouped,differences=comparisons,controls={k:rows[k] for k in (MATCH,FIXED)})


def run():
    design=locked()
    output=dict(lock=design['id'],development=evaluate(False),transfer=evaluate(True),approved_for_trading=False)
    if EVIDENCE_PATH.exists():
        check(output==json.loads(EVIDENCE_PATH.read_text()),'diagnostic evidence changed')
    else:
        with EVIDENCE_PATH.open('x') as f:
            f.write(canonical(output))
    print('Timing and instrument diagnostics',digest(output))
    return output


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif sys.argv[1:]==[]:
        run()
    else:
        raise SystemExit('usage: python3 research/residual/residual_attribution.py [register]')
