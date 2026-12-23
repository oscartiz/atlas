"""Audit the live quote observer across the first funding boundary, offline by default."""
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
from decimal import Decimal
import json
import sqlite3
import sys

import first_hour
import touch_delay as experiment
from history import EVIDENCE, canonical, digest, load, save
from touch_feed import ARCHIVE, require

DATA = EVIDENCE / 'touch-hour.json.gz'
REPORT = EVIDENCE / 'touch-hour.json'


def capture():
    """Preserve the first complete batch using an account marked in the new hour."""
    require(not DATA.exists() and not REPORT.exists(), 'existing hour')
    prior = load(experiment.DATA)['rows'][-1]
    rows = experiment.tape.tail(ARCHIVE, 18000)
    start = next(i for i, row in enumerate(rows) if row['hash'] == prior['hash'])
    end = next(i for i, row in enumerate(rows) if i > start and
               (row['payload']['base'] or {}).get('through', 0) >= experiment.END)
    return rows[start + 1:end + 1]


def verify(extra):
    before = experiment.run()
    after = first_hour.run()
    earlier = load(experiment.DATA)
    extension = load(first_hour.DATA)['extension']
    ledger = earlier['paper']['ledger']
    newer = [r for r in extension['ledger'] if r[0] > ledger[-1][0]]
    require(newer[0][6] == before['ledger'] and newer[-1][-1] == after['head'],
            'noncontiguous paper history')
    tables = dict(ledger=ledger + newer, checkpoint=extension['checkpoint'],
                  curve=earlier['paper']['curve'] + [r for r in extension['curve']
                         if r[0] > earlier['paper']['curve'][-1][0]])
    view = experiment.analysis.inspect([earlier['rows'][-1], *extra])
    old, new = (view['accounts'][str(k)] for k in (ledger[-1][0], newer[-1][0]))
    with closing(sqlite3.connect(':memory:')) as db:
        for name, schema in experiment.link.SCHEMA.items():
            db.execute(f'CREATE TABLE {name}({schema})')
            fields = ','.join('?' for _ in schema.split(','))
            db.executemany(f'INSERT INTO {name} VALUES({fields})', tables[name])
        db.commit()
        db.execute('PRAGMA query_only=ON')
        require(experiment.link.journal.verify(db)['hash'] ==
                experiment.link.link(db, view['accounts'])['head'] == after['head'],
                'different paper checkpoints')
    hour = experiment.END
    require(old['through'] < hour <= new['through'] and
            old['account']['pos'] == new['account']['pos'] and not view['interruptions'] and
            len(view['accounts']) == 2, 'different session or inventory')
    charges = [json.loads(r[5]) for r in newer if r[2] == 'funding']
    require(sorted(x['coin'] for x in charges) == ['BTC', 'ETH'] and
            all(x['h'] == hour and x['qty'] == old['account']['pos'][x['coin']]['qty']
                for x in charges), 'wrong funding')
    change = sum(Decimal(str(x['usd'])) for x in charges)
    for key in ('funding', 'cash'):
        experiment.link.close(Decimal(str(new['account'][key])) -
                              Decimal(str(old['account'][key])), change)
    points = view['points']
    pre = [p for p in points if p['t'] < hour]
    start = extra[-1]['payload']['start']
    waiting = [p for p in points if hour <= p['t'] < start]
    resumed = [p for p in points if p['t'] >= start]
    require(pre and waiting and resumed and new['through'] <= start and
            all(p['seq'] == old['seq'] for p in pre) and
            all(p['metrics'] is None and p['seq'] is None for p in waiting) and
            all(p['seq'] == new['seq'] and min(p['times']) >= new['through'] for p in resumed),
            'stale valuation or incomplete resumption')
    return dict(archive=digest(extra), prior=before['ledger'], head=after['head'], hour=hour,
                funding=charges, net_funding_usd=str(change), last=pre[-1]['t'],
                withheld=len(waiting), posted=new['through'], resumed=resumed[0]['t'],
                resumed_pairs=len(resumed), orders_sent=0, paper_hours=0, approved_for_trading=False)


def run(new=False):
    extra = capture() if new else load(DATA)
    record = verify(extra)
    if new:
        save(DATA, extra)
        with REPORT.open('x') as file:
            file.write(canonical(record))
    else:
        require(canonical(record) == REPORT.read_text(), 'different hourly recovery')
    print('Withheld', record['withheld'], 'valuations. Recovered',
          record['resumed'] - record['hour'], 'ms after the funding boundary.')


if __name__ == '__main__':
    if sys.argv[1:] not in ([], ['capture']):
        raise SystemExit('usage: python3 research/touch/touch_hour.py [capture]')
    run(len(sys.argv) > 1)
