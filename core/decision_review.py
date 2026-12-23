"""Passive capture of public input books and periodic decision replay. Never sends orders."""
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
from functools import lru_cache
import json
import sqlite3
import sys

import cohort
from history import BAR, COINS, DAY, HOUR, ROOT, canonical, digest, load, now, write
import journal
import model
import paper

RESULT='decision-review.json'
ERROR='decision-review-error.json'
FILES=('decision_audit.py','decision_path.py','decision_review.py','forecast_math.py',
       'paper_audit.py','book_tape.py')
PERIOD=6*HOUR


class Capture:
    """The single writer delegates the original public reads without resampling."""
    def __init__(self):
        self.snapshot=None
        self.source=paper.market

    def __getattr__(self,name):
        return getattr(self.source,name)

    def snapshots(self,coins):
        self.snapshot=self.source.snapshots(coins)
        return self.snapshot

    def step(self,active,db):
        # Only the writer calls Feed.step. Other modules retain the original
        # market object, including the rolling history downloader.
        paper.market=self
        try:
            return active.step(db)
        finally:
            paper.market=self.source

    def save(self,db,directory):
        try:
            import book_tape
            if self.snapshot is None:
                raise ValueError('missing normalized quote')
            book_tape.append(directory,db,self.snapshot)
        except Exception as exc:
            trouble(directory,'capture',exc)


def trouble(directory,stage,exc):
    print('Decision replay',stage,type(exc).__name__,str(exc)[:120],file=sys.stderr,flush=True)
    try:
        write(directory/ERROR,canonical(dict(t=now(),stage=stage,error=type(exc).__name__)).encode())
    except Exception:
        pass


@lru_cache(maxsize=1)
def version():
    return digest({f:(ROOT/f).read_text() for f in FILES})


def summary(report,primary):
    counts=report['counts']
    math=[d['math'] for d in report['daily'] if d['math']]
    legs=[]
    if primary.get('weights'):
        for c in COINS:
            leg=primary['legs'][c]
            terms=[leg['features'][k]*w for k,w in zip(model.EXPERTS,primary['weights'],strict=True)]
            legs.append(dict(coin=c,terms=terms,score=sum(terms),fraction=leg['fraction']))
    return dict(ok=True,through=report['through'],marks=report['marks'],primary=report['primary'],
                model=primary['id'],cutoff=primary['asof'],legs=legs,accounts=report['accounts'],
                counts=counts,fills=report['fills'],first_book=report['first_book'],
                last_book=report['last_book'],book_count=report['book_count'],
                book_gaps=report['book_gaps'],before_capture=report['before_capture'],
                values_checked=sum(x['values_checked'] for x in math),
                max_error=max((x['max_abs_error'] for x in math),default=None))


def check_link(db,state,row):
    p=row['report']
    if not (row['version']==version() and p['policy']==paper.POLICY_ID and
            p['started']==state['started'] and p['through']<=state['last_ok'] and
            p['head']==db.execute("SELECT hash FROM ledger WHERE id=? AND kind='commit'",
                                  (p['tip'],)).fetchone()[0]):
        raise ValueError('unlinked decision audit')


def read(db,directory,state):
    f=directory/RESULT
    row=json.loads(f.read_text())
    tag=row.pop('digest')
    if digest(row)!=tag:
        raise ValueError('decision audit changed')
    check_link(db,state,row)
    return row


def display(db,directory,state,t):
    try:
        row=read(db,directory,state)
        if (directory/ERROR).exists():
            fail=json.loads((directory/ERROR).read_text())
            if fail['t']>=row['checked']:
                return dict(ok=False,stage=fail['stage'])
        view=row['view']
        stale=not 0<=t-view['through']<=PERIOD+600_000 or (state.get('model') or {}).get('id')!=view['model']
        return dict(view,stale=stale)
    except Exception:
        return dict(ok=False,stage='verification')


def advance(directory):
    """One immutable ledger prefix. Keep CPU, full scans and reads off the risk loop."""
    import book_tape
    import continuity
    import decision_audit
    t=now()
    with closing(continuity.existing(directory/'paper.sqlite3')) as source,closing(sqlite3.connect('')) as db:
        with source:
            source.execute('BEGIN')
            state=journal.read(source)
            if not state['last_ok']:
                return
            try:
                prior=read(source,directory,state)
            except FileNotFoundError:
                prior=None
            if prior:
                p=prior['report']
                elapsed=state['last_ok']-p['through']
                retry=(directory/ERROR).exists() and json.loads((directory/ERROR).read_text())['t']>=prior['checked']
                scheduled=0 if p['book_count']<3 else PERIOD
                if not retry and elapsed<scheduled and state['model']['id']==prior['view']['model']:
                    return
            if (directory/ERROR).exists():
                fail=json.loads((directory/ERROR).read_text())
                if fail['stage']=='verification' and 0<=t-fail['t']<300_000:
                    return
        source.backup(db,pages=256,sleep=.05)
        db.execute('PRAGMA query_only=ON')
        snap=journal.read(db)
        records=book_tape.rows(directory,db,allow_gaps=True)
        report=decision_audit.replay(db,load(directory/'rolling.gz'),records)
        if not report['book_count'] or (prior and report['first_book']!=prior['report']['first_book']):
            raise ValueError('two-sided book enrollment changed')
        record=dict(checked=now(),version=version(),report=report,view=summary(report,snap['model']))
        check_link(source,journal.read(source),record)
        write(directory/RESULT,canonical(dict(record,digest=digest(record))).encode())

