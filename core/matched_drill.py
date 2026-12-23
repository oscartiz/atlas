"""Offline matched-window rehearsal. All post-enrollment observations are synthetic.

Builds and discards its own ledger, two-sided tape and reports. Does not open the
running trial, access a market, change a policy or accrue operating hours.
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
from argparse import ArgumentParser
from contextlib import closing
import json
from math import cos, sin
from pathlib import Path
from tempfile import TemporaryDirectory

import book_tape
import decision_audit
import discovery
from history import BAR, COINS, DAY, EVIDENCE, HOUR, digest, load, save
import journal
import matched_review as observer
from matched_evidence import require
import paper
import uptime


STEP = 180_000


def rate(hour, asset):
    return round(.000009 * cos(hour / (11 + asset)), 10)


def generate(directory, db, p, end):
    start = p['start']
    bars = load()
    origin = {}
    for c, rows in load(EVIDENCE/'decision-bars.json.gz').items():
        bars[c].extend(rows)
        origin[c] = bars[c][-1]['c']

    def price(c, i, t):
        h = (t - start) / HOUR
        return round(origin[c] * (1 + .007*sin(h/(9+i)) + .002*cos(h/3) + .001*sin(h/1.17+i)), 3)

    policy_day = trial = None
    tick = observer.TRIAL
    while tick <= end:
        day = (tick-BAR)//DAY*DAY
        if day != policy_day:
            policy_day = day
            for i, c in enumerate(COINS):
                while bars[c][-1]['t'] < day:
                    stamp = bars[c][-1]['t']+BAR
                    points = [price(c,i,t) for t in range(stamp, stamp+BAR+1, STEP)]
                    bars[c].append(dict(t=stamp, o=points[0], c=points[-1], l=min(points), h=max(points),
                                        v=7000. + 101 * i + (stamp//BAR)%17,
                                        rates=[rate(stamp//HOUR+j,i) for j in range(1,5)]))
            part, forecasts = decision_audit.locked_models(bars, day)
            feedback = journal.read(db).get('review')
            if not trial or trial['week'] != day - ((day//DAY+3)%7)*DAY:
                trial = discovery.run(part, feedback)
            discovery.attach(forecasts, trial, feedback)
        books, rates = {}, {}
        hour = tick//HOUR*HOUR
        for i, c in enumerate(COINS):
            px = price(c, i, tick)
            half = .5 if c == 'BTC' else .05
            rates[c] = {hour:rate(hour//HOUR, i)}
            books[c] = dict(t=tick, mark=px, oracle=px, oi=100000., volume=1e9,
                            bids=[[px-half, 40.]], asks=[[px+half, 40.]],
                            funding=rate(hour//HOUR, i), decimals=5-i)
        paper.apply(db, tick, forecasts, books, rates, None, 0, trial=trial)
        book_tape.append(directory, db, books)
        if tick % (10*DAY) == start % (10*DAY):
            print('Generated through synthetic day', (tick-start)//DAY, flush=True)
        tick = tick - tick%STEP + STEP
    save(directory/'rolling.gz', bars)


def run(days):
    require(type(days) is int and 1 <= days <= 90, 'Expected 1 to 90 simulated days')
    p = observer.registration()
    end = p['start'] + days*DAY
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        with closing(journal.connect(directory)) as db:
            generate(directory, db, p, end)
        print('Reopening the disposable ledger for independent replay', flush=True)
        with closing(observer.continuity.existing(directory/'paper.sqlite3')) as db:
            operating = uptime.assess(db, end)
            report, records = observer.replay(db, directory, p, end)
            require(report['head'] == operating['head'] and report['book_gaps'] == 0
                    and report['marks'] == report['book_count'], 'Replay incomplete')
            for cut, (raw, audit) in records.items():
                require(audit['verified'] and raw['days'] == (cut-p['start'])//DAY
                        and audit['accounts'] == len(raw['rows']) == 10 and not audit['holds']
                        and audit['books'] == raw['days']*(DAY//STEP)+1
                        and audit['bounds'] == (24 if raw['days'] == 90 else 0),
                        'Synthetic review failed')
                if cut < end:
                    observer.issue(directory, p, cut, {cut:records[cut]})
            tag = observer.issue(directory, p, end, records)
            raw, audit, saved = observer.read(db, directory, p, end, context=None)
            require((raw,audit) == records[end] and tag == saved, 'Incorrect saved report')
            return dict(synthetic=True, days=days, observations=report['marks'], fills=report['fills'],
                        matched_books=audit['books'], daily_models=len(report['daily']),
                        weekly_searches=report['counts']['searches'], accounts=audit['accounts'],
                        bounds=audit['bounds'], max_error=audit['max_error'],
                        fixed_reviews=sorted((k-p['start'])//DAY for k in records if observer.fixed(p,k)),
                        input_digest=digest([report['head'],audit['source']]),
                        paper_hours_earned=0, approved_for_trading=False)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--days', type=int, default=1)
    print(json.dumps(run(parser.parse_args().days), indent=2))

