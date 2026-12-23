"""Incremental, prefix-checked recovery databases. No network or exchange actions."""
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
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from history import APP,canonical,digest,now
import journal

LOCATIONS={'primary':('state','paper.sqlite3','ledger'),'hedge':('hedge-state','lab.sqlite3','history')}
RECOVERY=APP/'recovery'


def paths(kind):
    folder,filename,_=LOCATIONS[kind]
    return APP/folder/filename,RECOVERY/filename


def require(condition,message):
    if not condition:
        raise ValueError(message)


def existing(path,*,write=False,timeout=4):
    """mode=rw refuses to initialize a missing ledger, even after a path race."""
    path=Path(path)
    require(not path.is_symlink() and path.is_file() and path.stat().st_size>0,'Missing or empty ledger')
    return sqlite3.connect(path.absolute().as_uri()+('?mode=rw' if write else '?mode=ro'),
                           uri=True,timeout=timeout)


def _last(db,kind):
    table=LOCATIONS[kind][2]
    tip=db.execute('SELECT id,hash FROM '+table+' ORDER BY id DESC LIMIT 1').fetchone()
    require(tip and tip[0]>0,'Empty event history')
    if kind=='primary':
        s=journal.read(db)
        latest=db.execute('SELECT t,covered FROM curve ORDER BY t DESC LIMIT 1').fetchone()
        require(latest==(s['last_ok'],s['covered']),'Checkpoint and curve differ')
    else:
        rows=db.execute('SELECT payload,state,hash FROM history ORDER BY id DESC LIMIT 2').fetchall()
        prev=rows[1][2] if len(rows)>1 else '0'*64
        raw,state,h=rows[0]
        require(digest([prev,raw,state])==h,'Invalid hedge checkpoint')
        # First event time is immutable even if a process dies after its very
        # first spot fill, before a complete observation can set "started".
        first=db.execute('SELECT payload FROM history ORDER BY id LIMIT 1').fetchone()
        s={'started':json.loads(first[0])['t']}
    require(type(s['started']) is int,'Uninitialized paper account')
    return dict(kind=kind,id=tip[0],hash=tip[1],started=s['started'])


def _record(db,tip):
    row=dict(tip,saved=now())
    db.execute('INSERT OR REPLACE INTO recovery_receipt VALUES(1,?,?)',(canonical(row),digest(row)))
    return row


def _receipt(db,kind):
    stored=db.execute('SELECT body,checksum FROM recovery_receipt WHERE id=1').fetchone()
    require(stored,'Missing recovery receipt')
    receipt=json.loads(stored[0])
    require(digest(receipt)==stored[1] and type(receipt['saved']) is int,'Invalid recovery receipt')
    expected=_last(db,kind)
    require(dict(expected,saved=receipt['saved'])==receipt,'Recovery tip differs from receipt')
    return receipt


def _compare(source,backup,kind):
    ack=_receipt(backup,kind)
    active=_last(source,kind)
    table=LOCATIONS[kind][2]
    row=source.execute('SELECT hash FROM '+table+' WHERE id=?',(ack['id'],)).fetchone()
    require(active['id']>=ack['id'] and active['started']==ack['started'] and row==(ack['hash'],),
            'History rolled back or belongs to another trial')
    return active,ack


@contextmanager
def _pair(source_path,mirror_path,kind,update):
    require(kind in LOCATIONS,'Invalid ledger type')
    require(not os.path.samefile(source_path,mirror_path),'Source and recovery file must be different')
    with closing(existing(mirror_path,write=update)) as dest,closing(existing(source_path)) as src:
        # Serialize publishers first, then take a coherent read transaction. Two
        # publishers must never copy older state over a more recent operator stop.
        if update:
            dest.execute('PRAGMA synchronous=FULL')
        with dest,src:
            dest.execute('BEGIN IMMEDIATE' if update else 'BEGIN')
            src.execute('BEGIN')
            live,ack=_compare(src,dest,kind)
            yield src,dest,live,ack


def check(source_path,mirror_path,kind):
    with _pair(source_path,mirror_path,kind,False) as (_,__,live,ack):
        return dict(ack,live_id=live['id'],pending=live['id']-ack['id'])


def _copy_primary(src,dest,after,prev):
    rows=src.execute('SELECT id,t,kind,coin,message,body,prev,hash FROM ledger WHERE id>? ORDER BY id',
                     (after,))
    since=dest.execute('SELECT max(t) FROM curve').fetchone()[0]
    curves=iter(src.execute('SELECT t,equity,covered FROM curve WHERE t>? ORDER BY t',(since,)))
    for num,t,k,c,msg,raw,parent,h in rows:
        require(num==after+1 and parent==prev and h==digest([prev,t,k,c,msg,raw]),'Invalid primary suffix')
        if k=='mark':
            mark=json.loads(raw)
            point=t,mark['stats']['equity'],mark['covered']
            require(next(curves,None)==point,'New curve point differs from recorded observation')
            dest.execute('INSERT INTO curve VALUES(?,?,?)',point)
        dest.execute('INSERT INTO ledger VALUES(?,?,?,?,?,?,?,?)',(num,t,k,c,msg,raw,parent,h))
        after,prev=num,h
    require(next(curves,None) is None,'Unexpected curve tail')
    state=src.execute('SELECT state FROM checkpoint WHERE id=1').fetchone()
    dest.execute('UPDATE checkpoint SET state=? WHERE id=1',state)


