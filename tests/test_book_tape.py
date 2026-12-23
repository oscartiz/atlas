"""Disposable paper ledger, archive and receipts only. No market requests."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import book_tape as tape
import journal
import paper
from tests.test_paper import T, book, proposal


class BookTape(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(journal.connect(self.root)))
        self.folder=self.root/tape.FOLDER
        self.data=self.folder/tape.DATA
        self.receipt=self.folder/tape.RECEIPT

    def tick(self,n,*,capture=True):
        t=T+10_000*n
        snapshot=book(t)
        snapshot['ETH']['decimals']=4
        paper.apply(self.db,t,proposal(t),snapshot,{},None,0)
        _,h=self.db.execute("SELECT id,hash FROM ledger WHERE kind='mark' ORDER BY id DESC LIMIT 1").fetchone()
        if capture:
            self.assertTrue(tape.append(self.root,self.db,snapshot))
        return t,h,snapshot

    def read(self,db=None,**kw):
        return list(tape.rows(self.root,db or self.db,**kw))

    def clone(self):
        db=self.enterContext(closing(sqlite3.connect(':memory:')))
        self.db.backup(db)
        db.execute('PRAGMA query_only=ON')
        return db

    def test_start_midtrial_then_control_and_identical_restart(self):
        self.tick(0,capture=False)
        first=self.tick(1)
        second=self.tick(2,capture=False)
        journal.stop(self.db)
        head=journal.head(self.db)
        writes=self.db.total_changes
        self.db.execute('PRAGMA query_only=ON')
        self.assertTrue(tape.append(self.root,self.db,second[-1]))
        with closing(sqlite3.connect(self.data)) as db:
            self.assertEqual(db.execute('SELECT DISTINCT policy FROM books').fetchall(),
                             [(paper.POLICY_ID,)])
        with closing(sqlite3.connect(self.root/'paper.sqlite3')) as fresh:
            self.assertFalse(tape.append(self.root,fresh,second[-1]))
            self.assertEqual(self.read(fresh),[first,second])
        self.assertEqual(journal.head(self.db),head)
        self.assertEqual(self.db.total_changes,writes)
        self.assertFalse(self.db.in_transaction)

    def test_uncommitted_primary_rejected_read_transaction_preserved(self):
        first=self.tick(0)
        with self.db:
            self.db.execute('BEGIN')
            self.assertEqual(self.read(),[first])
            with self.assertRaises(ValueError):
                tape.append(self.root,self.db,first[-1])
            self.assertTrue(self.db.in_transaction)

    def test_earlier_prefix_replays_without_newer_data(self):
        self.tick(0,capture=False)
        old=self.clone()
        first=self.tick(1)
        copy=self.clone()
        second=self.tick(2)
        self.assertEqual(self.read(old),[])
        self.assertEqual(self.read(copy),[first])
        self.assertEqual(self.read(),[first,second])
        with self.assertRaisesRegex(ValueError,'rolled back'):
            tape.append(self.root,copy,first[-1])

    def test_missing_mark_named_and_later_books_still_available(self):
        first=self.tick(0)
        t,_,_=self.tick(1,capture=False)
        mark_id=self.db.execute("SELECT id FROM ledger WHERE kind='mark' AND t=?",(t,)).fetchone()[0]
        message=f'missing book for mark {mark_id} at {t}'
        with self.assertRaisesRegex(ValueError,message):
            self.read()
        last=self.tick(2)
        with self.assertRaisesRegex(ValueError,message):
            self.read()
        self.assertEqual(self.read(allow_gaps=True),[first,last])

    def test_duplicate_must_be_identical_even_with_unchanged_features(self):
        t=T
        snapshot=book(t)
        snapshot['BTC']['asks'].extend([[101.+i,200.] for i in range(7)])
        paper.apply(self.db,t,proposal(t),snapshot,{},None,0)
        self.assertTrue(tape.append(self.root,self.db,snapshot))
        modified=deepcopy(snapshot)
        modified['BTC']['asks'][-1][1]+=1
        with self.assertRaisesRegex(ValueError,'conflicting'):
            tape.append(self.root,self.db,modified)
        self.assertEqual(self.read()[0][2],snapshot)

    def test_unrelated_stale_or_invalid_book_rejected_before_registration(self):
        _,_,snapshot=self.tick(0,capture=False)
        for change in [dict(mark=200.),dict(t=T-31000),dict(asks=[]),dict(oi=float('nan')),
                       dict(bids=[[110.,2]]),dict(asks=[[101.,2],[100.,3]]),dict(extra='unrelated')]:
            invalid=deepcopy(snapshot)
            invalid['BTC'].update(change)
            with self.subTest(change=change),self.assertRaises(ValueError):
                tape.append(self.root,self.db,invalid)
        self.assertFalse(self.folder.exists())

    def test_missing_registered_file_is_not_recreated(self):
        first=self.tick(0)
        for path in (self.data,self.receipt):
            saved=path.with_suffix('.saved')
            path.rename(saved)
            with self.assertRaises(ValueError):
                self.read()
            with self.assertRaises(ValueError):
                tape.append(self.root,self.db,first[-1])
            self.assertFalse(path.exists())
            saved.replace(path)
        self.assertEqual(self.read(),[first])

    def test_truncation_or_rolled_back_receipt_is_not_a_gap(self):
        self.tick(0)
        saved=self.receipt.read_bytes()
        second=self.tick(1)
        current=self.receipt.read_bytes()
        self.receipt.write_bytes(saved)
        with self.assertRaises(ValueError):
            self.read(allow_gaps=True)
        with self.assertRaises(ValueError):
            tape.append(self.root,self.db,second[-1])
        self.receipt.write_bytes(current)
        with closing(sqlite3.connect(self.data)) as db,db:
            db.execute('DELETE FROM books WHERE seq=2')
        with self.assertRaises(ValueError):
            self.read(allow_gaps=True)
        with self.assertRaises(ValueError):
            tape.append(self.root,self.db,second[-1])

    def test_changed_interior_row_fails_even_with_gaps_allowed(self):
        for i in range(3):
            self.tick(i)
        with closing(sqlite3.connect(self.data)) as db,db:
            db.execute("UPDATE books SET snapshot='{}' WHERE seq=2")
        with self.assertRaises(ValueError):
            self.read(allow_gaps=True)

    def test_changed_source_mark_is_rejected(self):
        self.tick(0)
        self.tick(1)
        with self.db:
            self.db.execute("UPDATE ledger SET message='changed' WHERE kind='mark' AND t=?",(T,))
        with self.assertRaises(ValueError):
            self.read(allow_gaps=True)

    def test_failed_registration_and_interrupted_append_rollback(self):
        first=self.tick(0,capture=False)
        with patch.object(tape.os,'rename',side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                tape.append(self.root,self.db,first[-1])
        self.assertFalse(self.folder.exists())
        self.assertTrue(tape.append(self.root,self.db,first[-1]))
        second=self.tick(1,capture=False)
        with closing(sqlite3.connect(self.receipt)) as db,db:
            db.execute("""CREATE TRIGGER interrupt BEFORE INSERT ON bounds
                          BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            tape.append(self.root,self.db,second[-1])
        self.assertEqual(self.read(allow_gaps=True),[first])
        with closing(sqlite3.connect(self.receipt)) as db,db:
            db.execute('DROP TRIGGER interrupt')
        self.assertTrue(tape.append(self.root,self.db,second[-1]))
        self.assertEqual(self.read(),[first,second])

    def test_read_pages_do_not_hold_writer_locks(self):
        expected=[self.tick(n) for n in range(67)]
        reader=tape.rows(self.root,self.clone())
        self.assertEqual(next(reader),expected[0])
        extra=self.tick(67)
        self.assertEqual(list(reader),expected[1:])
        self.assertEqual(self.read(),[*expected,extra])
        with tape._pair(self.folder,'rw') as archive:
            self.assertLess(archive.execute('PRAGMA busy_timeout').fetchone()[0],100)
