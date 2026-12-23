"""A new fixed market panel using the existing eight-hour public-data collector."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import importlib.util
import sys

from history import EVIDENCE,ROOT
import spread_data as earlier
import residual_search as search
import spread_engine as e
import leg_engine
from residual_model import check

LOTS=dict(search.KNOWN)
CANDIDATE='Position stop'
PLAIN='Original spread'
SMALL='Half size'
REFS=(PLAIN,SMALL,*e.REFS)
SCENARIOS=((e.BASE,1,0,0),(e.DOUBLE,2,0,0),(e.LATE,1,1,0),('Delayed exit',1,0,1))
INFERENCE=dict(draws=24000,block_days=28,seed=719524,alpha=.05,tests=len(REFS))
DEVELOPMENT=EVIDENCE/'leg-development.json'
PLAN=EVIDENCE/'leg-plan.json'
CACHE=ROOT.parents[1]/'work'/'leg-pages'
DATA=EVIDENCE/'leg-history.json.gz'
COVERAGE=EVIDENCE/'leg-coverage.json'
REPORT=EVIDENCE/'leg-result.json'
EVENTS=EVIDENCE/'leg-events.json.gz'
FILES=(*earlier.FILES,'spread_analysis.py','leg_data.py','leg_engine.py','leg_check.py','leg_study.py')
INPUTS=('leg-development.json','early-history.json.gz','spread-plan.json','spread-result.json',
        'spread-coverage.json','spread-events.json.gz','spread-history.json.gz','basket-history.json.gz',
        'funding-transfer-data.json.gz','history.json.gz','residual-markets.json.gz','residual-coverage.json')


def design():
    return dict(code=search.fingerprint(FILES),inputs=search.fingerprint(['evidence/'+f for f in INPUTS]),
                precision=LOTS,assets=list(LOTS),start=earlier.START,first=earlier.TEST,end=earlier.END,
                rate_start=earlier.RATES,window_weeks=earlier.WEEKS,
                selection='One exit rule prompted by losses on kPEPE. Transfer to the fixed first basket on the earlier 39 weeks. These asset dates are new. The market regime, BTC and other dates for these assets were seen.',
                schedule='Same eight-hour source, midnight Sunday cutoff, 08 UTC execution, funding rank and liquidity rule as the earlier spread. No substitutions. Incomplete histories can support descriptive common suffixes of 13+ weeks only.',
                treatment=CANDIDATE,loss_threshold_usd=float(leg_engine.LOSS_USD),rest_ms=leg_engine.REST,
                exit_rule='Trigger on any open position at or below -50 USD net since opening at an eight-hour close. Include all execution costs, resizes and funding. Close the entire spread at the next available open. Block all new entries until flat and at least 168 hours after the trigger. Existing account controls take priority.',
                invariants='No intrabar execution assumption. Original daily and drawdown stops, caps, market lots, funding proxy and terminal exit. Four 3% targets, $10000 start, 4.5bp fees and 10bp slippage per side. Half size halves targets only.',
                variants=[list(x) for x in SCENARIOS],
                stress='Double both fees and slippage. Separately delay entry until 16 UTC. Separately delay the position exit by one full extra bar. Ordinary exits are never delayed.',
                controls=list(REFS),inference=INFERENCE,
                risk_checks=['complete history','at least one intervention','no halt, exposure or whole-bar volume violation on all four paths',
                             'strictly lower maximum drawdown than original','strictly smaller mean loss on worst 5% daily returns than original',
                             'net return at least original','no larger maximum drawdown than half size',
                             'no smaller net return than half size'],
                strategy_checks=['positive base result and expectancy','20 or more closed positions','positive in all three stresses',
                                 'positive net after subtracting best episode','positive on every market omission replay',
                                 'at least two positive 13-week blocks','higher Sharpe than every control',
                                 'positive adjusted lower bounds on mean daily excess versus every control'],
                decision='Every risk and strategy check required for research success. No order, paper credit, policy change or live authorization.')


def source():
    """Keep the prior collection code and all of its evidence immutable."""
    spec=importlib.util.spec_from_file_location('leg_collection',ROOT/'spread_data.py')
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.LOTS=LOTS
    module.PLAN,module.CACHE,module.DATA=PLAN,CACHE,DATA
    module.COVERAGE,module.REPORT,module.EVENTS=COVERAGE,REPORT,EVENTS
    module.design=design
    return module


def registered():
    return source().registered()


def read():
    return source().read()


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        import leg_study
        check(leg_study.verify_development() and DEVELOPMENT.exists(),'missing known comparisons')
        source().lock()
    elif sys.argv[1:]==['collect']:
        source().collect()
    elif len(sys.argv)==1:
        _,m=read()
        print(m['source'],m['coverage']['complete'],m['coverage']['usable_weeks'])
    else:
        raise SystemExit('usage: python3 research/leg/leg_data.py [register | collect]')