def _copy_hedge(src,dest,after,prev):
    for num,raw,state,h in src.execute('SELECT id,payload,state,hash FROM history WHERE id>? ORDER BY id',
                                      (after,)):
        require(num==after+1 and digest([prev,raw,state])==h,'Invalid hedge suffix')
        dest.execute('INSERT INTO history VALUES(?,?,?,?)',(num,raw,state,h))
        after,prev=num,h


def sync(source_path,mirror_path,kind):
    """Copy only new committed events and the corresponding checkpoint atomically."""
    with _pair(source_path,mirror_path,kind,True) as (src,dest,live,ack):
        if live['id']==ack['id']:
            return ack
        copy=_copy_primary if kind=='primary' else _copy_hedge
        copy(src,dest,ack['id'],ack['hash'])
        require(live==_last(dest,kind),'Incomplete recovery copy')
        return _record(dest,live)


def verify_db(db,kind):
    require(db.execute('PRAGMA quick_check').fetchall()==[('ok',)],'SQLite integrity check failed')
    tip=_last(db,kind)
    if kind=='primary':
        import paper_audit
        main=journal.verify(db)
        audit=paper_audit.audit(db)
        require(main['hash']==audit['head']==tip['hash'] and main['records']==tip['id'],
                'Independent primary audit mismatch')
        return dict(tip,accounts=audit['accounts'],fills=audit['fills'],funding=audit['funding'],
                    unsettled=audit['pending'])
    import pair_forward
    replay=pair_forward.replay(db)
    require(replay['head']==tip['hash'] and replay['records']==tip['id'],'Hedge replay mismatch')
    state,_=pair_forward.last(db)
    return dict(tip,accounts=len(state['books']),pending_stage=bool(state.get('stage')),
                unsettled=len(state['obligations']))


def _snapshot(source,target):
    with closing(existing(source)) as src,closing(sqlite3.connect(target)) as dst:
        src.backup(dst,pages=256,sleep=.05)
        dst.execute('PRAGMA journal_mode=DELETE')


def seed(source_path,mirror_path,kind):
    """Explicit enrollment only. Never repair or replace an existing recovery database."""
    if mirror_path.exists() or mirror_path.is_symlink():
        raise FileExistsError('Recovery file already exists')
    mirror_path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with TemporaryDirectory(dir=mirror_path.parent) as tmp:
        candidate=Path(tmp)/'snapshot.sqlite3'
        _snapshot(source_path,candidate)
        candidate.chmod(0o600)
        with closing(existing(candidate,write=True)) as db:
            verify_db(db,kind)
            with db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('CREATE TABLE recovery_receipt(id INTEGER PRIMARY KEY CHECK(id=1),body TEXT NOT NULL,checksum TEXT NOT NULL)')
                receipt=_record(db,_last(db,kind))
        check(source_path,candidate,kind)
        os.link(candidate,mirror_path)
        return receipt


def drill(mirror_path,kind):
    """Exercise standalone recovery in an isolated sandbox, never a runtime directory."""
    with TemporaryDirectory() as tmp:
        candidate=Path(tmp)/LOCATIONS[kind][1]
        _snapshot(mirror_path,candidate)
        with closing(existing(candidate,write=True)) as db:
            receipt=_receipt(db,kind)
            report=verify_db(db,kind)
            # Ensure the restored file is writable yet leave its journal unmodified.
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE recovery_probe(ok INTEGER)')
            db.execute('INSERT INTO recovery_probe VALUES(1)')
            db.rollback()
        with closing(existing(candidate)) as db:
            require(_receipt(db,kind)==receipt,'Restore probe changed state')
            require(not db.execute("SELECT 1 FROM sqlite_master WHERE name='recovery_probe'").fetchone(),
                    'Probe did not roll back')
        return dict(report,saved=receipt['saved'])


@contextmanager
def lock(kind,purpose):
    path=paths(kind)[0].parent/(purpose+'.lock')
    with path.open('a') as fd:
        fcntl.flock(fd,fcntl.LOCK_EX)
        yield


def _durable(path,content):
    # Never acknowledge the marker until the payload is stable on disk.
    with TemporaryDirectory(dir=path.parent) as tmp:
        candidate=Path(tmp)/'new'
        with candidate.open('xb') as fd:
            os.fchmod(fd.fileno(),0o600)
            fd.write(content)
            fd.flush()
            os.fsync(fd.fileno())
        os.replace(candidate,path)


def stopped(kind):
    file=paths(kind)[0].parent/'operator-stop'
    return file.exists() and file.read_bytes()!=b'clear'


def set_stop(kind,stop=True):
    require(stop or kind=='primary','Hedge stop cannot be cleared')
    _durable(paths(kind)[0].parent/'operator-stop',b'stop' if stop else b'clear')


