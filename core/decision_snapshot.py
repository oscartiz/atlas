"""Rebuild the saved decision replay from immutable ledger increments and two-sided books."""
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
import sqlite3

from history import EVIDENCE,HOUR,canonical,digest,load
import decision_audit as audit
import decision_review as view
import journal
from paper_audit import check
import position_replay as anchor
import position_report
import uptime


DATA=EVIDENCE/'decision-events.json.gz'
BARS=EVIDENCE/'decision-bars.json.gz'
REPORT=EVIDENCE/'decision-proof.json'


def replay(delta):
    receipt=anchor.run()
    prior=receipt['uptime']
    check(delta['prior']==prior['head'] and delta['t']>=prior['t']
          and delta['rows']['ledger'][0][0]==prior['tip']+1,'wrong decision snapshot')
    data=load()
    extra=load(BARS)
    check(set(data)==set(extra) and digest(extra)==delta['bars'],'wrong additional candles')
    for coin,bars in data.items():
        bars.extend(extra[coin])
    with closing(sqlite3.connect(':memory:')) as db:
        anchor.base.apply(db,'primary',load(anchor.sample.DATA),True)
        for path in (anchor.base.DATA,anchor.previous.DATA,anchor.DATA):
            anchor.base.apply(db,'primary',load(path)['rows'],False)
        check(journal.head(db)==prior['head'],'unmatched earlier statement')
        anchor.base.apply(db,'primary',delta['rows'],False)
        db.execute('PRAGMA query_only=ON')
        state=journal.read(db)
        p=audit.replay(db,data,delta['books'])
        positions=position_report.report(db,state)
        clock=uptime.assess(db,delta['t'])
        check(p['head']==positions['head']==clock['head'] and p['through']==clock['last_ok']
              and p['last_book']==p['through'] and not p['book_gaps']
              and p['book_count']==len(delta['books'])>0,'incomplete decision statement')
        check(len(data['BTC'])==len(load()['BTC'])+1 and p['daily'][-1]['source']==digest(data),
              'unexpected decision inputs')
        return dict(approved_for_trading=False,history=digest(delta),bars=digest(extra),prior=prior['head'],
                    version=view.version(),report=p,view=view.summary(p,state['model']),
                    positions=positions,uptime=clock,credited_hours=clock['credited_ms']/HOUR)


def run():
    out=replay(load(DATA))
    check(canonical(out)==canonical(json.loads(REPORT.read_text())),'recorded decision replay changed')
    print('Reproduced',out['report']['marks'],'marks,',out['report']['counts']['decisions'],
          'logged decisions and',out['report']['fills'],'fills')
    return out


if __name__=='__main__':
    run()
