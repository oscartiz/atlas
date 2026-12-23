"""Study registration, turnover screen and immutable public candle and funding archive."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from datetime import UTC, datetime
import importlib.util
import json
import sys
from types import SimpleNamespace

import squeeze_model as m
import residual_search as p
from factor_data import write_once
from history import DAY, HOUR, ROOT, EVIDENCE as E, canonical, now, digest, save, load
from residual_model import check

META=E/'squeeze-universe.json'
PLAN=E/'squeeze-plan.json'
VOLUME=E/'squeeze-screen.json.gz'
PICKS=E/'squeeze-selection.json'
WIRE=E/'squeeze-markets.json.gz'
COVERAGE=E/'squeeze-coverage.json'
LOCK=E/'squeeze-lock.json'
SCORE=E/'squeeze-results.json'
EVENTS=E/'squeeze-events.json.gz'
CACHE=ROOT.parents[1]/'work'/'squeeze-pages'
FILES=(*p.SOURCE,'breadth.py','breadth_data.py','factor_data.py','factor_model.py',
       'squeeze_data.py','squeeze_model.py')
FIRST=189
DAYS=FIRST+364
END=p.END
START=END-DAYS*DAY
TEST=START+FIRST*DAY
RATES=TEST-7*DAY
RANK_END=START
RANK_START=START-28*DAY
BOOT=dict(seed=769301,draws=24000,block_days=28,alpha=.05,tests=len(m.REFS))
CASES=[['Base',1,0],['Double costs',2,0],['Later entry',1,1]]


def candidates():
    slots=json.loads(META.read_text())['slots']
    check(len(slots)==150 and len(set(x[0] for x in slots))==150 and
          all(i==x[2] and type(x[3]) is bool for i,x in enumerate(slots)) and
          slots[:100]==json.loads((E/'factor-universe.json').read_text())['slots'],
          'changed metadata')
    return {c:(lot,i) for c,lot,i,dead in slots[100:] if not dead and c!='ENA'}


def design():
    return dict(code=p.fingerprint(FILES),
        prior=p.fingerprint(['evidence/'+x for x in ('history.json.gz','factor-result.json',
            'factor-universe.json','squeeze-universe.json','unit-plan.json')]),
        question='Can a learned probability of a large price rise help avoid losing short positions, beyond simply reducing total exposure?',
        roster=list(candidates()),ranking_start=RANK_START,ranking_end=RANK_END,
        selection='Active slots 100 to 149 excluding previously studied ENA. Top eight by sum of daily close times volume in 28 complete days preceding all feature history. Smaller slot breaks ties. No substitutions. Current listings induce survivorship bias.',
        candidate=m.NAME,comparisons=list(m.REFS),start=START,first_rate=RATES+HOUR,
        first_decision=TEST,end_exclusive=END,
        model='Weekly pooled 32 nearest neighbors. Five bounded trailing features for price changes over 7 and 28 days, volatility, change in turnover and largest recent daily log rise. Label is price up at least 5% from Sunday 04 UTC to the following Sunday 04 UTC. Use 22 to 26 weeks of mature outcomes, the latest closes 164 hours before the midnight cutoff. Shrink probabilities by 16 pooled observations. Never use funding to train or select shorts.',
        sizing='If at least four names average $2m of daily volume times close for seven days, divide a 12% short budget equally among eligible names. Leave shares with estimated probability at least one third in cash. No redistribution. Compare with the same weekly target gross spread evenly over all eligible names and with the unfiltered 12% short, plus all ten earlier breadth controls.',
        execution='Trade at 04 UTC after Sunday cutoff, with 99.5% sizing, lot floors, $12 minimum increase, 4.5 bp taker fee and 10 bp slippage per fill. Hourly funding uses four-hour close as oracle proxy. Liquidate terminal inventory. Basket controls apply to all $10000 accounts, 2% daily stop and 8% drawdown stop, 0.5x and $4600 gross limit, 25% per name, $2400 per order.',
        data_policy='Full four-hour and hourly grids required. No imputation. Retain wire times and rates. Maximum drift five minutes, rate magnitude at most .005 per hour. No inference if either limit fails. For conflicts show only diagnostics at signed cap and test zero and opposite cap. If any grid is incomplete withhold results.',
        cases=CASES,sensitivity='Run all comparisons under all scenarios and fully refit after omitting each alternative at base costs.',
        prediction='Mean Brier loss over all eligible instrument weeks with four or more eligible names and a complete 04 to 04 UTC outcome. Exclude final week. Compare paired forecasts with the rolling pooled rate. No look ahead, post-hoc retuning or minimum activity exception.',
        inference=BOOT,statistic='Paired daily mean net excess with one-sided circular 28-day block bootstrap. Lower percentile at .05 divided by twelve, within this test only. Daily Sharpe annualized by sqrt(365), cash zero.',
        gates=['complete valid data','positive base net and positive mean per closed position',
            'at least 20 completed positions','net positive excluding best position',
            'profit with doubled costs and separately four hours later',
            'no persistent stop, exposure breach or fill above whole bar volume on the three candidate paths',
            'net positive in at least three of four consecutive 13-week periods',
            'net positive in every omission rerun','strictly lower Brier loss than pooled rate',
            'positive Sharpe above all controls','every adjusted lower bound positive'],
        limits='One historical transfer using new instruments on a known calendar. Local timestamps only. No auto-promotion, trading authority or credit toward paper time.')


def register():
    check(not any(x.exists() for x in (PLAN,VOLUME,PICKS,CACHE,WIRE,COVERAGE,SCORE,LOCK,EVENTS)),
          'already started')
    spec=design()
    t=now()
    write_once(PLAN,dict(study=spec,t=t,id=digest([t,spec])))
    print('Registered',registered()['id'],datetime.fromtimestamp(t/1000,UTC))


def registered():
    r=json.loads(PLAN.read_text())
    check(r['study']==design() and r['t']>=json.loads(META.read_text())['recorded']
          and r['id']==digest([r['t'],r['study']]),'changed registration')
    return r


def private(name):
    spec=importlib.util.spec_from_file_location('squeeze_'+name,ROOT/(name+'.py'))
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def screen():
    mod=private('factor_data')
    mod.candidates=candidates
    mod.registered=registered
    mod.VOLUME,mod.PICKS,mod.WIRE,mod.CACHE,mod.COVERAGE=VOLUME,PICKS,WIRE,CACHE,COVERAGE
    mod.SCORE,mod.LOCK,mod.EVENTS=SCORE,LOCK,EVENTS
    mod.RANK_START,mod.RANK_END=RANK_START,RANK_END
    return mod


def select(batch):
    check(not VOLUME.exists() and not PICKS.exists(),'already screened')
    design_id=registered()['id']
    check(batch['plan']==design_id and registered()['t']<=batch['started']<=now(),'invalid receipt')
    screen().rank(batch['rows'])
    save(VOLUME,dict(**batch,ended=now()))
    screen().freeze()


def selected():
    return screen().selected()


def backend():
    r=selected()
    mod=private('breadth_data')
    mod.past=SimpleNamespace(START=START,END=END,TEST=TEST,RATES=RATES)
    mod.FRESH=tuple(r['selection']['assets'])
    mod.registered=lambda:dict(id=r['id'],created=r['t'])
    mod.CACHE,mod.WIRE,mod.COVERAGE,mod.RESULT,mod.EVENTS=CACHE,WIRE,COVERAGE,SCORE,EVENTS
    return mod


def read():
    raw,status=backend().read()
    status['valid']=status['valid'] and all(x['max_lag_ms']<=300000 for x in status['assets'].values())
    return raw,status


if __name__=='__main__':
    action=sys.argv[1:]
    if action==['register']:
        register()
    elif action==['select']:
        select(json.load(sys.stdin))
    elif action==['collect']:
        backend().collect()
    elif not action:
        print(json.dumps(read()[1],indent=2))
    else:
        raise SystemExit('usage: python3 research/squeeze/squeeze_data.py [register | select | collect]')
