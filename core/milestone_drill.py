"""Full-size, isolated milestone rehearsal. Invented time earns zero trial hours."""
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
from time import monotonic
from unittest.mock import patch

import atlas
import continuity as c
from history import canonical
import journal
import paper
import stop_load
import uptime


def run():
    start = monotonic()
    with stop_load.history(30) as clock:
        stop_load._isolated()
        source = c.paths('primary')[0]
        print('Prepared the temporary 13-account trial in',round(monotonic()-start,1),'seconds',flush=True)
        original = uptime.replay
        calls = []
        def concurrent_replay(*args):
            with closing(c.existing(source,write=True)) as pr, \
                 closing(c.existing(c.paths('hedge')[0],write=True)) as hd:
                stop_load._observe(clock,pr,hd,1)
            calls.append(clock[0])
            return original(*args)
        with closing(c.existing(source)) as db:
            t = clock[0]
            with patch.object(uptime,'replay',side_effect=concurrent_replay):
                atlas.archive(db,paper.evidence(),source.parent)
            c.require(calls==[t+60000],'Missing concurrent observation')
            state = journal.read(db)
            view = uptime.view(db,state,clock[0],True)
            c.require(view['passed'] and state['last_ok']==clock[0] and view['through']==t,
                      'Did not follow the clean observation')
            print('Archived with concurrent update. Rechecking saved prefix.',flush=True)
            proof = uptime.verify_milestone(source,clock[0])
            c.require(proof['eligible'] and proof['head']!=journal.head(db)
                      and proof['last_ok']==t and proof['recent_ms']==uptime.WINDOW,
                      'Unverified synthetic assessment')
            row = uptime.read(source.parent/uptime.MILESTONE,db,state,clock[0])
            c.require(row['audit']['accounts']==10 and uptime.can_publish(db,row,clock[0]),
                      'Primary account replay or mirror check failed')
            stop_load._isolated()
            c.set_stop('primary')
            c.require(not uptime.can_publish(db,row,clock[0]),'Missing external stop veto')
            return dict(synthetic=True,paper_hours=0,approved_for_trading=False,
                        accounts_replayed=row['audit']['accounts'],marks=proof['marks'],
                        funding=row['audit']['funding'],fills=row['audit']['fills'],
                        concurrent_observations=len(calls),verified_prefix=True,external_stop_veto=True)


if __name__=='__main__':
    print('Offline rehearsal only. No real paper hours.',flush=True)
    print(canonical(run()))
