"""Read-only paper observer. Both files belong to the observer, never to trading."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import closing,contextmanager
import json
from math import isfinite
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from history import COINS,canonical,digest
import journal

FOLDER='book-tape'
DATA='books.sqlite3'
RECEIPT='receipt.sqlite3'
TIMEOUT=.035
ZERO='0'*64
MARK="SELECT id,t,kind,coin,message,body,prev,hash FROM ledger WHERE kind='mark'"
FIELDS={'t','mark','oracle','oi','volume','funding','decimals','bids','asks'}


def require(ok,reason):
    if not ok:
        raise ValueError(reason)


def _mark(row):
    require(row is not None,'missing paper mark')
    i,t,k,c,msg,raw,prev,h=row
    require(k=='mark' and h==digest([prev,t,k,c,msg,raw]),'damaged paper mark')
    body=json.loads(raw)
    return i,t,h,body.get('policy'),body['markets']


def _latest(db):
    state=journal.read(db)
    latest=_mark(db.execute(MARK+' ORDER BY id DESC LIMIT 1').fetchone())
    require(latest[1]==state['last_ok'] and type(state['started']) is int
            and state['started']<=latest[1],'paper observation and checkpoint differ')
    return state['started'],latest


def _validate(snapshot,mark):
    _,t,_,_,markets=mark
    require(type(snapshot) is dict and set(snapshot)==set(COINS),'incorrect tape markets')
    for c in COINS:
        x=snapshot[c]
        require(type(x) is dict and x.keys()==FIELDS and type(x['t']) is int
                and -2000<=t-x['t']<=30_000 and type(x['decimals']) is int
                and 0<=x['decimals']<=6,'invalid book fields or clock')
        m=markets[c]
        require(all(type(x[k]) in (float,int) and isfinite(x[k]) and x[k]==m[k]
                    for k in ('mark','oracle','oi','volume','funding')),'book context differs')
        totals=[]
        for side,sign in [('bids',-1),('asks',1)]:
            levels=x[side]
            require(type(levels) is list and levels,'missing book side')
            last=None
            for pair in levels:
                require(type(pair) is list and len(pair)==2 and
                        all(type(v) in (float,int) and isfinite(v) and v>0 for v in pair),
                        'invalid price or depth')
                require(last is None or sign*(pair[0]-last)>0,'unordered book')
                last=pair[0]
            totals.append(sum(p*q for p,q in levels[:5]))
        bid,ask=x['bids'][0][0],x['asks'][0][0]
        mid=(bid+ask)/2
        require(bid<ask and mid==m['mid'] and 1e4*(ask-bid)/mid==m['spread_bps']
                and (totals[0]-totals[1])/sum(totals)==m['imbalance'],'book differs from mark')


@contextmanager
def _pair(root,mode):
    require(root.is_dir() and not root.is_symlink(),'missing or redirected book archive')
    paths=(root/DATA,root/RECEIPT)
    if mode!='rwc':
        for p in paths:
            require(not p.is_symlink() and p.is_file() and p.stat().st_nlink==1
                    and p.stat().st_size>0,'missing or replaced book archive file')
    uri,receipt=(p.absolute().as_uri()+'?mode='+mode for p in paths)
    with closing(sqlite3.connect(uri,uri=True,timeout=TIMEOUT)) as tape:
        tape.execute('ATTACH DATABASE ? AS receipt',(receipt,))
        if mode=='ro':
            tape.execute('PRAGMA query_only=ON')
        else:
            for name in ('main','receipt'):
                require(tape.execute(f'PRAGMA {name}.journal_mode').fetchone()[0]=='delete',
                        'book archive requires rollback journals')
                tape.execute(f'PRAGMA {name}.synchronous=FULL')
        yield tape


def _check(row):
    seq,start,i,t,h,policy,raw,prev,checksum=row
    require(type(seq) is int and seq>0 and type(i) is int and i>0 and
            type(t) is type(start) is int and start<=t and checksum==digest(row[:-1]),
            'invalid book record')


def _pin(row):
    return [*row[:5],row[-1]]


def _bounds(tape):
    """Inspect both anchors in a single SQLite snapshot. No history scan on writes."""
    anchor=tape.execute('SELECT body,checksum FROM receipt.bounds WHERE id=1').fetchone()
    require(anchor and digest(anchor[0])==anchor[1],'missing or invalid book receipt')
    first=tape.execute('SELECT * FROM books ORDER BY seq LIMIT 1').fetchone()
    last=tape.execute('SELECT * FROM books ORDER BY seq DESC LIMIT 1').fetchone()
    require(first and last and anchor[0]==canonical([_pin(first),_pin(last)]),
            'book archive rolled back or incomplete')
    _check(first)
    _check(last)
    require(first[0]==1 and first[-2]==ZERO and first[1]==last[1],'invalid book enrollment')
    return first,last


def _save(tape,db,start,mark,raw,new):
    i,t,h,policy,_=mark
    with tape:
        tape.execute('BEGIN IMMEDIATE')
        if new:
            tape.execute("""CREATE TABLE books(seq INTEGER PRIMARY KEY, started INTEGER,
                          mark_id INTEGER UNIQUE,t INTEGER UNIQUE,mark_hash TEXT,policy TEXT,
                          snapshot TEXT,prev TEXT,checksum TEXT)""")
            tape.execute("""CREATE TABLE receipt.bounds(
                          id INTEGER PRIMARY KEY CHECK(id=1),body TEXT,checksum TEXT)""")
            seq,previous=1,ZERO
        else:
            first,last=_bounds(tape)
            require(start==last[1] and i>=last[2] and t>=last[3],'paper trial changed or rolled back')
            if i==last[2]:
                require((t,h,policy,raw)==last[3:7],'conflicting book capture')
                return False
            require(t>last[3] and _mark(db.execute(MARK+' AND id=?',(last[2],)).fetchone())[:4]
                    ==last[2:6],'previous book belongs to another ledger')
            seq,previous=last[0]+1,last[-1]
        data=(seq,start,i,t,h,policy,raw,previous)
        row=(*data,digest(data))
        tape.execute('INSERT INTO books VALUES(?,?,?,?,?,?,?,?,?)',row)
        receipt=canonical([_pin(row if new else first),_pin(row)])
        tape.execute('INSERT OR REPLACE INTO receipt.bounds VALUES(1,?,?)',(receipt,digest(receipt)))
    return True


def append(directory,db,snapshot):
    """Observe only a committed paper mark. A retry must contain the exact same book."""
    require(not db.in_transaction,'paper transaction still in progress')
    start,mark=_latest(db)
    _validate(snapshot,mark)
    raw=canonical(snapshot)
    root=Path(directory)/FOLDER
    if root.exists() or root.is_symlink():
        with _pair(root,'rw') as tape:
            return _save(tape,db,start,mark,raw,False)
    # Do not expose a half-initialized archive. Both files are on the same volume.
    with TemporaryDirectory(dir=directory) as scratch:
        staging=Path(scratch)/FOLDER
        staging.mkdir(mode=0o700)
        with _pair(staging,'rwc') as tape:
            _save(tape,db,start,mark,raw,True)
        os.rename(staging,root)
    return True


def rows(directory,db,*,allow_gaps=False):
    """Yield (mark time, mark hash, book) through the caller's paper checkpoint.

    Consume to exhaustion for a complete check. Missing primary marks are only
    tolerated on request. Missing or altered *committed captures* always fail.
    """
    start,latest=_latest(db)
    with _pair(Path(directory)/FOLDER,'ro') as tape:
        with tape:
            tape.execute('BEGIN')
            first,last=_bounds(tape)
        require(start==first[1],'book and paper trials differ')
        marks=iter(db.execute(MARK+' AND id>=? AND id<=? ORDER BY id',(first[2],latest[0])))
        item=next(marks,None)
        seq,prev,old_id,old_t=0,ZERO,0,0
        # Small read pages release tape locks before the caller does expensive work.
        while seq<last[0]:
            page=tape.execute('SELECT * FROM books WHERE seq>? AND seq<=? ORDER BY seq LIMIT 64',
                              (seq,last[0])).fetchall()
            require(page,'truncated book history')
            for row in page:
                _check(row)
                n,trial,i,t,h,policy,raw,parent,checksum=row
                require(n==seq+1 and trial==start and i>old_id and t>old_t and parent==prev,
                        'broken book history')
                seq,prev,old_id,old_t=n,checksum,i,t
                if i>latest[0]:
                    require(t>latest[1],'paper prefix and book clock differ')
                    continue
                while item is not None and item[0]<i:
                    require(allow_gaps,f'missing book for mark {item[0]} at {item[1]}')
                    item=next(marks,None)
                mark=_mark(item)
                require(mark[:4]==(i,t,h,policy),'book and paper mark differ')
                snapshot=json.loads(raw)
                _validate(snapshot,mark)
                item=next(marks,None)
                yield t,h,snapshot
        require(prev==last[-1],'book history changed during replay')
        if item is not None and not allow_gaps:
            raise ValueError(f'missing book for mark {item[0]} at {item[1]}')
