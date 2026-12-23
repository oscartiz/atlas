"""Exploratory follow-up to the transfer study. No change to any registered worker."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from collections import Counter
import json
from statistics import median
import sys

import pair_check
import pair_history
import pair_model as pm
import pair_study
import unit_audit
import unit_data as u
import unit_study as study
from history import ROOT,EVIDENCE,BAR,DAY,canonical,digest,load,now,save,write

PLAN=EVIDENCE/'duration-plan.json'
TRACE=EVIDENCE/'duration-trace.json.gz'
RESULT=EVIDENCE/'duration-result.json'
N=90


def definition():
    lock,_=study.guarded()
    return dict(transfer=lock['id'],prior_results=digest(json.loads(study.RESULT.read_text())),
            hype_results=digest(json.loads(pair_study.RESULT.read_text())),
            code=digest((ROOT/'carry_horizon.py').read_text()),
            purpose='Exploratory only. All results of the previous study were seen before this rule.',
            assumption='Liquidity eligibility is a two-state Markov process. Forecast edge accrues evenly over 28 days.',
            observation='Last 90 fully observed daily liquidity and price divergence checks before forecast day',
            rule='Estimate P(eligible tomorrow | eligible today) with one pseudo-success and one pseudo-failure. Scale entry edge by the expected surviving fraction of 28 days.',
            comparison='One rule with no parameter search. Retain both study groups and repeat separately on HYPE. No production promotion.')


def register():
    u.check(not any(x.exists() for x in (PLAN,TRACE,RESULT)),'Duration analysis already registered')
    p=dict(created=now(),definition=definition())
    p['id']=digest(p)
    write(PLAN,canonical(p).encode())
    print('Exploratory rule',p['id'])


def estimate(flags):
    u.check(len(flags)==N and all(type(x) is bool for x in flags),'Need 90 past eligibility flags')
    chances=sum(flags[:-1])
    successes=sum(a and b for a,b in zip(flags,flags[1:]))
    p=(1+successes)/(2+chances)
    days=sum(p**k for k in range(pm.HORIZON))
    return dict(at_risk=chances,continued=successes,probability=p,expected_days=days)


def shrink(bars,baseline):
    # Each feature at day j uses data through midnight. The j 04:00 opening
    # basis check joins the training set only on a later date.
    flags={}
    out={}
    for d,original in sorted(baseline.items()):
        u.check(d>=N+30 and original['asof']==bars[0]['t']+d*DAY and
                original['id']==digest({k:v for k,v in original.items() if k!='id'})[:16],
                'Invalid underlying forecast')
        for j in range(d-N,d):
            if j in flags:
                continue
            opening=bars[6*j+1]
            u.check(opening['t']==bars[0]['t']+j*DAY+BAR and
                    opening['t']<original['asof'],'Unsettled eligibility observation')
            ok,_=pm.decide(pm.ALWAYS,pm.obs(bars,j),False)
            flags[j]=ok and abs(opening['perp']['o']/opening['spot']['o']-1)<=.005
        duration=estimate([flags[j] for j in range(d-N,d)])
        record={k:v for k,v in original.items() if k!='id'}
        # The original hold criterion depends on the sign of the edge, so
        # multiplying by this strictly positive fraction changes only entries.
        record.update(edge=original['edge']*(duration['expected_days']/pm.HORIZON),
                      original_id=original['id'],original_edge=original['edge'],
                      duration=duration,eligibility_asof=bars[(d-1)*6+1]['t'])
        record['id']=digest(record)[:16]
        u.check(pm.decide(pm.MODEL,record,True)==pm.decide(pm.MODEL,original,True) and
                (not pm.decide(pm.MODEL,record,False)[0] or pm.decide(pm.MODEL,original,False)[0]),
                'Rule unexpectedly changed an exit or created an entry signal')
        out[d]=record
    return out


def replay(bars,precision,first,last,old):
    initial=dict(pm.generate(bars,first,last))
    proposal=shrink(bars,initial)
    sim=study.engine(precision)
    saved=dict(points=proposal,events={})
    result=dict(paths={},complete=True)
    for path,stress in (('base',1),('stress',2)):
        original,events=sim(bars,initial,pm.MODEL,first,last,stress=stress)
        u.check(abs(old[path]-original['net'])<1e-12,'Baseline replay changed')
        prior=study.episodes(events,10**precision)
        if path=='base':
            predicted=[proposal[(e['open']-bars[0]['t'])//DAY]['duration']['expected_days'] for e in prior]
            result['earlier']=dict(trades=len(prior),actual_median_days=median(
                (e['close']-e['open'])/DAY for e in prior) if prior else None,
                model_median_days=median(predicted) if predicted else None,at_most_one_day=sum(
                e['close']-e['open']<=DAY for e in prior),exit_reasons=dict(Counter(e['reason'] for e in prior)))
        r,trace=sim(bars,proposal,pm.MODEL,first,last,stress=stress)
        audit=unit_audit.audit(bars,proposal,pm.MODEL,first,last,trace,r,precision,stress)
        verified=pair_check.verify(trace,r,precision,stress=stress)
        saved['events'][path]=trace
        result['paths'][path]=dict(net=r['net'],trades=r['trades'],fees=r['fees'],funding=r['funding'],
                slippage=r['slippage'],halt=r['halt'],exposure=audit,verified=verified,
                episodes=study.episodes(trace,10**precision),closing_equity=[x['equity'] for x in r['curve']])
    return result,saved


def run():
    p=json.loads(PLAN.read_text())
    u.check(p['definition']==definition() and p['id']==digest({k:v for k,v in p.items() if k!='id'}),
            'Duration analysis changed')
    raw,coverage=u.read()
    accounts={}
    trace={}
    results=json.loads(study.RESULT.read_text())
    u.check(results['coverage']==digest(coverage),'Transfer data changed')
    for coin in u.SLOTS:
        old=results['accounts'][coin]
        if not old['complete']:
            accounts[coin]=dict(complete=False)
            continue
        accounts[coin],trace[coin]=replay(u.bars(raw,coin),u.plan()['markets'][coin]['common_decimals'],
            u.WARM,u.DAYS,{k:old['paths'][k][pm.MODEL]['net'] for k in ('base','stress')})
    hype=json.loads(pair_study.RESULT.read_text())
    bars=load(pair_history.DATA)
    u.check(digest(bars)==hype['data'],'HYPE source mismatch')
    accounts['HYPE'],trace['HYPE']=replay(bars,pair_history.DECIMALS,pair_history.WARM,
         pair_study.END_INDEX,dict(base=hype['rows'][0]['net'],stress=hype['stress']['net']))
    groups={}
    for group,members in (('primary',u.NEW),('diagnostic',u.KNOWN),('hype',('HYPE',))):
        size=u.DAYS-u.WARM if group!='hype' else pair_study.END_INDEX-pair_history.WARM
        groups[group]={}
        for path in ('base','stress'):
            rows={k:(accounts[k]['paths'][path] if accounts[k]['complete'] else None) for k in members}
            pooled=study.pool(members,rows,size)
            prior=(results[group]['paths'][path][pm.MODEL] if group!='hype'
                   else (hype['rows'][0] if path=='base' else hype['stress']))
            pooled.update(prior_net=prior['net'],prior_trades=prior['trades'])
            groups[group][path]=pooled
            print(group,path,{k:pooled[k] for k in ('prior_net','net','sharpe','prior_trades','trades','violations')})
    summary=dict(exploratory=True,approved_for_trading=False,plan=p['id'],trace=digest(trace),
                 accounts=accounts,groups=groups)
    if RESULT.exists() or TRACE.exists():
        u.check(canonical(summary)==RESULT.read_text() and digest(load(TRACE))==summary['trace'],
                'Duration replay differs')
    else:
        save(TRACE,trace)
        write(RESULT,canonical(summary).encode())
    return summary


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif len(sys.argv)==1:
        run()
    else:
        raise SystemExit('usage: python3 research/carry/carry_horizon.py [register]')
