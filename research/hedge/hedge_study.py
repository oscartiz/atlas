"""Reconstruct the historical paired portfolios and compare execution assumptions."""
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
from decimal import Decimal as D
import json
import sys

from history import EVIDENCE, DAY, canonical, digest, load, save
import pair_history
import pair_model as model
import pair_sim
import unit_data
import carry_horizon
import hedge_cost as engine
from hedge_precision import require

REPORT=EVIDENCE/'hedge-cost.json'
TAPE=EVIDENCE/'hedge-orders.json.gz'
ADJUSTED='Duration adjusted'
GROUPS={'HYPE':('HYPE',),'Earlier markets':unit_data.KNOWN,'Transfer':unit_data.NEW}
RULES=(model.MODEL,ADJUSTED,model.ALWAYS,model.TRAIL)
META='e73be0b8549244a98d76e862fc79df61d7107aec5f02f3bfd60440b50f71ebcc'


def read(name):
    return json.loads((EVIDENCE/name).read_text())


def inputs():
    metadata=read('hedge-lots.json')
    require(digest(metadata)==META,'instrument metadata changed')
    raw,coverage=unit_data.read()
    main=load(pair_history.DATA)
    pair_history.check(main)
    p=read('pair-result.json')
    u=read('unit-results.json')
    d=read('duration-result.json')
    a=load(EVIDENCE/'pair-audit.json.gz')
    b=load(EVIDENCE/'unit-events.json.gz')
    c=load(EVIDENCE/'duration-trace.json.gz')
    require(p['data']==digest(main) and u['coverage']==digest(coverage)
            and digest(a)==p['audit'] and digest(b)==u['trace'] and digest(c)==d['trace'],
            'unbound source observations')
    require(not raw['WLD']['spot'] and not u['accounts']['WLD']['complete']
            and set(b['pairs'])==set(unit_data.SLOTS)-{'WLD'},'coverage changed')
    for coin in ('HYPE',*unit_data.KNOWN,*unit_data.NEW):
        if coin=='WLD':
            continue
        single=coin=='HYPE'
        bars=main if single else unit_data.bars(raw,coin)
        first=pair_history.WARM if single else unit_data.WARM
        baseline=dict(model.generate(bars,first,len(bars)//6))
        adjusted=carry_horizon.shrink(bars,baseline)
        original=a['predictions'] if single else b['pairs'][coin]['points']
        for points,saved in ((baseline,original),(adjusted,c[coin]['points'])):
            require(points=={int(k):v for k,v in saved.items()},'forecast replication failed')
        require(all(r is not None for bar in bars for r in bar['rates']),'missing hourly rate')
        lot=metadata['markets'][coin]
        for tag,mult in (('base',1),('stress',2)):
            for rule in RULES:
                archived=True
                if rule==ADJUSTED:
                    reference=c[coin]['events'][tag]
                    expected=d['accounts'][coin]['paths'][tag]
                elif not single:
                    reference=b['pairs'][coin]['events'][tag][rule]
                    expected=u['accounts'][coin]['paths'][tag][rule]
                elif mult==1 or rule==model.MODEL:
                    reference=a['traces'][rule+('-1.0-0.0' if mult==1 else '-2-0.0')]
                    expected=(next(v for v in p['rows'] if v['name']==rule)
                              if mult==1 else p['stress'])
                else:
                    # The original HYPE study only saved stress results for the model.
                    expected,reference=pair_sim.simulate(bars,baseline,rule,first,len(bars)//6,
                                                          stress=mult)
                    archived=False
                yield coin,lot,bars,tag,mult,rule,(adjusted if rule==ADJUSTED else baseline),expected,reference,archived


def compare(saved,events,row,fills,path):
    for name in ('fees','slippage','funding'):
        require(abs(row[name]-saved[name])<1e-6,'baseline '+name+' differs')
    require(abs(row['net']-saved['net']*10000)<1e-6 and row['trades']==saved['trades']
            and row['halt']==saved['halt'],'baseline result differs')
    old=saved.get('closing_equity') or [x['equity'] for x in saved['curve']]
    require(len(old)==len(path) and max(abs(a-float(b)) for a,b in zip(old,path))<1e-6,
            'baseline daily path differs')
    original=[e for e in events if e['kind']=='fill']
    require(len(original)==len(fills) and
            row['settlements']==sum(e['kind']=='funding' for e in events),'baseline counts differ')
    for before,after in zip(original,fills):
        require(before['t']==after['t'] and D(str(before['dq']))==D(after['matched'])
                and abs(before['spot_px']-float(after['spot_px']))<1e-8
                and abs(before['perp_px']-float(after['perp_px']))<1e-8,'baseline quantities or prices differ')


def pool(rows,curves):
    indexed={(x['coin'],x['path'],x['rule'],x['case']):x for x in rows}
    result=[]
    for group,coins in GROUPS.items():
        for tag in ('base','stress'):
            for rule in RULES:
                for case in engine.CASES:
                    items=[indexed[(coin,tag,rule,case)] for coin in coins if coin!='WLD']
                    days=items[0]['days']
                    aggregate=[sum((curves[r['id']][i] for r in items),D(10000 if 'WLD' in coins else 0))
                               for i in range(days+1)]
                    require(all(r['days']==days and r['start']==items[0]['start'] for r in items),
                            'mismatched account windows')
                    stats=engine.stats(aggregate)
                    trades=sum(r['trades'] for r in items)
                    result.append(dict(group=group,rule=rule,path=tag,case=case,capital=int(aggregate[0]),
                                       **stats,trades=trades,per_trade=round(stats['net']/trades,6) if trades else None,
                                       reserve=round(sum(r['reserve'] for r in items),8),
                                       breaches=sum(r['breach_marks'] for r in items)))
    return result


def run():
    rows=[]
    tape={}
    curves={}
    for coin,market,bars,tag,stress,rule,points,expected,events,archived in inputs():
        for case in engine.CASES:
            summary,fills,path=engine.replay(bars,points,model.MODEL if rule==ADJUSTED else rule,
                                             market,case,stress)
            if case=='original':
                try:
                    compare(expected,events,summary,fills,path)
                except ValueError as error:
                    raise ValueError(f'{coin} {tag} {rule} {error}') from error
            key=f'{coin}/{rule}/{tag}/{case}'
            tape[key]=dict(orders=fills,equity=[str(x) for x in path])
            curves[key]=path
            rows.append(dict(id=key,coin=coin,rule=rule,case=case,path=tag,archived_reference=archived,
                             start=bars[0]['t']+min(points)*DAY,**summary))
    require(len(tape)==len(rows)==168,'missing account, cost path or control')
    counts=Counter(e['kind'] for r in rows if r['case']=='original' for e in r['exceptions'])
    return dict(rows=rows,groups=pool(rows,curves),tape=digest(tape),metadata=META,original_flags=dict(counts),
                missing_spot=['WLD'],post_hoc=True,paper_hours=0,approved_for_trading=False),tape


def verify(report,tape):
    require(digest(tape)==report['tape'] and set(tape)=={r['id'] for r in report['rows']},
            'trading receipts changed')
    require(report==read(REPORT.name) and tape==load(TAPE),'execution comparison differs')


if __name__=='__main__':
    if sys.argv[1:] not in ([],['record']):
        raise SystemExit('usage: python3 -B hedge_study.py [record]')
    result,tape=run()
    if sys.argv[1:]:
        require(not REPORT.exists() and not TAPE.exists(),'report already exists')
        save(TAPE,tape)
        with REPORT.open('x') as out:
            out.write(canonical(result)+'\n')
    verify(result,tape)
    print(len(tape),'account paths',result['original_flags'])
    for x in result['groups']:
        if x['rule']==model.MODEL and x['path']=='base':
            print(x['group'],x['case'],round(x['net'],4),x['trades'],'episodes')

