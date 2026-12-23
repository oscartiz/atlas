"""Verify an archived per-position statement against the full paper history at capture."""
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

from history import EVIDENCE,HOUR,digest,load
import journal
import paper_snapshot as sample
import position_report
import recovery_replay as base
import uptime
import uptime_replay as previous

DATA=EVIDENCE/'position-events.json.gz'
REPORT=EVIDENCE/'position-statement.json'


def replay(delta):
    receipt=previous.run()
    anchor=receipt['uptime']
    uptime.require(delta['prior']==anchor['head'] and delta['as_of']>=anchor['t']
                   and set(delta['rows'])==set(base.TABLES['primary']),'invalid statement boundary')
    with closing(sqlite3.connect(':memory:')) as db:
        base.apply(db,'primary',load(sample.DATA),True)
        base.apply(db,'primary',load(base.DATA)['rows'],False)
        base.apply(db,'primary',load(previous.DATA)['rows'],False)
        uptime.require(journal.head(db)==anchor['head'] and
                       delta['rows']['ledger'][0][0]==anchor['tip']+1,'unknown prior state')
        base.apply(db,'primary',delta['rows'],False)
        db.execute('PRAGMA query_only=ON')
        verified=journal.verify(db)
        audit,proof=uptime.replay(db,delta['as_of'],verified)
        state=journal.read(db)
        result=position_report.report(db,state)
        uptime.require(result['head']==verified['hash']==audit['head']==proof['head']
                       and proof['started']==anchor['started'] and proof['last_ok']==result['asof']
                       and proof['credited_ms']>=anchor['credited_ms'],'inconsistent position history')
        return dict(mode='Recorded BTC and ETH primary paper account',approved_for_trading=False,
                    prior=anchor['head'],data_digest=digest(delta),positions=result,
                    observed=sample.stamp(result['asof']),started=sample.stamp(state['started']),
                    credited_hours=proof['credited_ms']/HOUR,gaps=state['gaps'],
                    uptime=proof,all_accounts_execution=audit)


def run():
    report=replay(load(DATA))
    uptime.require(report==json.loads(REPORT.read_text()),'position statement mismatch')
    return report


if __name__=='__main__':
    print(json.dumps(run(),indent=2,allow_nan=False))
