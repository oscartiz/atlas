"""Read one complete, previously committed UTC market hour. Never opens either source writable."""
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

import book_tape as tape
import journal
from history import HOUR, digest
from flow_alpha import check, validate

PRIMARY='paper.sqlite3'


def open_read(directory):
    p=directory/PRIMARY
    check(p.is_file() and not p.is_symlink(),'missing primary ledger')
    db=sqlite3.connect(p.absolute().as_uri()+'?mode=ro',uri=True,timeout=.1)
    db.execute('PRAGMA query_only=ON')
    return db


def state(directory):
    with closing(open_read(directory)) as db:
        db.execute('BEGIN')
        s=journal.read(db)
        check(type(s['started']) is int and type(s['last_ok']) is int,'trial unavailable')
        mark=tape._mark(db.execute(tape.MARK+' ORDER BY id DESC LIMIT 1').fetchone())
        check(mark[1]==s['last_ok'],'unexpected mark time')
    marker=directory/'operator-stop'
    stop=marker.is_symlink() or (marker.exists() and marker.read_bytes()!=b'clear')
    return dict(trial=s['started'],through=mark[1],policy=mark[3],
                paused=bool(stop or s['error'] or s['a']['halt'] or s['a']['daily_stop'] or s['obligations']))


def anchor(directory):
    with tape._pair(directory/tape.FOLDER,'ro') as db:
        db.execute('BEGIN')
        first,last=tape._bounds(db)
        return dict(first=tape._pin(first),latest=tape._pin(last),policy=last[5])


def read_hour(directory,cfg,start):
    """Pin both boundary marks. No post-boundary data are used as predictors."""
    end=start+HOUR
    with tape._pair(directory/tape.FOLDER,'ro') as db:
        db.execute('BEGIN')
        first,last=tape._bounds(db)
        check(tape._pin(first)==cfg['first'] and last[0]>=cfg['anchor'][0],
              'different book enrollment')
        pin=db.execute('SELECT * FROM books WHERE seq=?',(cfg['anchor'][0],)).fetchone()
        check(pin and tape._pin(pin)==cfg['anchor'],'broken enrollment anchor')
        tape._check(pin)
        before=db.execute('SELECT seq FROM books WHERE t<? ORDER BY t DESC LIMIT 1',(start,)).fetchone()
        after=db.execute('SELECT seq FROM books WHERE t>=? ORDER BY t LIMIT 1',(end,)).fetchone()
        check(before and after and 2<=after[0]-before[0]<=180,'hour not bracketed')
        rows=db.execute('SELECT * FROM books WHERE seq BETWEEN ? AND ? ORDER BY seq',
                        (before[0],after[0])).fetchall()
    check(len(rows)==after[0]-before[0]+1 and rows[0][3]<start<=rows[1][3] and
          rows[-2][3]<end<=rows[-1][3],'missing market interval')
    with closing(open_read(directory)) as db:
        records=db.execute('SELECT id,t,kind,coin,message,body,prev,hash FROM ledger '
                           'WHERE id BETWEEN ? AND ? ORDER BY id',(rows[0][2],rows[-1][2])).fetchall()
    marks=[]
    incident=False
    for j,event in enumerate(records):
        i,t,k,c,msg,raw,prev,h=event
        check(i==rows[0][2]+j and (not j or prev==records[j-1][-1]) and
              digest([prev,t,k,c,msg,raw])==h,'bad paper record')
        if k=='mark':
            marks.append(event)
        if start<=t<end and k in ('error','gap','control'):
            incident=True
    check(len(marks)==len(rows),'missing paper books')
    frames=[]
    for j,(row,event) in enumerate(zip(rows,marks,strict=True)):
        tape._check(row)
        seq,trial,i,t,h,policy,raw,prev,_=row
        check(seq==before[0]+j and trial==cfg['trial'] and policy==cfg['policy']
              and (not j or (rows[j-1][-1]==prev and t>rows[j-1][3])),'broken tape chain')
        mark=tape._mark(event)
        check(mark[:4]==(i,t,h,policy),'unmatched paper mark')
        if not 0<j<len(rows)-1:
            continue
        snap=json.loads(raw)
        tape._validate(snap,mark)
        body=json.loads(event[5])
        frames.append(dict(t=t,books=snap,markets=mark[4],
                           guard=bool(body['degraded'] or body['unsettled'] or cfg['incumbent'] in body['halted'])))
    validate(start,frames)
    source=dict(start=start,first=tape._pin(rows[1]),last=tape._pin(rows[-2]),after=tape._pin(rows[-1]),
                count=len(frames),issue=incident or any(x['guard'] for x in frames),inputs=digest(frames))
    return source,frames

