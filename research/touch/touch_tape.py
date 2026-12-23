"""Rolling public quote archive, independent of the paper account.

Each transaction advances a linked receipt and drops only an audited prefix.
Hashes detect accidental damage, not replacement of the whole database.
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
from hashlib import sha256
import json
from os.path import samestat
from pathlib import Path
import re
import sqlite3
import zlib

ZERO = '0'*64
EMPTY = (1, ZERO, 0, ZERO)
LIMIT = 16*1024*1024


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _encode(x):
    return json.dumps(x, sort_keys=True, allow_nan=False, separators=(',', ':')).encode()


def _digest(x):
    return sha256(_encode(x)).hexdigest()


def _hex(x):
    return type(x) is str and re.fullmatch('[a-f0-9]{64}', x)


def _stamp(p):
    _require(type(p) is dict and type(p.get('t')) is int and p['t'] > 0, 'invalid quote timestamp')
    return p['t']


def _step(r, prior):
    _require(type(r) is dict and set(r)=={'seq','prev','payload','hash'}, 'invalid quote row')
    n, prev, p = r['seq'], r['prev'], r['payload']
    t = _stamp(p)
    _require(type(n) is int and n>0 and _hex(prev) and (n==1)==(prev==ZERO)
             and r['hash']==_digest([n, prev, p]), 'invalid quote hash')
    if prior is not None:
        _require(n==prior['seq']+1 and prev==prior['hash'] and t>=prior['payload']['t'],
                 'broken quote sequence')


def check(rows):
    """Check an exported contiguous slice. Its first parent may have expired."""
    prior = None
    for row in rows:
        _step(row, prior)
        prior = row
    return True


def _decode(record):
    _require(record is not None, 'missing quote row')
    seq, prev, blob, checksum = record
    _require(type(blob) is bytes, 'missing compressed quote')
    try:
        z = zlib.decompressobj()
        raw = z.decompress(blob, LIMIT+1)
        _require(z.eof and not z.unused_data and len(raw)<=LIMIT, 'invalid compressed quote')
        payload = json.loads(raw)
    except zlib.error as exc:
        raise ValueError('damaged compressed quote') from exc
    return dict(seq=seq, prev=prev, payload=payload, hash=checksum)


def _save(db, bounds):
    db.execute('INSERT OR REPLACE INTO receipt VALUES (1,?,?,?,?,?)', (*bounds, _digest(bounds)))
    return bounds


def _bounds(db):
    receipt = db.execute('SELECT first,base,last,head,checksum FROM receipt WHERE id=1').fetchone()
    _require(receipt and receipt[-1]==_digest(receipt[:-1]), 'damaged quote receipt')
    first, base, last, head = bounds = receipt[:-1]
    _require(type(first) is type(last) is int and _hex(base) and _hex(head)
             and (bounds==EMPTY or 1<=first<=last), 'bad quote bounds')
    lo = db.execute('SELECT seq,prev FROM quotes ORDER BY seq LIMIT 1').fetchone()
    hi = db.execute('SELECT seq,hash FROM quotes ORDER BY seq DESC LIMIT 1').fetchone()
    expected = ((first,base),(last,head)) if last else (None,None)
    _require((lo,hi)==expected, 'quote archive truncated or extended')
    return bounds


def _scan(db, bounds, limit=None):
    first, base, last, head = bounds
    start = first if limit is None else max(first,last-limit+1)
    # Include one earlier record when possible to verify the join to the suffix.
    expected = max(first,start-1)
    prior = None
    for record in db.execute('SELECT * FROM quotes WHERE seq>=? ORDER BY seq', (expected,)):
        row = _decode(record)
        _step(row, prior)
        _require(row['seq']==expected, 'quote gap')
        if expected>=start:
            yield row
        prior = row
        expected += 1
    _require(expected==last+1, 'missing final quote')


def _path(path):
    p = Path(path).absolute()
    _require(not p.is_symlink() and p.is_file() and p.stat().st_nlink==1 and p.stat().st_size>0,
             'missing, redirected or empty quote archive')
    return p


@contextmanager
def _reader(path):
    with closing(sqlite3.connect(_path(path).as_uri()+'?mode=ro', uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        yield db, _bounds(db)


def tail(path, limit=120):
    _require(type(limit) is int and limit>0, 'invalid quote limit')
    with _reader(path) as (db,bounds):
        return list(_scan(db,bounds,limit))


def verify(path):
    """Stream the entire retained interval through a single read snapshot."""
    with _reader(path) as (db,bounds):
        count = sum(1 for _ in _scan(db,bounds))
        return dict(count=count, first=bounds[0] if count else 0, last=bounds[2], head=bounds[3])


def _trim(db, bounds, keep):
    first, base, last, head = bounds
    cut = last-keep
    if cut>=first:
        previous = None
        for record in db.execute('SELECT * FROM quotes WHERE seq<=? ORDER BY seq', (cut+1,)):
            row = _decode(record)
            _step(row, previous)
            previous = row
        _require(previous and previous['seq']==cut+1, 'missing retained quote')
        db.execute('DELETE FROM quotes WHERE seq<=?', (cut,))
        bounds = (cut+1,previous['prev'],last,head)
    return _save(db,bounds)


class Writer:
    def __init__(self, path, keep=18000):
        _require(type(keep) is int and keep>0, 'invalid quote retention')
        self.path, self.keep = Path(path).absolute(), keep
        self.db = None

    def __enter__(self):
        _require(self.db is None, 'quote writer already open')
        if not self.path.exists():
            for suffix in ('-wal','-shm','-journal'):
                sidecar = self.path.with_name(self.path.name+suffix)
                _require(not sidecar.exists() and not sidecar.is_symlink(), 'orphaned quote journal')
        try:
            self.path.touch(mode=0o600, exist_ok=False)
            new = True
        except FileExistsError:
            _path(self.path)
            new = False
        self.identity = self.path.stat()
        db = sqlite3.connect(self.path.as_uri()+'?mode=rw', uri=True)
        try:
            mode = db.execute('PRAGMA journal_mode=WAL' if new else 'PRAGMA journal_mode').fetchone()
            _require(mode==('wal',), 'unexpected quote archive file')
            db.execute('PRAGMA synchronous=FULL')
            db.execute('PRAGMA fullfsync=ON')
            with db:
                db.execute('BEGIN IMMEDIATE')
                self.version = db.execute('PRAGMA data_version').fetchone()
                if new:
                    db.execute('CREATE TABLE quotes(seq INTEGER PRIMARY KEY,prev TEXT,payload BLOB,hash TEXT)')
                    db.execute('CREATE TABLE receipt(id INTEGER PRIMARY KEY CHECK(id=1),first INTEGER,'
                               'base TEXT,last INTEGER,head TEXT,checksum TEXT)')
                    self.bounds = _save(db, EMPTY)
                else:
                    self.bounds = _bounds(db)
                    for _ in _scan(db,self.bounds):
                        pass
                    if self.bounds[2]-self.bounds[0]+1>self.keep:
                        self.bounds = _trim(db,self.bounds,self.keep)
        except BaseException:
            db.close()
            raise
        self.db = db
        return self

    def __exit__(self, *_):
        self.db.close()
        self.db = None

    def _current(self):
        _require(samestat(self.identity,_path(self.path).stat())
                 and self.db.execute('PRAGMA data_version').fetchone()==self.version
                 and _bounds(self.db)==self.bounds,
                 'quote archive changed outside this writer')
        return next(_scan(self.db,self.bounds,1),None)

    def latest(self):
        _require(self.db is not None, 'quote writer not open')
        with self.db:
            self.db.execute('BEGIN')
            return self._current()

    def append(self, payload):
        _require(self.db is not None, 'quote writer not open')
        _stamp(payload)
        data = _encode(payload)
        _require(len(data)<=LIMIT, 'oversized quote segment')
        snapshot = json.loads(data)
        _require(snapshot==payload, 'expected JSON quote data')
        packed = zlib.compress(data, 3)
        with self.db as db:
            db.execute('BEGIN IMMEDIATE')
            prior = self._current()
            first, base, last, head = self.bounds
            seq = last+1
            row = dict(seq=seq,prev=head,payload=snapshot,hash=_digest([seq,head,snapshot]))
            _step(row,prior)
            db.execute('INSERT INTO quotes VALUES (?,?,?,?)', (seq,head,packed,row['hash']))
            bounds = _trim(db,(first,base,seq,row['hash']),self.keep)
        self.bounds = bounds
        return row
