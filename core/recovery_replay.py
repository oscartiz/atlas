"""Offline recovery rehearsal from the first paper snapshot and a later journal suffix."""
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
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import continuity
import paper_snapshot as sample
from history import EVIDENCE,load,digest,HOUR

DATA=EVIDENCE/'recovery-events.json.gz'
PROOF=EVIDENCE/'recovery-proof.json'
TABLES={'primary':('ledger','curve','checkpoint'),'hedge':('history',)}


def apply(db,kind,rows,initial):
    with db:
        db.execute('BEGIN IMMEDIATE')
        for table in TABLES[kind]:
            schema=sample.SCHEMA[table]
            if initial:
                db.execute(f'CREATE TABLE {table}({schema})')
            marks=','.join('?' for _ in schema.split(','))
            verb='INSERT OR REPLACE' if table=='checkpoint' else 'INSERT'
            db.executemany(f'{verb} INTO {table} VALUES({marks})',rows[table])


def replay(delta):
    base=load(sample.DATA)
    first=sample.run()
    if set(delta['rows'])!=set(sample.SCHEMA) or delta['base']!=digest(base):
        raise ValueError('unexpected recovery evidence')
    result=dict(base=digest(base),events=digest(delta),approved_for_trading=False)
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        for kind in TABLES:
            source=root/(kind+'.sqlite3')
            recovered=root/'copies'/source.name
            table=TABLES[kind][0]
            with closing(sqlite3.connect(source)) as db:
                apply(db,kind,base,True)
                seed=continuity.seed(source,recovered,kind)
                original=first[kind]['replay']
                if seed['hash']!=(original.get('head') or original.get('hash')):
                    raise ValueError('initial recovery checkpoint mismatch')
                apply(db,kind,delta['rows'],False)
                receipt=continuity.sync(source,recovered,kind)
                if continuity.sync(source,recovered,kind)!=receipt:
                    raise ValueError('duplicate replication')
                restore=continuity.drill(recovered,kind)
                if restore['hash']!=receipt['hash'] or restore['id']<=seed['id']:
                    raise ValueError('restored state does not match expected history')
                i,h=delta['deployment'][kind]
                expected=db.execute('SELECT hash FROM '+table+' WHERE id=?',(i,)).fetchone()
                if not seed['id']<i<restore['id'] or expected!=(h,):
                    raise ValueError('unverified deployment boundary')
                state=json.loads(db.execute('SELECT state FROM '+('checkpoint' if kind=='primary' else
                                 'history ORDER BY id DESC LIMIT 1')).fetchone()[0])
                result[kind]=dict(initial=seed['id'],enrolled=i,enrollment_hash=h,
                                  restored=restore['id'],head=restore['hash'],accounts=restore['accounts'],
                                  started=sample.stamp(state['started']),
                                  observed=sample.stamp(state['last_ok' if kind=='primary' else 'last']),
                                  gaps=state['gaps'],covered_hours=state['covered']/HOUR,
                                  unsettled=restore['unsettled'])
                if kind=='primary':
                    result[kind].update(fills=restore['fills'],funding=restore['funding'])
                else:
                    result[kind].update(pending_stage=restore['pending_stage'],
                        books={name:dict(spot=x['long']/100,perp=-x['short']/100,
                                         funding=x['funding'],fills=x['fills']) for name,x in state['books'].items()})
    return result


def run():
    result=replay(load(DATA))
    if result!=json.loads(PROOF.read_text()):
        raise ValueError('saved recovery rehearsal differs')
    return result


if __name__=='__main__':
    print(json.dumps(run(),indent=2))
