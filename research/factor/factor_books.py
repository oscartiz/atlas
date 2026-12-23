"""Current depth for the joint BTC and alternative-asset order sizing diagnostic."""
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

import factor_data as d
from history import ROOT, EVIDENCE as E, load
from residual_model import check
import residual_search as p

PLAN=E/'factor-liquidity-plan.json'
TAPE=E/'factor-books.json.gz'
WORK=ROOT.parents[1]/'work'/'factor-liquidity'
REPORT=E/'factor-liquidity.json'
ORDERS=E/'factor-orders.json.gz'
LOCK=E/'factor-liquidity-lock.json'
DEPTHS=(100,10,1)
WINDOWS=8
FRAMES=4
INTERVAL=95_000
PAUSE=2_000


def isolated(name):
    spec=importlib.util.spec_from_file_location('factor_'+name,ROOT/(name+'.py'))
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def design():
    s=d.selected()
    return dict(selection=s['id'],source=p.fingerprint(('factor_books.py','ioc_samples.py',
        'market.py','history.py','basket_ioc.py','ioc_depth.py')),
        assets=s['selection']['lots'],frames=FRAMES,windows=WINDOWS,interval=INTERVAL,
        pause=PAUSE,percents=list(DEPTHS),fee_bps=4.5,limit_bps=10,
        requests='At every book window, independently test every nonempty fitted weekly target from the registered panel. Each is a fresh position from flat on 9950 sizing dollars. This does not replicate weekly changes to existing inventory. No leverage, custody, margin or exchange endpoint.',
        plan='Use the same immutable quantities for all three depth treatments. Round down toward zero at first midpoint to observed size precision. Block the entire basket if any leg lacks a timely book, exceeds a 5 bp spread, misses the $12 minimum at its limit price or lacks depth in either direction inside the 10 bp limits. No reallocation.',
        timing='Submit all legs against the subsequent book. Retain price and size from the previous book. Require each exchange timestamp to be strictly after the earlier receipt and book timestamp and at most 15 seconds from receipt. Within one UTC hour. A missing observation leaves that leg unknown.',
        cost='Simulate both short and long legs with displayed prices. Scale only subsequent books to 100%, 10% and 1% visible depth per level rounded down to lots. Unfilled quantities expire. Attempt to unwind confirmed fills immediately using the next book and retry once on a remaining position with refreshed limits. Never increase on a retry.',
        outcome='Track partial baskets, filled hedge versus the actual short quantities at decision midpoints, unmatched positions and net reversal cost on reconciled paths. Current quotes cannot prove past execution or authorize real orders. Never alter the registered historical study.')


def observer():
    mod=isolated('ioc_samples')
    mod.PLAN,mod.TAPE,mod.WORK=PLAN,TAPE,WORK
    mod.LOTS=d.selected()['selection']['lots']
    mod.WINDOWS,mod.INTERVAL,mod.FRAMES,mod.PAUSE=WINDOWS,INTERVAL,FRAMES,PAUSE
    mod.design=design
    return mod


def checked():
    return observer().checked()


if __name__=='__main__':
    observer_module=observer()
    if sys.argv[1:]==['register']:
        check(not d.WIRE.exists() and not d.SCORE.exists(),'historical panel already published')
        observer_module.register()
    elif sys.argv[1:]==['collect']:
        observer_module.collect()
    elif sys.argv[1:]:
        raise SystemExit('usage: python3 research/factor/factor_books.py [register|collect]')
    if sys.argv[1:]!=['register']:
        tape=checked()
        print('Checked',len(tape['windows']),'windows',sum('failure' in f for w in tape['windows'] for f in w),'missing frames')

