"""Offline replay of the HYPE paper worker's change of execution rules."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import closing
import json
import sqlite3

from history import EVIDENCE, load, digest
from hedge_precision import require
import pair_forward as worker
import paper_snapshot as initial
import recovery_replay as recovery

DATA=EVIDENCE/'hedge-transition.json.gz'
BEFORE='b18291f2299e95298418285f81fe6b62cca6061a6fefdc21a7e113aadc6b3643'
AFTER='56a01b3822b76177893694ce421cc4f7953317fc003ea96e34f2e4a369ec8de6'


def verify():
    rows=load(initial.DATA)['history']+load(recovery.DATA)['rows']['history']
    old=json.loads(recovery.PROOF.read_text())['hedge']
    require(rows[-1][0]==old['restored']==68 and rows[-1][-1]==old['head'],'baseline mismatch')
    rows+=load(DATA)
    require([r[0] for r in rows]==list(range(1,877)) and
            rows[873][-1]==BEFORE and rows[-1][-1]==AFTER,'transition changed')
    with closing(sqlite3.connect(':memory:')) as db:
        recovery.apply(db,'hedge',{'history':rows[:874]},True)
        require(worker.replay(db)['head']==BEFORE,'previous worker history changed')
        previous,_=worker.last(db)
        for idx,phase in ((874,'prepare'),(875,'complete')):
            event=json.loads(rows[idx][1])
            require((event['engine'],event['phase'])==('sequential-3',phase),'incorrect new rule')
        recovery.apply(db,'hedge',{'history':rows[874:]},False)
        require(worker.replay(db)['head']==AFTER,'new worker history changed')
        state,_=worker.last(db)
    require(not any((state['gaps'],state['error'],state['stop'],state.get('stage'),state['obligations'])),
            'incomplete transition')
    for name,account in state['books'].items():
        before=previous['books'][name]
        require(account['short']==account['long']==before['long']==before['short'] and
                account['fills']==before['fills'] and not account['halt'],'inventory changed')
    return dict(before=BEFORE,after=AFTER,records=len(rows),last=state['last'],
                elapsed_ms=state['last']-previous['last'],approved_for_trading=False,
                accounts={n:x['long']/worker.SCALE for n,x in state['books'].items()})


if __name__=='__main__':
    print(json.dumps(verify()))

