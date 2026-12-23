"""Reconstruct one real daily operating-time check without the installation or network."""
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

from history import EVIDENCE, HOUR, digest, load
import journal
import paper_snapshot as sample
import recovery_replay as prior
import uptime

DATA = EVIDENCE/'operating-events.json.gz'
REPORT = EVIDENCE/'operating-audit.json'


def replay(delta):
    seed,events = load(sample.DATA),load(prior.DATA)
    reference = json.loads(prior.PROOF.read_text())
    uptime.require(digest(seed)==reference['base'] and digest(events)==reference['events'],
                   'unexpected prior paper records')
    with closing(sqlite3.connect(':memory:')) as db:
        prior.apply(db,'primary',seed,True)
        prior.apply(db,'primary',events['rows'],False)
        uptime.require(journal.verify(db)['hash']==reference['primary']['head']==delta['prior'],
                       'unexpected previous checkpoint')
        prior.apply(db,'primary',delta['rows'],False)
        db.execute('PRAGMA query_only=ON')
        verified = journal.verify(db)
        execution,proof = uptime.replay(db,delta['as_of'],verified)
        return dict(mode='Recorded BTC/ETH paper observations',approved_for_trading=False,
                    data_digest=digest(delta),prior=delta['prior'],observed=sample.stamp(proof['last_ok']),
                    started=sample.stamp(proof['started']),verified_hours=proof['credited_ms']/HOUR,
                    gaps=journal.read(db)['gaps'],uptime=proof,audit=execution)


def run():
    report = replay(load(DATA))
    uptime.require(report==json.loads(REPORT.read_text()),'operating-time evidence changed')
    return report


if __name__=='__main__':
    print(json.dumps(run(),indent=2,allow_nan=False))
