"""Read the isolated hedge experiment without importing its worker or making API calls."""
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

from history import APP, HOUR, digest


def status(db,t):
    location=Path(db.execute('PRAGMA database_list').fetchone()[2])
    if location.parent!=APP/'state':
        return None
    return read(APP/'hedge-state'/'lab.sqlite3',t)


def read(path,t):
    if not path.exists():
        return None
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.2)) as conn:
            rows=conn.execute('SELECT payload,state,hash FROM history ORDER BY id DESC LIMIT 2').fetchall()
        raw,encoded,h=rows[0]
        prev=rows[1][2] if len(rows)==2 else '0'*64
        if h!=digest([prev,raw,encoded]):
            raise ValueError('unverified observer checkpoint')
        s=json.loads(encoded)
        last=s['last']
        rates=s.get('obligations') or []
        err=s['error'] or ('Fundings pending' if rates else None)
        if not last or not 0<=t-last<=180000:
            err=err or 'Observer stale'
        return dict(t=last,started=s['started'],hours=s['covered']/HOUR,gaps=s['gaps'],
                    operator=s.get('operator',False),error=err,head=h,pending=bool(s.get('stage')),
                    rows=[dict(name=k,spot=v['long']/100,perp=-v['short']/100,
                        equity=v['equity'],gross=v.get('gross',0),fees=v['fees'],
                        funding=v['funding'],fills=v['fills'],halt=v['halt'],
                        mismatch=(v['long']!=v['short']),reason=v.get('reason','Waiting'))
                        for k,v in s['books'].items()])
    except (sqlite3.Error,ValueError,TypeError,KeyError,IndexError,OSError):
        return dict(error='Hedge observer verification failed',rows=[])
