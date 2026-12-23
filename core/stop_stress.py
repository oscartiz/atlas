"""Exercise shutdown confirmation with concurrent simulated heartbeat writes."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic
from unittest.mock import patch
import json

import continuity as c
import emergency
import emergency_drill as drill
import stop_load
from history import canonical, EVIDENCE

PROOFS={30:EVIDENCE/'stop-load.json',90:EVIDENCE/'stop-load-90.json'}


def during_replay(clock,verify):
    """Schedule an independent connection after the last restore snapshot is fixed."""
    initial=stop_load.check(clock,True)
    original=c.verify_db
    writes=[]

    def workers():
        stop_load._isolated()
        clock[0]+=60000
        drill.primary_tick(clock[0],False)
        drill.hedge_tick(clock[0],False,archived=True)
        return stop_load.check(clock,True)

    with ThreadPoolExecutor(max_workers=1) as pool:
        def replay(db,kind):
            filename=Path(db.execute('PRAGMA database_list').fetchone()[2])
            # Only the recovery snapshot has a replication receipt. Avoid
            # firing again if a diagnostic runs a second check.
            has_receipt=db.execute("SELECT 1 FROM sqlite_master WHERE name='recovery_receipt'").fetchone()
            if kind=='hedge' and has_receipt and not writes and filename not in c.paths(kind):
                writes.append(pool.submit(workers))
            result=original(db,kind)
            if writes:
                writes[0].result(timeout=15)
            return result
        with patch.object(c,'verify_db',side_effect=replay):
            report=verify(True)
        c.require(len(writes)==1,'Did not observe the restore pass')
        current=writes[0].result()
    return initial,current,report


def evidence(clock):
    before,after,result=during_replay(clock,emergency.report)
    c.require(result['verified_stopped_and_flat'] and result['paper_only'],'Stop verification failed')
    for kind,row in result['groups'].items():
        c.require(row['replayed'] and row['fresh'] and row['mirrored'] and row['verified']
                  and row['observed_ms']==clock[0] and row['additional_observations']==1
                  and row['replay_record']==before[kind]['records'] and
                  row['record']==after[kind]['records'] and row['head']==after[kind]['head']
                  and before[kind]['head']!=row['head'],'Failed to follow heartbeat')
    return dict(mode='Synthetic load test with concurrent observations',paper_hours=0,
                approved_for_trading=False,accounts=sum(r['accounts'] for r in result['groups'].values()),
                before=before,after=after,confirmed=True)


def run(days=30):
    with stop_load.history(days) as clock:
        start=stop_load.check(clock,False)
        stop_load.stop(clock)
        print('Synthetic history prepared. Starting concurrent verification.',flush=True)
        t=monotonic()
        proof=dict(evidence(clock),minutes=days*1440,open_legs=sum(r['legs'] for r in start.values()))
        print('Verified after',round(monotonic()-t,3),'seconds',flush=True)
    return proof


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--days',type=int,choices=sorted(PROOFS),default=30)
    args=parser.parse_args()
    recorded=json.loads(PROOFS[args.days].read_text())
    print('Offline synthetic load only. Zero credited paper hours.',flush=True)
    result=run(args.days)
    c.require(result==recorded,'Load replay changed')
    print(canonical(result))
