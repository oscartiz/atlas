"""BTC/ETH operating-time evidence. Runs against a stable ledger or backup."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import json
import os
from contextlib import closing
from pathlib import Path
import tempfile

import journal
import paper_audit
from history import DAY, HOUR, canonical, digest

WINDOW = 30*DAY
REQUIRED = WINDOW*99//100
FRESH = 180_000
VERSION = 1
DAILY = 'daily-execution.json'
MILESTONE = 'paper-720h.json'


def require(value, message):
    if not value:
        raise ValueError(message)


def overlap(spans, t):
    return sum(max(0, min(b,t)-max(a,t-WINDOW)) for a,b in spans)


class Clock:
    """Use ledger order for incidents, mark timestamps for disjoint intervals."""
    def __init__(self, t):
        self.t = t
        self.first = self.last = None
        self.previous = self.incident = None
        self.worker = self.credit = 0
        self.spans = []
        self.excluded = {}

    def observe(self, rows, audit):
        for t,kind,_,_,mark in rows:
            if kind in ('error','recovery'):
                self.incident = 'feed'
            elif kind=='control':
                self.incident = 'stop'
            if kind!='mark':
                continue
            account = audit.accounts[audit.primary]
            require(type(t) is int and t>0 and type(mark['covered']) is int, 'invalid paper clock')
            reason = None
            if audit.operator or account.halted or audit.primary in mark.get('halted',[]):
                reason = 'stop'
            elif account.daily:
                reason = 'daily_loss'
            elif audit.due:
                reason = 'funding'
            elif mark.get('degraded'):
                reason = 'feed'
            if self.last is None:
                self.first = t
            else:
                length = t-self.last
                require(length>0, 'nonmonotone coverage')
                excluded = 'gap' if length>FRESH else self.previous or reason or self.incident
                if mark['covered']-self.worker!=length:
                    excluded = excluded or 'worker'
                if excluded:
                    self.excluded[excluded] = self.excluded.get(excluded,0)+length
                else:
                    self.credit += length
                    if t>self.t-WINDOW:
                        if self.spans and self.spans[-1][1]==self.last:
                            self.spans[-1][1] = t
                        else:
                            self.spans.append([self.last,t])
            self.last,self.previous,self.worker = t,reason,mark['covered']
            self.incident = None

    def report(self, db, verified, execution):
        state = journal.read(db)
        tip,head = db.execute('SELECT id,hash FROM ledger ORDER BY id DESC LIMIT 1').fetchone()
        require(head==verified['hash']==execution['head'], 'ledger changed during audit')
        require(self.first==state['started'] and self.last==state['last_ok']==execution['t']
                and self.last<=self.t and self.worker==state['covered'] and self.credit<=self.worker
                and sum(self.excluded.values())+self.credit==self.last-self.first,
                'operating clock and checkpoint disagree')
        a = state['a']
        healthy = self.t-self.last<=FRESH and not (
            self.previous or self.incident or state['error'] or state.get('obligations')
            or a['halt'] or a['daily_stop'] or execution['pending']
            or execution['drawdown'] or execution['daily'])
        recent = overlap(self.spans,self.t)
        return dict(version=VERSION,t=self.t,started=self.first,last_ok=self.last,tip=tip,head=head,
                    marks=execution['marks'],worker_ms=self.worker,credited_ms=self.credit,
                    excluded_ms=self.excluded,recent_ms=recent,recent_spans=self.spans,
                    healthy=healthy,eligible=healthy and self.credit>=WINDOW and recent>=REQUIRED)


def replay(db, t, verified):
    clock = Clock(t)
    execution = paper_audit.audit(db,include_risk=True,observer=clock.observe)
    return execution,clock.report(db,verified,execution)


def assess(db, t):
    return replay(db,t,journal.verify(db))[1]


def summary(proof):
    return {k:v for k,v in proof.items() if k!='recent_spans'}


def seal(record):
    return canonical(dict(record,checksum=digest(record))).encode()


def read(path, db, state, t):
    """Check a cached review against this trial. Full replays run off the HTTP path."""
    if not path.exists():
        return None
    row = json.loads(path.read_text())
    checksum = row.pop('checksum')
    require(digest(row)==checksum and row['version']==VERSION and row['t']<=t,
            'invalid audit receipt')
    if not row['ok']:
        return row
    p = row['uptime']
    require(p['version']==VERSION and p['started']==state['started']
            and p['head']==row['head']==row['audit']['head']
            and p['last_ok']==row['audit']['t']<=state['last_ok']
            and p['t']==row['t'] and p['last_ok']<=p['t']
            and type(p['tip']) is int and p['tip']>0
            and db.execute("SELECT hash FROM ledger WHERE kind='commit' AND id=?",
                           (p['tip'],)).fetchone()==(p['head'],),
            'audit belongs to a different history')
    require(0<=p['credited_ms']<=p['worker_ms']<=state['covered']
            and p['credited_ms']+sum(p['excluded_ms'].values())==p['last_ok']-p['started']
            and 0<=p['recent_ms']==overlap(p['recent_spans'],p['t'])<=min(WINDOW,p['credited_ms'])
            and p['eligible']==(p['healthy'] and p['credited_ms']>=WINDOW and p['recent_ms']>=REQUIRED),
            'inconsistent audit totals')
    if path.name==MILESTONE:
        body, = db.execute('SELECT body FROM ledger WHERE id=?',(p['tip'],)).fetchone()
        require(p['eligible'] and digest(row['checkpoint'])==json.loads(body)['state']
                and row['verification']['hash']==p['head']
                and row['report']['mode']=='paper' and row['report']['now']==p['t']
                and row['report']['uptime']['credited_ms']==p['credited_ms']
                and any(g['ok'] and g['name']=='30 paper days' for g in row['report']['gates']),
                'incomplete milestone assessment')
    return row


def cached(directory, db, state, t):
    try:
        return read(directory/DAILY,db,state,t)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError,OverflowError):
        return None


def project(db, state, t, healthy, proof):
    """Only extend an uninterrupted run. Uncertain intervals wait for the next full audit."""
    spans = proof['recent_spans']
    latest = state['last_ok']
    elapsed = latest-proof['last_ok']
    clean = (healthy and proof['healthy'] and elapsed==state['covered']-proof['worker_ms']
             and not db.execute("""SELECT 1 FROM ledger WHERE id>?
                 AND kind IN ('control','gap','error','recovery') LIMIT 1""",
                 (proof['tip'],)).fetchone())
    extra = elapsed if clean else 0
    recent = overlap(spans,t) + (overlap([(proof['last_ok'],latest)],t) if clean else 0)
    return dict(credited_ms=proof['credited_ms'],through=proof['last_ok'],
                projected_ms=proof['credited_ms']+extra,recent_ms=recent,
                excluded_ms=proof['excluded_ms'],clean=clean)


def view(db, state, t, healthy, review=None):
    """The gate needs a passing replay and a current, linked, healthy history."""
    directory = Path(db.execute('PRAGMA database_list').fetchone()[2]).parent
    issuing = review is not None
    row = review if issuing else cached(directory,db,state,t)
    if not row or not row['ok']:
        return dict(passed=False,detail='Execution audit failed' if row else 'Awaiting verified hours')
    p = row['uptime']
    progress = project(db,state,t,healthy,p)
    overdue = t-p['t']>DAY+HOUR
    passed = bool(p['eligible'] and progress['clean'] and not overdue
                  and progress['recent_ms']>=REQUIRED)
    if passed and not issuing:
        try:
            record = read(directory/MILESTONE,db,state,t)
            passed = bool(record and record['ok'] and record['uptime']['eligible']
                          and record['uptime']['tip']<=p['tip'])
        except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError,OverflowError):
            passed = False
    label = f"{p['credited_ms']*100//HOUR/100:.2f} h verified"
    if overdue:
        label += ' · audit overdue'
    elif not progress['clean']:
        label += ' · recheck pending'
    elif p['credited_ms']>=WINDOW:
        label += f" · {progress['recent_ms']*10000//WINDOW/100:.2f}% recent"
    return dict(**progress,passed=passed,detail=label)


def due(db, directory, t):
    """Once per UTC day, plus a recheck when the minimum can actually be met."""
    state = journal.read(db)
    row = cached(directory,db,state,t)
    if not row or row['t']//DAY!=t//DAY:
        return True
    if not row['ok']:
        return t-row['t']>=HOUR
    if not (directory/'daily.sqlite3').exists() or not (directory/'matched.json').exists():
        return True
    if (state['a']['halt'] or state['a']['daily_stop']
            or state.get('obligations') or state['error'] or not 0<=t-state['last_ok']<=FRESH):
        return False
    p = row['uptime']
    if p['tip']==db.execute('SELECT max(id) FROM ledger').fetchone()[0]:
        return False
    progress = project(db,state,t,True,p)
    if not progress['clean']:
        return t-row['t']>=HOUR or not p['healthy']
    gain = state['covered']-p['worker_ms']
    if p['credited_ms']+gain<WINDOW or p['recent_ms']+gain<REQUIRED:
        return False
    if progress['recent_ms']<REQUIRED:
        return False
    return not p['eligible'] or (not (directory/MILESTONE).exists() and t-row['t']>=HOUR)


def publish(directory, row, verified, state, payload, prospective):
    """An atomic, create-only receipt. The ledger already stores the entire event prefix."""
    require(row['ok'] and row['uptime']['eligible'] and verified['hash']==row['head']
            and state['last_ok']==row['uptime']['last_ok']
            and any(g['ok'] and g['name']=='30 paper days' for g in payload['gates']),
            'unqualified paper milestone')
    data = seal(dict(row,verification=verified,checkpoint=state,report=payload,prospective=prospective))
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        file = Path(tmp)/'assessment'
        with file.open('xb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(file,directory/MILESTONE)


def verify_milestone(path, t):
    """Replay exactly the saved prefix through read-only SQLite views, even on a longer trial."""
    import continuity
    with closing(continuity.existing(path)) as db:
        with db:
            db.execute('BEGIN')
            row = read(path.parent/MILESTONE,db,journal.read(db),t)
        require(row and row['ok'] and row['uptime']['eligible'], 'no passing paper milestone')
        p = row['uptime']
        # Only local, connection-scoped temporary objects. The checkpoint digest in
        # the last commit binds the captured state to the historical ledger tip.
        require(type(p['last_ok']) is int, 'invalid last observation')
        db.execute(f"CREATE TEMP VIEW ledger AS SELECT * FROM main.ledger WHERE id<={p['tip']}")
        db.execute(f"CREATE TEMP VIEW curve AS SELECT * FROM main.curve WHERE t<={p['last_ok']}")
        with db:
            db.execute('CREATE TEMP TABLE checkpoint (id INTEGER PRIMARY KEY,state TEXT)')
            db.execute('INSERT INTO temp.checkpoint VALUES (1,?)',(canonical(row['checkpoint']),))
        verified = journal.verify(db)
        audit,proof = replay(db,row['t'],verified)
        require(verified==row['verification'] and audit==row['audit'] and proof==p
                and proof['eligible'], 'milestone replay mismatch')
        return summary(proof)


def live_check(source, clock):
    """Read-only replay on a temporary copy, then include any current external veto."""
    import continuity
    import sqlite3
    with closing(sqlite3.connect('')) as snapshot:
        source.backup(snapshot,pages=256,sleep=.05)
        proof = assess(snapshot,clock())
    result = summary(proof)
    result['ledger_eligible'] = result.pop('eligible')
    result['ledger_healthy'] = result.pop('healthy')
    result['stop_requested'] = continuity.managed(source,'primary') and continuity.stopped('primary')
    result['eligible'] = can_publish(source,dict(ok=True,uptime=proof),clock())
    return result

def can_publish(db, row, t):
    """Reject a stop, failure, rollback or stale capture while the backup was replayed."""
    import continuity
    if not row['ok'] or not row['uptime']['eligible']:
        return False
    p = row['uptime']
    with db:
        db.execute('BEGIN')
        state = journal.read(db)
        if (state['started']!=p['started'] or state['a']['halt'] or state['a']['daily_stop']
                or state['error'] or state.get('obligations') or t<p['t']
                or not 0<=t-state['last_ok']<=FRESH or state['last_ok']<p['last_ok']
                or db.execute('SELECT hash FROM ledger WHERE id=?',(p['tip'],)).fetchone()!=(p['head'],)):
            return False
        current = project(db,state,t,True,p)
        if not current['clean'] or current['recent_ms']<REQUIRED:
            return False
        if continuity.managed(db,'primary'):
            paths = continuity.paths('primary')
            continuity._anchor(paths[0],'primary',required=True)
            mirrored = continuity.check(*paths,'primary')
            if mirrored['pending'] or mirrored['id']<p['tip'] or continuity.stopped('primary'):
                return False
        return True
