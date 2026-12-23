"""Independent local record of each supervised testnet approval and journal.

Only explicitly authorized controller calls open this index. Both SQLite files
participate in the same rollback-journal transaction, including before dispatch.
"""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import closing, contextmanager
from dataclasses import asdict
import json
import os
import sqlite3

from gateway import GuardError, _require
from history import APP, digest
import owner_budget

ROOT = APP/'testnet-guards'


def watch_path(permit):
    """Bind a watched approval before any order journal or owner session exists."""
    return ROOT.parent/'testnet-watches'/digest(asdict(permit))


class Conflict(GuardError):
    """A journal cannot be trusted as the current copy. No network recovery."""


def require(condition, reason):
    if not condition:
        raise Conflict(reason)


def head(db):
    # One short session, at most a few hundred observations. Include the
    # mutable state as well as events to catch a rollback of only one table.
    tables = {}
    for table in ('identity','owner','rehearsal','intents','events'):
        tables[table] = [tuple(row) for row in db.execute(
            f'SELECT rowid,* FROM main.{table} ORDER BY rowid')]
    return digest(tables)


class Witness:
    def __init__(self, permit, source, target):
        self.key = digest(asdict(permit))
        self.paths = digest([str(source),str(target)])
        self.index = ROOT/(digest(permit.owner)+'.sqlite3')
        self.enrollment = ROOT.parent/'testnet-registrations'/self.index.stem
        self.target = target

    def _check_enrollment(self, *, create=False):
        # Keep first use distinct from replacement even if the original
        # order journal is inaccessible and a different path is supplied.
        mark = self.enrollment
        require(not mark.parent.is_symlink() and not mark.is_symlink(),'redirected owner receipt')
        if not self.index.exists():
            require(not mark.exists(),'missing registered owner index')
            return
        stat = self.index.stat()
        tag = digest([self.index.name,stat.st_ino,getattr(stat,'st_birthtime',0)])
        if create and not mark.exists():
            mark.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with mark.open('x') as fd:
                fd.write(tag)
                fd.flush()
                os.fsync(fd.fileno())
            for path in (mark.parent,self.index.parent,ROOT.parent):
                fd=os.open(path,os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        require(mark.is_file() and mark.read_text()==tag,'owner index removed or replaced')

    def _require_current(self,db,schema):
        """A later reservation closes this journal to all further account writes."""
        require(schema in ('main','witness'),'unknown owner index')
        if db.execute(f"""SELECT 1 FROM {schema}.sqlite_master
                         WHERE type='table' AND name='opening_budget'""").fetchone():
            newer=db.execute(f"""SELECT 1 FROM {schema}.opening_budget
                                WHERE seq>(SELECT seq FROM {schema}.opening_budget WHERE token=?)
                                LIMIT 1""",(self.key,)).fetchone()
            require(not newer,'a newer opening exists, inspect this journal read-only')

    def precheck(self):
        """Refuse a missing journal before SQLite can initialize its replacement."""
        require(not ROOT.is_symlink() and not self.index.is_symlink(),'redirected testnet index')
        self._check_enrollment()
        if not self.index.exists():
            return
        with closing(sqlite3.connect(self.index.as_uri()+'?mode=rw',uri=True,timeout=2)) as db:
            rows = db.execute('SELECT token,paths FROM sessions WHERE token=? OR paths=?',
                              (self.key,self.paths)).fetchall()
            if rows:
                require(rows==[(self.key,self.paths)],'approval or journal path changed')
                self._require_current(db,'main')
                require(self.target.is_file() and self.target.stat().st_size>0,
                        'missing or empty registered journal')
            else:
                require(not db.execute('SELECT 1 FROM sessions WHERE busy=1').fetchone(),
                        'another testnet entry is unresolved')
                owner_budget.history(db,'main',require_clear=True)

    def attach(self, db, *, new=False):
        if new:
            ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
        require(ROOT.is_dir() and not ROOT.is_symlink() and not self.index.is_symlink()
                and (new or self.index.is_file()),'missing or redirected testnet index')
        self._check_enrollment()
        require(self.target.stat().st_dev==ROOT.stat().st_dev,
                'journal and index must share a local volume')
        db.execute('ATTACH DATABASE ? AS witness',(str(self.index),))
        for name in ('main','witness'):
            require(db.execute(f'PRAGMA {name}.journal_mode').fetchone()[0]=='delete',
                    'require rollback journals for the attached transaction')
            db.execute(f'PRAGMA {name}.synchronous=FULL')
        db.execute('PRAGMA fullfsync=ON')
        if new:
            fresh=not db.execute("""SELECT 1 FROM witness.sqlite_master
                                    WHERE type='table' AND name='sessions'""").fetchone()
            if fresh:
                owner_budget.initialize(db)
            db.execute("""CREATE TABLE IF NOT EXISTS witness.sessions(
                token TEXT PRIMARY KEY, paths TEXT NOT NULL UNIQUE, head TEXT NOT NULL,
                busy INTEGER NOT NULL CHECK(busy IN (0,1)))""")
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS witness.one_active ON sessions(busy) WHERE busy=1')
        self._check_enrollment(create=new)
        self.files = tuple(self.identity(p) for p in (self.target,self.index))

    @staticmethod
    def identity(path):
        stat=path.lstat()
        require(path.is_file() and not path.is_symlink() and stat.st_nlink==1,
                'unsafe journal or index path')
        return stat.st_dev,stat.st_ino

    def verify(self, db, *, new=False):
        self._check_enrollment()
        require(self.files==tuple(self.identity(p) for p in (self.target,self.index)),
                'execution storage changed during session')
        row=db.execute('SELECT paths,head FROM witness.sessions WHERE token=?',(self.key,)).fetchone()
        if new:
            require(row is None and not db.execute(
                'SELECT 1 FROM witness.sessions WHERE paths=?',(self.paths,)).fetchone(),
                'approval already registered')
        else:
            require(row and tuple(row)==(self.paths,head(db)),
                    'execution journal changed or rolled back')
            self._require_current(db,'witness')

    @contextmanager
    def write(self, db, *, new=False, opening=False, flat=False):
        _require(not db.in_transaction,'nested testnet transaction')
        with db:
            db.execute('BEGIN IMMEDIATE')
            self.verify(db,new=new)
            if new or opening:
                require(not db.execute('SELECT 1 FROM witness.sessions WHERE busy=1').fetchone(),
                        'another testnet entry is unresolved')
            yield
            if opening:
                owner_budget.reserve(db,self.key)
            if new:
                db.execute('INSERT INTO witness.sessions VALUES(?,?,?,0)',(self.key,self.paths,head(db)))
            else:
                db.execute('UPDATE witness.sessions SET head=?,busy=COALESCE(?,busy) WHERE token=?',
                           (head(db),1 if opening else 0 if flat else None,self.key))

    def busy(self, db):
        self.verify(db)
        return bool(db.execute('SELECT busy FROM witness.sessions WHERE token=?',(self.key,)).fetchone()[0])

    def inspect(self, db):
        """Tie a read-only historical replay to the index on its original host."""
        self._check_enrollment()
        require(not ROOT.is_symlink() and self.index.is_file(),'missing owner index')
        self.identity(self.index)
        self.identity(self.target)
        with closing(sqlite3.connect(self.index.as_uri()+'?mode=ro',uri=True,timeout=2)) as index:
            index.execute('BEGIN')
            row=index.execute('SELECT paths,head,busy FROM sessions WHERE token=?',(self.key,)).fetchone()
            require(row and row[:2]==(self.paths,head(db)),'recorded approval or journal does not match host')
            owner_budget.match(db,index,self.key)
            budget=index.execute('SELECT proof,reconciled_head FROM opening_budget WHERE token=?',
                                 (self.key,)).fetchone()
            clearance=None
            if budget and json.loads(budget[0])['item']['closing_audit']:
                clearance=bool(budget[1]==row[1] and not row[2])
        return dict(matched=True,awaiting_flat_observation=bool(row[2]),closing_audit_committed=clearance)
