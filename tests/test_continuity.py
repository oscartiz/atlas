"""Crash and rollback checks using only isolated, synthetic paper ledgers."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import continuity
from history import COINS,HOUR
import journal
import pair_forward as f
import pair_recovery as r
import paper
from paper_audit import audit
from tests.test_paper import T,book,proposal
from tests.test_pair_forward import POINT,books,T as HEDGE_T

INVALID=(OSError,ValueError,sqlite3.Error)


def reader(path):
    return closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True))


class Continuity(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.live=self.root/'live'
        self.copy=self.root/'mirror'
        self.copy.mkdir()
        self.db=self.enterContext(closing(journal.connect(self.live)))
        self.pair=self.enterContext(closing(f.connect(self.live)))
        self.source=self.live/'paper.sqlite3'
        self.mirror=self.copy/'paper.sqlite3'
        self.primary=(self.source,self.mirror,'primary')
        self.hedge=(self.live/'lab.sqlite3',self.copy/'lab.sqlite3','hedge')

    def tick(self,t=T,rates=None,price=100.):
        snapshot=book(t,price)
        snapshot['ETH']['decimals']=4
        paper.apply(self.db,t,proposal(t),snapshot,rates or {},None,0)

    def prepare(self,t=HEDGE_T,depth=100.):
        q=books(t)
        q['spot']['asks'][0][1]=depth
        r.commit(self.pair,'prepare',point=POINT,t=t-2300,
                 perp=q['initial'],spot=q['spot'],rates=[],veto=None)

    def complete(self,t=HEDGE_T):
        r.commit(self.pair,'complete',t=t,perp=books(t)['later'],veto=None)

    def verify_primary(self,receipt):
        with reader(self.mirror) as copy:
            self.assertEqual(journal.verify(copy),journal.verify(self.db))
            self.assertEqual(journal.read(copy),journal.read(self.db))
            self.assertEqual(audit(copy),audit(self.db))
            head=copy.execute('SELECT id,hash FROM ledger ORDER BY id DESC LIMIT 1').fetchone()
            self.assertEqual((receipt['id'],receipt['hash']),head)

    def test_primary_copies_curve_and_delayed_settlement_once(self):
        self.tick()
        first=continuity.seed(*self.primary)
        self.verify_primary(first)
        self.tick(T+HOUR)
        continuity.check(*self.primary)
        with reader(self.mirror) as copy:
            self.assertEqual(journal.head(copy),first['hash'])
        pending=continuity.sync(*self.primary)
        self.verify_primary(pending)
        self.assertEqual(audit(self.db)['pending'],2)
        self.tick(T+HOUR+60000,{c:{(T//HOUR+1)*HOUR:.001} for c in COINS},price=101.)
        journal.stop(self.db)
        for _ in range(2):
            self.verify_primary(continuity.sync(*self.primary))
        with reader(self.mirror) as copy:
            self.assertEqual(audit(copy)['funding'],2)
            self.assertEqual(journal.read(copy)['a']['halt'],'operator halt')

    def test_uncommitted_writer_does_not_leak_into_copy(self):
        self.tick()
        first=continuity.seed(*self.primary)
        with journal.transaction(self.db,T+1) as (state,emit):
            state['a']['halt']='operator halt'
            emit('control','Halt latched. Reduce only on fresh books until flat.')
            self.assertEqual(continuity.sync(*self.primary)['hash'],first['hash'])
            with reader(self.mirror) as copy:
                self.assertIsNone(journal.read(copy)['a']['halt'])
        self.verify_primary(continuity.sync(*self.primary))

    def test_older_valid_source_cannot_erase_operator_stop(self):
        self.tick()
        stale=self.root/'older.sqlite3'
        with closing(sqlite3.connect(stale)) as dst:
            self.db.backup(dst)
        continuity.seed(*self.primary)
        journal.stop(self.db)
        receipt=continuity.sync(*self.primary)
        for action in (continuity.check,continuity.sync,continuity.seed):
            with self.subTest(action=action.__name__),self.assertRaises(INVALID):
                action(stale,self.mirror,'primary')
            self.verify_primary(receipt)

    def test_same_height_different_branch_rejected(self):
        self.tick()
        continuity.seed(*self.primary)
        fork=self.root/'fork.sqlite3'
        with closing(sqlite3.connect(fork)) as other:
            self.db.backup(other)
            journal.error(other,TimeoutError('alternate'))
            branch=journal.verify(other)
        journal.stop(self.db)
        receipt=continuity.sync(*self.primary)
        self.assertEqual(branch['records'],receipt['id'])
        self.assertNotEqual(branch['hash'],receipt['hash'])
        for action in (continuity.check,continuity.sync):
            with self.assertRaises(INVALID):
                action(fork,self.mirror,'primary')
        self.verify_primary(receipt)

    def test_bad_nonfinal_primary_record_aborts_whole_append(self):
        self.tick()
        first=continuity.seed(*self.primary)
        self.tick(T+60000)
        self.tick(T+120000)
        with self.db:
            self.db.execute("UPDATE ledger SET message='changed' WHERE t=? AND kind='mark'",(T+120000,))
        journal.read(self.db)  # The latest checkpoint still passes in isolation.
        with self.assertRaises(INVALID):
            continuity.sync(*self.primary)
        with reader(self.mirror) as copy:
            self.assertEqual(journal.verify(copy)['hash'],first['hash'])
            self.assertEqual(audit(copy)['marks'],1)

    def test_pending_spot_survives_restore_before_second_book(self):
        self.prepare(depth=.1)
        self.complete()
        continuity.seed(*self.hedge)
        self.prepare(HEDGE_T+60000)
        first=continuity.sync(*self.hedge)
        restored=self.root/'restored'
        restored.mkdir()
        with reader(self.hedge[1]) as copy,closing(f.connect(restored)) as db:
            self.assertEqual(f.replay(copy),dict(records=first['id'],head=first['hash']))
            copy.backup(db)
        with closing(f.connect(restored)) as db:
            a=f.last(db)[0]['books'][f.strategy.MODEL]
            self.assertEqual((a['long'],a['short'],a['fills']),(1700,0,1))
            t=HEDGE_T+120000
            with patch.object(r,'now',return_value=t),patch.object(r,'read',return_value=books(t)['spot']) as quote:
                r.recover(db)
            quote.assert_called_once_with(f.SPOT)
            a=f.last(db)[0]['books'][f.strategy.MODEL]
            self.assertEqual((a['long'],a['short'],a['fills']),(0,0,2))
            self.assertEqual(a['halt'],'Leg mismatch')
            f.replay(db)
        self.complete(HEDGE_T+60000)
        for _ in range(2):
            receipt=continuity.sync(*self.hedge)
            with reader(self.hedge[1]) as copy:
                self.assertEqual(f.replay(copy),f.replay(self.pair))
                self.assertEqual(f.replay(copy),dict(records=receipt['id'],head=receipt['hash']))

    def test_bad_hedge_suffix_preserves_last_good_copy(self):
        self.prepare()
        self.complete()
        continuity.seed(*self.hedge)
        expected=f.replay(self.pair)
        self.prepare(HEDGE_T+60000)
        self.complete(HEDGE_T+60000)
        with self.pair:
            self.pair.execute("UPDATE history SET payload='{}' WHERE id=3")
        f.last(self.pair)
        with self.assertRaises(INVALID):
            continuity.sync(*self.hedge)
        with reader(self.hedge[1]) as copy:
            self.assertEqual(f.replay(copy),expected)

    def test_missing_and_empty_sources_never_become_new_accounts(self):
        for source,mirror,kind in (self.primary,self.hedge):
            missing=self.root/('missing-'+source.name)
            for action in (continuity.check,continuity.seed,continuity.sync):
                with self.subTest(kind=kind,action=action.__name__):
                    for path in (missing,source):
                        with self.assertRaises(INVALID):
                            action(path,mirror,kind)
                        self.assertFalse(missing.exists())
                        self.assertFalse(mirror.exists())

    def test_removed_source_or_mirror_cannot_be_silently_recreated(self):
        self.tick()
        first=continuity.seed(*self.primary)
        for path in (self.source,self.mirror):
            missing=self.root/'absent.sqlite3'
            args=(missing,self.mirror) if path==self.source else (self.source,missing)
            for action in (continuity.check,continuity.sync):
                with self.assertRaises(INVALID):
                    action(*args,'primary')
                self.assertFalse(missing.exists())
            self.verify_primary(first)

    def test_restore_drills_use_disposable_copies(self):
        self.tick()
        self.prepare()
        self.complete()
        for source,path,kind in (self.primary,self.hedge):
            with self.subTest(kind=kind):
                receipt=continuity.seed(source,path,kind)
                original=path.read_bytes()
                report=continuity.drill(path,kind)
                self.assertEqual(report['hash'],receipt['hash'])
                self.assertEqual(report['accounts'],1 if kind=='primary' else 3)
                self.assertEqual(report['unsettled'],0)
                self.assertEqual(path.read_bytes(),original)

    def test_drill_detects_old_corruption_even_if_tip_is_intact(self):
        self.tick()
        continuity.seed(*self.primary)
        with closing(sqlite3.connect(self.mirror)) as db,db:
            db.execute("UPDATE ledger SET message='damaged row' WHERE id=1")
        with self.assertRaises(INVALID):
            continuity.drill(self.mirror,'primary')
        journal.verify(self.db)

    def test_receipt_checksum_failure_cannot_be_published_over(self):
        self.tick()
        first=continuity.seed(*self.primary)
        with closing(sqlite3.connect(self.mirror)) as db,db:
            db.execute("UPDATE recovery_receipt SET checksum='damaged'")
        self.tick(T+60000)
        for action in (continuity.check,continuity.sync):
            with self.assertRaises(INVALID):
                action(*self.primary)
        with reader(self.mirror) as copy:
            self.assertEqual(journal.verify(copy)['hash'],first['hash'])

    def test_disagreement_between_curve_and_mark_rejects_suffix(self):
        self.tick()
        first=continuity.seed(*self.primary)
        self.tick(T+60000)
        with self.db:
            self.db.execute('UPDATE curve SET equity=equity+1 WHERE t=?',(T+60000,))
        with self.assertRaises(INVALID):
            continuity.sync(*self.primary)
        with reader(self.mirror) as copy:
            self.assertEqual(journal.verify(copy)['hash'],first['hash'])

    def test_health_distinguishes_fresh_stale_and_unpublished_states(self):
        self.tick()
        self.prepare()
        self.complete()
        locations={kind:(src,dst) for src,dst,kind in (self.primary,self.hedge)}
        with patch.object(continuity,'paths',side_effect=locations.__getitem__), \
             patch.object(continuity,'now',return_value=T):
            continuity.seed(*self.primary)
            self.assertFalse(continuity.health(T)['hedge']['current'])
            continuity.seed(*self.hedge)
            self.assertTrue(all(x['current'] for x in continuity.health(T).values()))
            self.assertFalse(continuity.health(T+180001)['primary']['current'])
            self.tick(T+60000)
            pending=continuity.health(T+60000)
            self.assertGreater(pending['primary']['pending'],0)
            self.assertFalse(pending['primary']['current'])
            self.assertTrue(pending['hedge']['current'])
            continuity.publish('primary')
            self.assertTrue(continuity.health(T+60000)['primary']['current'])
