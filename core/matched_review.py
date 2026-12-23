"""Read-only cross-check for the registered BTC/ETH forward trial.

Only a completed decision, execution and accounting replay can publish scores.
The scorer and the paper policy remain frozen. This module never routes orders.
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
from contextlib import closing
import json
import os
import sqlite3
from tempfile import NamedTemporaryFile

import book_tape
import cohort
import continuity
import decision_audit
import decision_review
from history import DAY, ROOT, STATE, canonical, digest, load, now, write
import journal
from matched_evidence import reconstruct, require
import matched_math
import uptime


PROTOCOL = '66600f105136f826b9f22f5f1293e441cec24dbde89c272403be4bfe2b1253c0'
TRIAL = 1797788760975
RESULT = 'matched-review.json'
ERROR = 'matched-review-error.json'
RAW = 'matched.json'
# Restarting the server requires a fresh replay before it may show a pass.
_replayed = {}


def registration():
    p = cohort.protocol()
    require(p['id'] == PROTOCOL and p['code'] == cohort.fingerprint(), 'Forward registration changed')
    return p


def version():
    files = ('matched_review.py', 'matched_evidence.py', 'matched_math.py', 'uptime.py')
    return digest([decision_review.version(), {f: (ROOT / f).read_text() for f in files}])


def boundary(p, t):
    return min(t - t % DAY, p['end'])


def windows(p, end):
    return sorted({x for x in (p['interim'], p['end'], end) if x <= end})


def fixed(p, end):
    return end in (p['interim'], p['end'])


def pointers(db, end):
    # A control can follow the final mark but precede its UTC cutoff.
    # A later insertion dated inside the window must invalidate this link.
    def last(kind):
        row = db.execute('SELECT id,hash FROM ledger WHERE kind=? AND t<? ORDER BY id DESC LIMIT 1',
                         (kind, end)).fetchone()
        require(row, 'Missing comparison history')
        return list(row)
    anchor = last('mark')
    commit = last('commit')
    crossing = db.execute("SELECT id,t,hash FROM ledger WHERE kind='mark' AND id>? ORDER BY id LIMIT 1",
                          (anchor[0],)).fetchone()
    require(crossing and crossing[1] >= end and anchor[0] < commit[0] < crossing[0],
            'Waiting for a committed observation across midnight')
    return dict(anchor=anchor, commit=commit, crossing=list(crossing))


def daily(db, directory, state, t, end):
    receipt = uptime.cached(directory, db, state, t)
    require(state['started'] == TRIAL, 'Different paper trial')
    require(receipt and receipt['ok'] is True and receipt['t'] // DAY == t // DAY,
            'Waiting for a successful UTC execution audit')
    require(receipt['uptime']['last_ok'] >= end, 'Waiting for the first post-midnight audit')
    incident = directory/decision_review.ERROR
    stamp = None
    if incident.exists():
        stamp = json.loads(incident.read_text())['t']
        resolved = decision_review.read(db, directory, state)
        require(stamp < resolved['checked'], 'Decision replay needs attention')
    return receipt['head'], stamp


def needs_boundary(db, directory, t):
    """Handle a backup that started just before midnight and finished just after."""
    p = registration()
    if t < p['start']:
        return False
    state = journal.read(db)
    receipt = uptime.cached(directory, db, state, t)
    return bool(receipt and receipt['ok'] and
                receipt['uptime']['last_ok'] < boundary(p, t) <= state['last_ok'])


def replay(db, directory, p, end):
    """Validate one SQLite snapshot against captured two-sided books and rolling bars."""
    state = journal.read(db)
    require(state['started'] == TRIAL, 'Different paper trial')
    cuts = windows(p, end) if end >= p['start'] else []
    first = db.execute("SELECT t FROM ledger WHERE kind='mark' AND t<? ORDER BY id DESC LIMIT 1",
                       (p['start'],)).fetchone()
    require(first, 'Waiting for a baseline')
    sources = {k: dict(books=0, source='0' * 64) for k in cuts}

    def quotes():
        for stamp, anchor, snap in book_tape.rows(directory, db, allow_gaps=True):
            if first[0] <= stamp < end:
                tag = digest([stamp, anchor, snap])
                for cutoff, item in sources.items():
                    if stamp < cutoff:
                        item['books'] += 1
                        item['source'] = digest([item['source'], tag])
            yield stamp, anchor, snap

    report = decision_audit.replay(db, load(directory/'rolling.gz'), quotes())
    require(report['head'] == journal.head(db) and report['through'] == state['last_ok']
            and report['policy'] == p['code'] and report['started'] == TRIAL,
            'Decision replay belongs to a different ledger')
    if not cuts:
        require(report['last_book'] == report['through'] and report['book_count'] > 0,
                'Current order book unavailable')
    return report, {k: evaluate(db, p, k, sources[k]) for k in cuts}


def evaluate(db, p, end, source):
    links = pointers(db, end)
    raw = cohort.checkpoint(db, p, end)
    require(raw['anchor'] == links['anchor'] and raw['approved_for_trading'] is False,
            'Scorer used a different ledger')
    audit = dict(protocol=p['id'], trial=TRIAL, version=version(), cutoff=end, **links, **source,
                 score=raw['checksum'], verified=False, approved_for_trading=False)
    if raw['errors']:
        require(raw['phase'] == 'invalid' and not raw['rows'], 'Invalid score includes results')
    else:
        evidence, summary = reconstruct(db, p, end)
        counts = (matched_math.verify(p, raw, evidence) if end > p['start']
                  else dict(accounts=len(evidence), bounds=0, max_error=0.))
        audit.update(**summary, **counts, verified=source['books'] == summary['marks'])
        if not audit['verified']:
            audit['reason'] = 'Missing two-sided order book during the comparison'
    return raw, dict(audit, checksum=digest(audit))


def freeze(path, obj):
    """Publish a complete first record. Never replace an existing checkpoint."""
    data = canonical(obj).encode()
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = tmp.name
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        try:
            os.link(temp, path)
        except FileExistsError:
            require(path.read_bytes() == data, 'Fixed review differs from replay')
    finally:
        os.unlink(temp)


def fixed_paths(directory, p, end):
    days = (end - p['start']) // DAY
    return directory/f'review-{days}.json', directory/f'review-{days}-audit.json'


def issue(directory, p, end, records):
    """All requested retrospective windows have already passed the same input replay."""
    links = {}
    for cut in windows(p, end):
        if fixed(p, cut):
            pair = records[cut]
            for path, obj in zip(fixed_paths(directory, p, cut), pair, strict=True):
                freeze(path, obj)
                links[path.name] = digest(obj)
    raw, audit = records[end]
    envelope = dict(audit=audit, fixed=links)
    write(directory/RAW, canonical(raw).encode())
    write(directory/RESULT, canonical(dict(envelope, checksum=digest(envelope))).encode())
    return digest(envelope)


def checked(path):
    row = json.loads(path.read_text())
    require(row.get('checksum') == digest({k: v for k, v in row.items() if k != 'checksum'}),
            'Changed ' + path.name)
    return row


def read(db, directory, p, end, *, context):
    seal = checked(directory/RESULT)
    audit = seal['audit']
    raw = checked(directory/RAW)
    core = {k: v for k, v in audit.items() if k != 'checksum'}
    require(digest(core) == audit['checksum'] and audit['trial'] == TRIAL
            and audit['protocol'] == p['id'] == raw['id'] and audit['version'] == version()
            and audit['cutoff'] == raw['asof'] == end and audit['score'] == raw['checksum']
            and raw['approved_for_trading'] is audit['approved_for_trading'] is False,
            'Review missing or outdated for this UTC day')
    ptr = pointers(db, end)
    require(raw['anchor'] == ptr['anchor'] and all(audit[k] == v for k, v in ptr.items()),
            'Different comparison window')
    links = {}
    for cut in windows(p, end):
        if fixed(p, cut):
            for path, obj in zip(fixed_paths(directory, p, cut), (raw, audit), strict=True):
                saved = checked(path)
                if cut == end:
                    require(saved == obj, 'Fixed review changed')
                links[path.name] = digest(saved)
    require(links == seal['fixed'], 'Earlier comparison changed')
    if context is not None:
        require(_replayed.get(directory) == (seal['checksum'], context), 'Waiting for independent replay')
    return raw, audit, seal['checksum']


def presentation(raw, audit):
    # Never mutate the registered scorer's result. Apply any data-quality veto
    # to a separate view, preserving the on-disk comparison for exact replay.
    result = dict(raw, audit=audit, rows=[], errors=list(raw['errors']))
    if not audit['verified']:
        result['phase'] = 'invalid'
        if audit.get('reason'):
            result['errors'].append(audit['reason'])
        return result
    holds = audit['holds']
    control = any(row['name'] in holds and row['role'] == 'benchmark' for row in raw['rows'])
    for original in raw['rows']:
        row = dict(original, failures=list(original['failures']))
        reasons = list(holds.get(row['name'], []))
        if control and row['role'] == 'model':
            reasons.append('Control interrupted')
        if reasons:
            row['eligible'] = False
            row['failures'].extend(x for x in reasons if x not in row['failures'])
        result['rows'].append(row)
    return result


def display(db, directory, t):
    p = registration()
    if t < p['start']:
        return cohort.measure(db, p, t)
    end = boundary(p, t)
    try:
        context = daily(db, directory, journal.read(db), t, end)
        require(not (directory/ERROR).exists(), 'Independent review needs attention')
        raw, audit, _ = read(db, directory, p, end, context=context)
        return presentation(raw, audit)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, sqlite3.Error) as exc:
        return dict(id=p['id'], start=p['start'], interim=p['interim'], end=p['end'], horizon=90,
                    elapsed=(end - p['start']) // DAY, asof=t, days=0, phase='pending', rows=[],
                    pending=str(exc) if isinstance(exc, ValueError) else 'Waiting for verified evidence',
                    errors=[], approved_for_trading=False)


def trouble(directory, exc):
    _replayed.pop(directory, None)
    print('Matched verification failed', type(exc).__name__, str(exc)[:140], flush=True)
    write(directory/ERROR, canonical(dict(t=now(), error=type(exc).__name__)).encode())


def advance(directory):
    """Called by the managed background worker, never by the order loop."""
    t = now()
    p = registration()
    if t < p['start']:
        return
    end = boundary(p, t)
    failure = directory/ERROR
    if failure.exists() and 0 <= t - int(failure.stat().st_mtime * 1000) < 300_000:
        return
    with closing(continuity.existing(directory/'paper.sqlite3')) as src:
        with src:
            src.execute('BEGIN')
            context = daily(src, directory, journal.read(src), t, end)
            if not failure.exists() and directory in _replayed:
                try:
                    read(src, directory, p, end, context=context)
                    return
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    _replayed.pop(directory, None)
    with closing(continuity.existing(directory/'daily.sqlite3')) as db:
        require(journal.head(db) == context[0], 'Backup and execution audit disagree')
        _, records = replay(db, directory, p, end)
    _replayed[directory] = (issue(directory, p, end, records), context)
    failure.unlink(missing_ok=True)


def verify(directory=STATE):
    """Recompute all reached checkpoints without updating a review or the live ledger."""
    t = now()
    p = registration()
    end = boundary(p, t)
    with closing(continuity.existing(directory/'paper.sqlite3')) as src, closing(sqlite3.connect('')) as db:
        src.backup(db, pages=256, sleep=.05)
        db.execute('PRAGMA query_only=ON')
        report, records = replay(db, directory, p, end)
        result = dict(trial=TRIAL, protocol=p['id'], through=report['through'], head=report['head'],
                      marks=report['marks'], books=report['book_count'], gaps=report['book_gaps'],
                      fills=report['fills'], approved_for_trading=False)
        if t < p['start']:
            return dict(result, phase='scheduled', start=p['start'])
        context = daily(db, directory, journal.read(db), t, end)
        require(not (directory/ERROR).exists(), 'Independent review needs attention')
        raw, audit, tag = read(db, directory, p, end, context=None)
        require((raw, audit) == records[end], 'Daily review differs from reconstruction')
        for cut, pair in records.items():
            if fixed(p, cut):
                for path, obj in zip(fixed_paths(directory, p, cut), pair, strict=True):
                    require(checked(path) == obj, 'Fixed review differs from reconstruction')
        _replayed[directory] = (tag, context)
        return dict(result, review=presentation(raw, audit))


if __name__ == '__main__':
    print(json.dumps(verify(), indent=2, allow_nan=False))
