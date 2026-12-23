"""Recreate both initial paper ledgers in memory using fixed schemas and data only."""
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
from datetime import UTC, datetime
import json
import sqlite3

from history import EVIDENCE, HOUR, digest, load
import journal
import pair_forward
import paper_audit

DATA=EVIDENCE/'initial-paper.json.gz'
SUMMARY=EVIDENCE/'initial-paper-audit.json'
# Table names and schema never come from the serialized evidence.
SCHEMA={
    'ledger':'id INTEGER PRIMARY KEY,t,kind,coin,message,body,prev,hash TEXT UNIQUE',
    'checkpoint':'id INTEGER PRIMARY KEY CHECK(id=1),state',
    'curve':'t INTEGER PRIMARY KEY,equity,covered',
    'history':'id INTEGER PRIMARY KEY,payload,state,hash TEXT UNIQUE',
}


def stamp(ms):
    return datetime.fromtimestamp(ms/1000,UTC).isoformat(timespec='milliseconds')


def verify(rows):
    if set(rows)!=set(SCHEMA):
        raise ValueError('unexpected snapshot tables')
    with closing(sqlite3.connect(':memory:')) as db:
        with db:
            for name,schema in SCHEMA.items():
                db.execute(f'CREATE TABLE {name}({schema})')
                marks=','.join('?' for _ in schema.split(','))
                db.executemany(f'INSERT INTO {name} VALUES({marks})',rows[name])
        db.execute('PRAGMA query_only=ON')
        main=journal.verify(db)
        execution=paper_audit.audit(db)
        if main['hash']!=execution['head']:
            raise ValueError('independent audits used different snapshots')
        s=journal.read(db)
        hedge=pair_forward.replay(db)
        state,head=pair_forward.last(db)
        if hedge['head']!=head or state.get('stage'):
            raise ValueError('incomplete hedge observation')
        phases={}
        for raw, in db.execute('SELECT payload FROM history ORDER BY id'):
            kind=json.loads(raw).get('phase','legacy')
            phases[kind]=phases.get(kind,0)+1
    return dict(mode='Initial paper evidence only',approved_for_trading=False,
        data_digest=digest(rows),
        primary=dict(started=stamp(s['started']),observed=stamp(s['last_ok']),
                     hours=s['covered']/HOUR,gaps=s['gaps'],replay=main,execution=execution),
        hedge=dict(started=stamp(state['started']),observed=stamp(state['last']),
                   gaps=state['gaps'],pending=len(state['obligations']),phases=phases,replay=hedge,
                   accounts={n:dict(spot=a['long']/100,perp=-a['short']/100,
                                    fills=a['fills'],equity=a['equity'],halt=a['halt'])
                             for n,a in state['books'].items()}))


def run():
    report=verify(load(DATA))
    if report!=json.loads(SUMMARY.read_text()):
        raise ValueError('initial paper replay does not match saved report')
    return report


if __name__=='__main__':
    print(json.dumps(run(),indent=2,allow_nan=False))
