"""Bounded, public market data capture for the offline testnet quote study."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
import time

import book_tape
import continuity
import decision_snapshot as base
from history import COINS, STATE, digest, now
import journal
import testnet_public as public


WINDOWS = 12
INTERVAL = 15
DELAYS = (1, 5)


def paper():
    """Read the last committed model, book and position snapshot in one transaction."""
    with closing(continuity.existing(STATE/"paper.sqlite3")) as db:
        db.execute("BEGIN")
        state = journal.read(db)
        tip, head = db.execute("SELECT id,hash FROM ledger ORDER BY id DESC LIMIT 1").fetchone()
        return dict(tip=tip,head=head,state=state,stop=continuity.stopped("primary"),t=now())


def pair(pool):
    jobs = {c:pool.submit(public.read,c) for c in COINS}
    result = {}
    for c, job in jobs.items():
        try:
            result[c] = job.result()
        except Exception as exc:
            result[c] = dict(failure=type(exc).__name__, t=now())
    return result


def observe(progress=None):
    """A fixed sample. Later observations must never select, resize or veto earlier entries."""
    first = public.read()
    samples = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        start = time.monotonic()
        for i in range(WINDOWS):
            time.sleep(max(0,start+i*INTERVAL-time.monotonic()))
            event = dict(index=i, initial=paper(), sizing=pair(pool), quote=pair(pool))
            anchor = time.monotonic()
            event["final"] = paper()
            for delay in DELAYS:
                time.sleep(max(0,anchor+delay-time.monotonic()))
                event[str(delay)] = pair(pool)
            samples.append(event)
            if progress:
                progress(i+1)
    return dict(host=public.HOST, first=first, last=public.read(), samples=samples)


def tail(previous):
    """Extend the earlier decision checkpoint without altering the running ledger."""
    with closing(continuity.existing(STATE/"paper.sqlite3")) as src, \
            closing(sqlite3.connect(":memory:")) as copy:
        src.backup(copy,pages=256,sleep=.05)
        copy.execute("PRAGMA query_only=ON")
        rows = dict(ledger=copy.execute("SELECT * FROM ledger WHERE id>? ORDER BY id",
                                        (previous["tip"],)).fetchall(),
                    curve=copy.execute("SELECT * FROM curve WHERE t>? ORDER BY t",
                                       (previous["last_ok"],)).fetchall(),
                    checkpoint=copy.execute("SELECT * FROM checkpoint").fetchall())
        books = [item for item in book_tape.rows(STATE,copy) if item[0]>previous["last_ok"]]
        return dict(prior=previous["head"],rows=rows,books=books,t=now())


def collect():
    previous = base.run()["uptime"]
    public_data = observe(lambda i:print("Quote windows",i,"of",WINDOWS,flush=True))
    return dict(sample=public_data,paper=tail(previous),digest=digest(public_data))
