"""Register the BTC hedge test, rank untouched contracts on past turnover, and freeze public data."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal
import importlib.util
import json
import sys
from datetime import datetime, UTC

from history import ROOT, EVIDENCE as E, HOUR, DAY, BAR, digest, load, now, canonical, save, require_grid
import factor_model as m
import residual_search as p
from residual_model import check

META=E/'factor-universe.json'
PLAN=E/'factor-plan.json'
VOLUME=E/'factor-screen.json.gz'
PICKS=E/'factor-selection.json'
WIRE=E/'factor-markets.json.gz'
COVERAGE=E/'factor-coverage.json'
SCORE=E/'factor-result.json'
LOCK=E/'factor-lock.json'
EVENTS=E/'factor-events.json.gz'
CACHE=ROOT.parents[1]/'work'/'factor-pages'
RANK_END=p.RATES
RANK_START=RANK_END-28*DAY
FILES=(*p.SOURCE,'breadth.py','breadth_check.py','breadth_data.py','factor_model.py','factor_data.py')
BOOT=dict(seed=643141,draws=24000,block_days=28,alpha=.05,tests=len(m.REFS))
CASES=[['Base',1,0],['Double costs',2,0],['Later entry',1,1]]


def candidates():
    slots=json.loads(META.read_text())['slots']
    check(len(slots)==100 and all(i==x[2] and type(x[3]) is bool for i,x in enumerate(slots)) and
          len({x[0] for x in slots})==100 and slots[:50]==json.loads(
              (E/'breadth-universe.json').read_text())['slots'],'changed historical roster')
    return {c:(lot,i) for c,lot,i,dead in slots[50:] if not dead}


def design():
    return dict(implementation=p.fingerprint(FILES),
        previous=p.fingerprint(['evidence/'+f for f in ('breadth-universe.json','breadth-results.json',
            'residual-selection.json','history.json.gz','factor-universe.json')]),
        roster=list(candidates()),ranking_start=RANK_START,ranking_end=RANK_END,
        selection='Slots 50 through 99 inclusive, active in metadata. Rank by sum of close times volume in the preceding 28 complete UTC daily candles, ending seven days before the first weekly decision. Top eight with complete data, ties by lower slot. No later substitutions. Current listings induce survivor bias.',
        question='Does adding a rolling Bitcoin hedge to the equal-weight majority rule improve net performance relative to both simpler hedges and outright shorts? The previous majority signal and equal weights were selected on other contracts during overlapping dates. BTC is previously observed.',
        candidate=m.NAME,comparisons=list(m.REFS),start=p.START,first_rate=p.RATES+HOUR,
        first_decision=p.TEST,end_exclusive=p.END,
        rule='Each Sunday at 00 UTC use 60 closed days. Require BTC and at least four selected contracts with at least 2 million USD of mean daily turnover over seven days. Require a strict majority of liquid alternatives with 20 day average below 60 day average. Apply the previous breadth volatility scale to 12% gross shorts, equally weighted. Estimate OLS with intercept of mean daily alternative log returns on BTC over 56 changes. Coefficient limited to [0,2], zero on constant BTC. Add a long BTC position at coefficient times short size and shrink both proportionally to fit 24% gross.',
        controls='Same eligibility. Continuous fitted hedge without the majority trigger. Dollar hedge adds one BTC dollar per dollar short. Matched short and BTC leg isolate the candidate allocations. Ten earlier breadth policies including outright majority, trend, funding, continuous short and cash.',
        execution='04 UTC entry from the next four-hour bar after the cutoff. Target 99.5% of equity times weights. Simulate both sides with quantity floors, $12 minimum increase, 4.5 bp taker fees and 10 bp adverse slippage per fill. Pay or collect hourly funding on inventory into each settlement, using the enclosing four-hour close as oracle proxy. Liquidate terminal inventory. Same risk controls for all accounts, $10000 initial equity, 2% daily stop, 8% persistent stop, 0.5x or $4600 gross, 25% per name, $2400 per order.',
        scenarios=CASES, auxiliary='Run all comparisons under each scenario. Independently refit after omitting each alternative. Report realized daily BTC exposure against the matched short, hedge P&L and costs. No strategy reselection.',
        data_policy='Complete four-hour grid and all hourly rates required. No substitutions. Preserve wire timestamps. Absolute hourly rate above .005 or more than five minutes of settlement timestamp drift disqualifies inference. Only diagnostic results with conflicting rates capped to the documented signed limit, and zero and opposite-cap sensitivities for candidate paths. A missing observation disqualifies the panel. If the last 52 weeks and 70 days of warmup are intact, permit that suffix as descriptive only. Never impute a missing observation.',
        inference=BOOT,statistic='Annualized daily Sharpe with cash convention zero. Paired daily net excess mean, one-sided circular block bootstrap lower percentile with alpha divided by 14. No correction across the research program. Report only with valid full sample.',
        gates=['complete original data, no conflicts','positive net and mean net per closed position',
               '20 completed positions or more','positive base net excluding best episode',
               'profit under double costs and separate four hour delay',
               'no persistent halt, risk breach or fill above observed bar volume in all three paths',
               'three or more profitable 26-week blocks of four','positive in every leave-one-out rerun',
               'reduce absolute daily beta to BTC versus matched short on original calendar',
               'positive Sharpe above all fourteen controls','positive adjusted lower bound versus every comparison'],
        limit='Instrument transfer on previously studied dates. Local hashes only. No authority to promote, trade or add paper time.')


def write_once(path,body):
    with path.open('x') as f:
        f.write(canonical(body))


def register():
    check(not any(x.exists() for x in (PLAN,CACHE,VOLUME,PICKS,WIRE,COVERAGE,SCORE,LOCK,EVENTS)),
          'study already started')
    study=design()
    t=now()
    write_once(PLAN,dict(study=study,t=t,id=digest([t,study])))
    print('Registered',registered()['id'],datetime.fromtimestamp(t/1000,UTC))


def registered():
    r=json.loads(PLAN.read_text())
    check(r['study']==design() and r['t']>=json.loads(META.read_text())['recorded'] and
          r['id']==digest([r['t'],r['study']]),'changed data or model registration')
    return r


def rank(rows):
    universe=candidates()
    check(set(rows)==set(universe),'wrong screen universe')
    scored=[]
    for coin,(lot,slot) in universe.items():
        grid={}
        for r in rows[coin]:
            t=r['t']
            check(type(t) is int and t%DAY==0 and RANK_START<=t<RANK_END and t not in grid,
                  'invalid screening date')
            close,volume=Decimal(str(r['c'])),Decimal(str(r['v']))
            check(close.is_finite() and close>0 and volume.is_finite() and volume>=0,
                  'invalid screening input')
            grid[t]=close*volume
        score=sum(grid.values(),Decimal(0))
        scored.append(dict(coin=coin,slot=slot,lot=lot,days=len(grid),turnover=str(score)))
    ordered=sorted(scored,key=lambda x:(x['days']!=28,-Decimal(x['turnover']),x['slot']))
    check(ordered[7]['days']==28,'too few complete screens')
    return ordered


def selection():
    r=registered()
    screen=load(VOLUME)
    check(r['t']<=screen['started']<=screen['ended'] and screen['plan']==r['id'],'invalid screen')
    ranking=rank(screen['rows'])
    return dict(plan=r['id'],screen=digest(screen),ranking=ranking,
                assets=[x['coin'] for x in ranking[:8]],
                lots={'BTC':5,**{x['coin']:x['lot'] for x in ranking[:8]}})


def freeze():
    check(not any(x.exists() for x in (PICKS,CACHE,WIRE,COVERAGE,SCORE,LOCK,EVENTS)),
          'evaluation data already present')
    sel=selection()
    t=now()
    write_once(PICKS,dict(t=t,selection=sel,id=digest([sel,t])))
    print('Selected',selected()['selection']['assets'],datetime.fromtimestamp(t/1000,UTC))


def selected():
    r=json.loads(PICKS.read_text())
    check(r['selection']==selection() and r['t']>=load(VOLUME)['ended'] and
          r['id']==digest([r['selection'],r['t']]),'changed instrument selection')
    return r


def backend():
    # Private module instance reuses the vetted, rate-limited hourly collector.
    r=selected()
    spec=importlib.util.spec_from_file_location('factor_history',ROOT/'breadth_data.py')
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.FRESH=tuple(r['selection']['assets'])
    mod.registered=lambda:dict(id=r['id'],created=r['t'])
    mod.CACHE,mod.WIRE,mod.COVERAGE,mod.RESULT,mod.EVENTS=CACHE,WIRE,COVERAGE,SCORE,EVENTS
    return mod


def read():
    raw,status=backend().read()
    check(all(abs(a['max_lag_ms'])<=HOUR//2 for a in status['assets'].values()),'hour mismatch')
    status['valid']=status['valid'] and all(x['max_lag_ms']<=300000 for x in status['assets'].values())
    return raw,status


if __name__=='__main__':
    action=sys.argv[1:]
    if action==['register']:
        register()
    elif action==['select']:
        freeze()
    elif action==['collect']:
        backend().collect()
    elif not action:
        print(json.dumps(read()[1],indent=2))
    else:
        raise SystemExit('usage: python3 research/factor/factor_data.py [register | select | collect]')

