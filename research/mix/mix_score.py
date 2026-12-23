"""Predefined walk-forward evaluation. Policy discovery only, never changes a running account."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import json
from statistics import fmean
import sys

import basket_check
from basket_diagnostics import attribution
from cohort import lower_bound
from history import DAY,canonical,digest,load,now,save
import mix_feedback as online
import mix_inputs as plan
import mix_reference
import mix_uncertainty
import mix_quarantine as incident
import policy_mix as mix
import residual_check
import residual_engine as engine
from residual_model import check
import residual_search as past
import residual_transfer as rules


ADDITIONAL = ('mix_feedback.py','mix_reference.py','mix_uncertainty.py','mix_score.py','mix_cases.py',
              'evidence/mix-snx-check.json')
NAMES = (mix.NAME,*plan.CONTROLS)
SHORT = ('name','stress','delay','net','sharpe','drawdown','range_drawdown','expectancy',
         'trades','halt','loss_days','breaches','forced','turnover','fees','slippage',
         'funding','price_pnl','max_gross','range_gross','volume','clock','ledger',
         'periods','excluding_best','trace')


def definition():
    p=plan.registered()
    return dict(policy=p['id'],amendment=incident.registered()['id'],extra=past.fingerprint(ADDITIONAL),
        timing='No reserved sample scored until both code records and public data are complete. Data collection started after the policy lock and before this implementation lock.',
        exception='The original study is disqualified. A second conflict on SNX at 22 UTC October 10 2025 precludes the separate 52-week evaluation. No inference on assumed data and no more calendar changes. Calculate four uniform scenarios. Additionally cross the first two conflicts at the published value, same-sign cap, zero and opposite cap in all 16 combinations for base costs. Keep any further conflicts at the same-sign cap in that grid. Check historical cash separately and report as diagnostics only.',
        comparison='Compare every reference at base, double cost and delayed execution. Use base daily excess for inference. Gross benchmark allocations are before the shared safety buffer.',
        diagnostic='Also display paired daily Sharpe differences from identical 28-day blocks. One-sided tail at .05 / 11. Flat paths use Sharpe zero. No change to the ten screens. Show separate costs and risk for static and cash-matched mixes.',
        feedback='The 26-week window advances by a week. Mark open positions at the preceding close. Stop status at that close controls availability. Keep separate portfolios on each cost and timing scenario.',
        known='Report two previously examined panels as diagnostics. No selection, pooling, additional variant or threshold adjustment.',
        omission='Refit both student and policy histories for every omission. BTC remains the known shared liquidity filter and hedge.',
        audit='Source, positions, simulated costs and cash verified on every path. Reconstruct both the weights and virtual trading histories independently. Archive the new base execution and all weekly allocations.',
        release=False)


def register():
    check(not any(x.exists() for x in (plan.LOCK,plan.PREVIOUS,plan.RESULT,plan.EVENTS)),
          'scoring already started')
    row=definition()
    t=now()
    with plan.LOCK.open('x') as f:
        f.write(canonical(dict(time=t,config=row,id=digest([t,row]))))
    print('Score lock',locked()['id'])


def locked():
    r=json.loads(plan.LOCK.read_text())
    check(r['config']==definition() and r['id']==digest([r['time'],r['config']])
          and r['time']>=plan.registered()['time'],'scoring version changed')
    return r


def validate_policy_calendar(data,lots):
    check(list(data)==list(lots) and len(lots)>=5 and lots['BTC']==5,'bad asset order')
    days=len(data['BTC'])//6
    check(days in (past.DAYS,past.DAYS-182) and
          all(len(b)==days*6 and b[0]['t']==past.END-days*DAY for b in data.values()),
          'incomplete source window')
    signals={d:online.forecast(data,d) for d in range(past.FIRST,days,7)}
    check(list(signals)==list(range(past.FIRST,days,7)),'uneven calendar')
    eligibility={d:mix_reference.verify(data,d,s)['eligible'] for d,s in signals.items()}
    return signals,eligibility


def book(data,lots,forecasts,name,first,stress,delay):
    r,events=engine.simulate(data,forecasts,name,lots,first,stress,delay)
    audit=residual_check.verify(data,forecasts,r,events,lots,first,delay=delay)
    ledger=basket_check.verify(events,r,lots,stress)
    check(audit['fills']==ledger['fills'] and audit['settlements']==ledger['settlements']
          and ledger['episodes']==r['trades'] and
          audit['days']==len(data['BTC'])//6-first==7*audit['signals'],'audit mismatch')
    r.update(clock=audit,ledger=ledger,trace=digest(events))
    return r,events


def decisions(data,lots,points,stress,delay):
    chosen,tape,account=online.sequence(data,lots,stress,delay,until=max(points),points=points)
    sources={}
    for name in mix.EXPERTS:
        history,events=book(data,lots,points,name,past.FIRST,stress,delay)
        verified=online.verify_stream(name,account,tape,history,events)
        sources[name]=dict(verified,ledger=history['ledger'],clock=history['clock'],
                           path=history['trace'],end_equity=history['curve'][-1]['equity'])
    err=online.check_attribution(chosen,tape)
    evidence=dict(teachers=sources,observed=tape,decisions=list(chosen.values()),error=err)
    return chosen,evidence


def run_book(data,lots,signals,name,stress,delay):
    r,trace=book(data,lots,signals,name,plan.FIRST,stress,delay)
    episodes,assets=attribution(trace,r)
    p=r['curve']
    days=len(p)-1
    check(days in (364,546) and p[0]['t']==past.END-days*DAY and p[-1]['t']==past.END,
          'inconsistent evaluation dates')
    periods=[p[i+182]['equity']/p[i]['equity']-1 for i in range(0,days,182)]
    best=max([0.]+[x['net'] for x in episodes])
    r.update(periods=periods,excluding_best=r['ledger']['net_usd']-best)
    summary={k:r[k] for k in SHORT}
    record=dict(curve=p,daily=r['daily'],assets=assets,episodes=episodes)
    return summary,record,trace


def confidence(candidate,reference):
    a,b=candidate['daily'],reference['daily']
    check(len(a)==len(b) and len(a) in (364,546),'wrong comparison window')
    excess=[x-y for x,y in zip(a,b,strict=True)]
    return dict(mean=fmean(excess),lower=lower_bound(excess,plan.SETTINGS))


def compare(paths,omit,pairs,complete):
    base=paths['Base'][mix.NAME]
    check(set(omit)==set(plan.LOTS)-{'BTC'} and set(pairs)==set(plan.CONTROLS) and
          set(paths)=={k for k,_,_ in plan.SCENARIOS} and
          all(set(p)==set(NAMES) for p in paths.values()),'missing comparisons')
    screens = dict(complete=complete,
        expectancy=base['net']>0 and (base['expectancy'] or 0)>0,
        episodes=base['trades']>=20,
        stress=all(paths[k][mix.NAME]['net']>0 for k in ('Double costs','Late rebalance')),
        controls=not any(v['halt'] or v['breaches'] or v['volume']['unsupported']
                         for v in [x[mix.NAME] for x in paths.values()]),
        stability=sum(r>0 for r in base['periods'])>=2,
        concentration=base['excluding_best']>0,
        omissions=all(x['net']>0 for x in omit.values()),
        sharpe=all(base['sharpe']>paths['Base'][k]['sharpe'] for k in plan.CONTROLS),
        inference=complete and all(x['lower']>0 for x in pairs.values()))
    check(tuple(screens)==plan.CHECKS,'changed evaluation screen')
    return screens


def evaluate(data,lots,*,transfer,complete=False):
    """A separate execution of each reference over exactly the same evaluation dates."""
    points,eligibility=validate_policy_calendar(data,lots)
    histories={}
    paths={}
    source={}
    for key,stress,delay in plan.SCENARIOS:
        print('Reconstructing',key,flush=True)
        signals,evidence=decisions(data,lots,points,stress,delay)
        records={}
        book_summaries={}
        for name in NAMES:
            summary,record,events=run_book(data,lots,signals,name,stress,delay)
            book_summaries[name]=summary
            records[name]=record
            if name==mix.NAME and key=='Base':
                evidence['events']=events
        evidence['accounts']=records
        histories[key]=evidence
        paths[key]=book_summaries
        source[key]=dict(weekly=digest(evidence['decisions']),history=digest(evidence['observed']),
                         audit=evidence['teachers'],max_error=evidence['error'])
    outcome=dict(paths=paths,feedback=source,eligible_weeks=sum(bool(points[d]['inputs'])
                 for d in points if d>=plan.FIRST),market_order=list(lots),
                 weeks=len(points)-mix.WEEKS,source=digest(data),approved_for_trading=False,paper_hours=0)
    if not transfer:
        return outcome,None
    omissions={}
    for c in lots:
        if c=='BTC':
            continue
        print('Refitting without',c,flush=True)
        reduced={x:p for x,p in lots.items() if x!=c}
        source_data={x:data[x] for x in reduced}
        subset,_=validate_policy_calendar(source_data,reduced)
        fresh,provenance=decisions(source_data,reduced,subset,1,0)
        summary,_,_=run_book(source_data,reduced,fresh,mix.NAME,1,0)
        omissions[c]=dict(**summary,feedback=digest(provenance))
    accounts=histories['Base']['accounts']
    pairs={n:confidence(accounts[mix.NAME],accounts[n]) if complete else None for n in plan.CONTROLS}
    gaps=mix_uncertainty.paired(accounts,mix.NAME,plan.CONTROLS,plan.SETTINGS) if complete else {}
    check(all(abs(row['gap']-(paths['Base'][mix.NAME]['sharpe']-paths['Base'][k]['sharpe']))<1e-11
              for k,row in gaps.items()),'Sharpe estimates disagree')
    gates=compare(paths,omissions,pairs,complete)
    evidence=dict(scenarios=histories,underlying=list(points.values()),
                  eligible=[eligibility[d] for d in points])
    outcome.update(bounds=pairs,sharpe_differences=gaps,omissions=omissions,checks=gates,
                   passes_screen=all(gates.values()),evidence=digest(evidence))
    return outcome,evidence


def seal(path,payload,earliest):
    if not path.exists():
        t=now()
        check(t>=earliest,'invalid creation time')
        record=dict(t=t,payload=payload,id=digest([t,payload]))
        with path.open('x') as f:
            f.write(canonical(record))
    record=json.loads(path.read_text())
    check(record['t']>=earliest and record['id']==digest([record['t'],record['payload']]) and
          canonical(record['payload'])==canonical(payload),'saved evaluation changed')
    return record


def print_result(result):
    base=result['paths']['Base']
    for n in (mix.NAME,*plan.CONTROLS):
        p=base[n]
        print(n,*(round(x,4) for x in (100*p['net'],p['sharpe'],100*p['drawdown'])),
              p['trades'],p['halt'])
    for k in ('Double costs','Late rebalance'):
        print(k,round(100*result['paths'][k][mix.NAME]['net'],4))


def previous():
    version=locked()
    samples={}
    for label,data,lots in [('ATOM group',past.development(),past.KNOWN),
                            ('DOGE group',rules.read(),rules.LOTS)]:
        print('Previously studied',label,flush=True)
        samples[label],_=evaluate(data,lots,transfer=False)
        print_result(samples[label])
    return seal(plan.PREVIOUS,dict(groups=samples,lock=version['id']),version['time'])


def earlier(version):
    prior=json.loads(plan.PREVIOUS.read_text())
    check(prior['payload']['lock']==version['id'] and
          set(prior['payload']['groups'])=={'ATOM group','DOGE group'},'wrong diagnostic groups')
    return seal(plan.PREVIOUS,prior['payload'],version['time'])


def run():
    import mix_cases
    version=locked()
    prior=earlier(version)
    data=incident.read()
    for evidence in (incident.INCIDENT,plan.EVIDENCE/'mix-snx-check.json'):
        daily=json.loads(evidence.read_text())
        from decimal import Decimal
        check(len(daily['rows'])==daily['daily_check']['n_events']==24 and
              sum(Decimal(x['fundingRate']) for x in daily['rows'])==
              Decimal(daily['daily_check']['funding_rate']),'funding day differs from aggregate')
        for x in daily['rows']:
            ix=(x['time']//plan.HOUR*plan.HOUR-past.START-1)//plan.HOUR
            check(data[daily['coin']][ix//4]['rates'][ix%4]==float(x['fundingRate']),
                  'funding observation changed')
    coverage=json.loads(incident.RECEIPT.read_text())
    check(coverage['frozen']>=version['time']>=incident.registered()['t'],
          'scoring implementation must precede the completed input file')
    result,evidence=mix_cases.evaluate_all(data,coverage,sys.modules[__name__])
    result.update(selection=prior['id'],lock=version['id'],source_record=digest(coverage))
    if plan.EVENTS.exists():
        check(digest(load(plan.EVENTS))==result['evidence'],'archived decision or cash trail changed')
    else:
        check(not plan.RESULT.exists(),'lost decision trail')
        save(plan.EVENTS,evidence)
    seal(plan.RESULT,result,max(prior['t'],coverage['frozen']))
    print('Strict 78-week assessment rejected at the data gate')
    for group in ('bounded','clean'):
        if result[group]:
            print(group)
            print_result(result[group])
            print(result[group]['checks'])
    return result


if __name__=='__main__':
    if sys.argv[1:]==['lock']:
        register()
    elif sys.argv[1:]==['known']:
        previous()
    elif not sys.argv[1:]:
        run()
    else:
        raise SystemExit('use lock, known or no arguments')
