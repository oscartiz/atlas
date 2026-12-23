"""Accelerated lifecycle test with no network, accounts, or production storage."""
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
from pathlib import Path
import tempfile
from unittest.mock import patch

import atlas
import history
import journal
import paper
import paper_audit
import uptime
from history import DAY, HOUR
from tests.test_paper import T, book, proposal


def run():
    report = paper.evidence()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        db = journal.connect(root)
        # Surrogate prices hold constant. Alternate direction every day. Add a six-minute gap,
        # discard a transaction, replay it, and reopen the journal each UTC day.
        start = T
        crashes = restarts = 0
        try:
            for i in range(30*1440+12):
                if 480<=i<485:
                    continue
                if i and i%1440==0:
                    db.close()
                    db = journal.connect(root)
                    restarts += 1
                t = start+i*60000
                hour = t//HOUR*HOUR
                rate = {c:{hour:.0000125} for c in history.COINS}
                model_day = (t-history.BAR)//DAY - (start-history.BAR)//DAY
                fc = proposal(t,.15 if model_day%2==0 else -.15)
                snapshot = book(t)
                snapshot['ETH']['decimals'] = 4
                if i==959:
                    def crash():
                        raise OSError('simulated interrupted paper settlement')
                    try:
                        paper.apply(db,t,fc,snapshot,rate,None,0,fault=crash)
                    except OSError:
                        crashes += 1
                        with patch('journal.now',return_value=t):
                            journal.error(db,OSError('test interruption'))
                paper.apply(db,t,fc,snapshot,rate,None,0)
                if i in (30*1440,30*1440+11):
                    with patch('atlas.now',return_value=t):
                        assert not atlas.status(db,report)['uptime']['passed']
                        if i>30*1440:
                            atlas.archive(db,report,root)
                        result = atlas.status(db,report)
                        passed = next(g['ok'] for g in result['gates'] if g['name']=='30 paper days')
                        assert passed==(i>30*1440)
                        if passed:
                            checkpoint = json.loads((root/'paper-720h.json').read_text())
                            assert checkpoint['report']['mode']=='paper'
                            proof = uptime.verify_milestone(root/'paper.sqlite3',t)
                            assert proof['credited_ms']==(i-7)*60000 and proof['eligible']
                            assert proof['recent_ms']==(30*1440-7)*60000
                            print('Synthetic hours',proof['credited_ms']/HOUR,'lost ms',proof['excluded_ms'])
            verify = journal.verify(db)
            with closing(journal.connect(root)) as reopened:
                assert journal.verify(reopened)==verify
                audit = paper_audit.audit(reopened)
                assert audit['head']==verify['hash'] and audit['pending']==0
                assert audit['funding']==1440 and audit['fills']==audit['orders']==122
            s = journal.read(db)
            assert len(s['obligations'])==0 and s['gaps']==1 and crashes==1 and restarts==30
            assert db.execute("SELECT count(*) FROM ledger WHERE kind='funding'").fetchone()[0]==1440
            count = db.execute("SELECT count(*) FROM ledger WHERE kind='fill'").fetchone()[0]
            assert count==122, count
            print('Synthetic lifecycle only, discarded after test')
            print('observations',db.execute('SELECT count(*) FROM curve').fetchone()[0],
                  'ledger records',verify['records'],'restarts',restarts,'rollbacks',crashes,
                  'gaps',s['gaps'],'funding records',1440,'fills',122)
        finally:
            db.close()


if __name__=='__main__':
    run()