def _anchor(source,kind,required=False):
    file=source.parent/'recovery-anchor.json'
    if not file.exists() and not required:
        return
    record=json.loads(file.read_text())
    row=record['row']
    require(row['kind']==kind and digest(row)==record['checksum'],'Bad continuity anchor')
    with closing(existing(source)) as db:
        table=LOCATIONS[kind][2]
        actual=db.execute('SELECT hash FROM '+table+' WHERE id=?',(row['id'],)).fetchone()
        require(actual==(row['hash'],),'Local history behind its saved recovery anchor')
    return row


def publish(kind):
    with lock(kind,'replication'):
        return _publish(kind)


def _publish(kind):
    source,mirror=paths(kind)
    ticket=source.parent/'initial-ledger.json'
    prior=_anchor(source,kind)
    pending=ticket.exists() and ticket.read_bytes()!=b'null'
    if not mirror.exists() and pending and not prior:
        # This exception only exists for a fresh, explicitly provisioned,
        # still-empty installation. Match the inode before the first snapshot.
        stat=source.stat()
        require(json.loads(ticket.read_text())==[kind,stat.st_dev,stat.st_ino],
                'Fresh installation ledger replaced or already enrolled')
        with closing(existing(source)) as db:
            if kind=='primary':
                state=journal.read(db)
            else:
                row=db.execute('SELECT state FROM history ORDER BY id DESC LIMIT 1').fetchone()
                state=json.loads(row[0]) if row else {}
            if (kind=='primary' and not state.get('started')) or not state:
                return None
        try:
            seed(source,mirror,kind)
        except FileExistsError:
            pass  # Concurrent publication must still match the actual prefix.
    ack=sync(source,mirror,kind)
    if ack!=prior:
        _durable(source.parent/'recovery-anchor.json',
                 canonical(dict(row=ack,checksum=digest(ack))).encode())
    if pending:
        _durable(ticket,b'null')
    return ack


def provision(kind):
    """Run only during an explicit fresh installation. No implicit database creation."""
    source,mirror=paths(kind)
    if source.exists() or mirror.exists():
        raise FileExistsError('Trial already exists')
    if kind=='primary':
        with closing(journal.connect(source.parent)):
            pass
    else:
        import pair_forward
        with closing(pair_forward.connect(source.parent)):
            pass
    stat=source.stat()
    with (source.parent/'initial-ledger.json').open('x') as out:
        out.write(canonical([kind,stat.st_dev,stat.st_ino]))


def managed(db,kind):
    file=db.execute('PRAGMA database_list').fetchone()[2]
    return bool(file) and Path(file).resolve()==paths(kind)[0].resolve()


def before_cycle(db,kind):
    """Divergence blocks execution. A copy outage permits verified reductions only."""
    if not managed(db,kind):
        return None
    source,mirror=paths(kind)
    try:
        receipt=publish(kind)
        if receipt:
            row=db.execute('SELECT hash FROM '+LOCATIONS[kind][2]+' WHERE id=?',
                           (receipt['id'],)).fetchone()
            require(row==(receipt['hash'],),'Connection does not match the replicated ledger')
    except (OSError,sqlite3.Error) as exc:
        # A fork must never be mistaken for a transient copy outage.
        ack=_anchor(source,kind,required=True)
        if mirror.exists():
            try:
                check(source,mirror,kind)
            except (OSError,sqlite3.Error):
                pass
        if kind=='primary':
            audit=journal.verify(db)
        else:
            import pair_forward
            audit=pair_forward.replay(db)
        require(audit['records']>=ack['id'],'Active connection predates the recovery anchor')
        require(db.execute('SELECT hash FROM '+LOCATIONS[kind][2]+' WHERE id=?',(ack['id'],)).fetchone()
                ==(ack['hash'],),'Active connection differs from recovery anchor')
        print(kind,'reduction only |',type(exc).__name__,file=sys.stderr,flush=True)
        return 'Recovery copy unavailable'
    return None


def after_commit(db,kind):
    if managed(db,kind):
        try:
            publish(kind)
        except Exception as exc:
            # Never turn a committed fill into a retry or obscure a durable stop.
            # Check the prefix again before the next autonomous observation.
            print(kind,'recovery copy pending',type(exc).__name__,str(exc)[:160],
                  file=sys.stderr,flush=True)
            return False
    return True


def health(t):
    rows={}
    for kind in LOCATIONS:
        try:
            row=check(*paths(kind),kind)
            row['current']=row['pending']==0 and 0<=t-row['saved']<=180000
            rows[kind]=row
        except (ValueError,OSError,sqlite3.Error,TypeError,KeyError,IndexError):
            rows[kind]=dict(current=False,error='Recovery history unavailable or inconsistent')
    return rows


if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1:]==['drill']:
        result={k:drill(paths(k)[1],k) for k in LOCATIONS}
    elif sys.argv[1:]==['status']:
        result=health(now())
    else:
        raise SystemExit('usage: python3 core/continuity.py status | drill')
    print(json.dumps(result,indent=2))
