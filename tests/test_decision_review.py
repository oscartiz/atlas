"""Exercise passive capture, recovery failures and read-only forecast publication."""
from contextlib import closing
import io
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import book_tape
import decision_review as review
import history
import journal
import paper
import position_replay as p


class Recording(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(sqlite3.connect(self.root/'paper.sqlite3')))
        p.base.apply(self.db,'primary',history.load(p.sample.DATA),True)
        for path in (p.base.DATA,p.previous.DATA,p.DATA):
            p.base.apply(self.db,'primary',history.load(path)['rows'],False)
        data=history.load()
        for coin,bars in history.load(history.EVIDENCE/'decision-bars.json.gz').items():
            data[coin].extend(bars)
        history.save(self.root/'rolling.gz',data)
        self.now=journal.read(self.db)['last_ok']
        self.feed=paper.Feed(self.root)
        self.original=paper.market

    def step(self,record=True):
        self.now+=60_000
        s=journal.read(self.db)
        snapshot={}
        for item in s['markets']:
            c=item['coin']
            price=item['mark']
            snapshot[c]=dict(t=self.now,mark=price,oracle=item['oracle'],volume=item['volume'],
                             funding=item['funding'],oi=item['oi'],decimals=5 if c=='BTC' else 4,
                             bids=[[price*.99995,150.]],asks=[[price*1.00005,150.]])
        capture=review.Capture()
        with patch.object(self.original,'snapshots',return_value=snapshot) as call, \
             patch.object(paper,'now',return_value=self.now), \
             patch.object(paper.liquidations,'fetch',return_value=None), \
             patch.object(self.original,'funding',side_effect=AssertionError('network')):
            capture.step(self.feed,self.db)
            self.assertEqual(call.call_count,1)
        self.assertIs(paper.market,self.original)
        self.assertIs(capture.snapshot,snapshot)
        if record:
            capture.save(self.db,self.root)

    def display(self):
        return review.display(self.db,self.root,journal.read(self.db),self.now)

    def test_tape_missing_middle_row_reported_and_cache_verified(self):
        self.step()
        self.step(record=False)
        self.step()
        before=journal.head(self.db)
        review.advance(self.root)
        p=self.display()
        self.assertTrue(p['ok'])
        self.assertEqual((p['book_count'],p['before_capture'],p['book_gaps']),(2,224,1))
        self.assertEqual(len(p['accounts']),10)
        self.assertEqual(len(p['legs']),2)
        self.assertEqual(p['values_checked'],285)
        self.assertEqual(before,journal.head(self.db))
        path=self.root/review.RESULT
        report=json.loads(path.read_text())
        report['view']['book_gaps']=0
        path.write_text(json.dumps(report))
        self.assertFalse(self.display()['ok'])

    def test_capture_storage_failure_does_not_rollback_paper(self):
        with patch.object(book_tape,'append',side_effect=OSError('simulated archive outage')), \
             patch.object(review.sys,'stderr',new=io.StringIO()):
            self.step()
        self.assertEqual(journal.read(self.db)['last_ok'],self.now)
        self.assertFalse(self.display()['ok'])
        self.step()
        review.advance(self.root)
        self.assertTrue(self.display()['ok'])

    def test_feed_failure_restores_source(self):
        before=journal.head(self.db)
        capture=review.Capture()
        with patch.object(self.feed,'step',side_effect=ValueError('outage')):
            with self.assertRaisesRegex(ValueError,'outage'):
                capture.step(self.feed,self.db)
        self.assertIs(self.original,paper.market)
        self.assertEqual(before,journal.head(self.db))

