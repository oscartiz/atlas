"""Execution evidence beyond the ledger hash and balance checks."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from history import COINS,HOUR,canonical,digest
import journal
import paper
from paper_audit import audit
from tests.test_paper import T,book,proposal

FIRST=T//HOUR*HOUR+HOUR


class PaperAudit(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(journal.connect(root)))

    def tick(self,t=T,*,shadow=False,partial=False,rates=None,price=100.):
        fc=proposal(t)
        if shadow:
            fc['Short']=dict(proposal(t,-.1)['Example'],name='Short',id='short-v1')
        snap=book(t,price)
        snap['ETH']['decimals']=4
        if partial:
            # The far level counts toward book depth but lies outside the fill collar.
            snap['BTC']['asks']=[[100.005,1.5],[100.01,1.5],[100.25,5000]]
        paper.apply(self.db,t,fc,snap,{c:rates or {} for c in COINS},None,0)

    def check_counts(self,**expected):
        before=self.db.total_changes
        result=audit(self.db)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.total_changes,before)
        for key,value in expected.items():
            self.assertIs(type(result[key]),int)
            self.assertEqual(result[key],value,key)

    def rewrite(self,kind,*,copies=1,**fields):
        """Change only the first matching BTC record, then rebuild all hash links."""
        db=self.enterContext(closing(sqlite3.connect(':memory:')))
        self.db.backup(db)
        rows=db.execute('SELECT t,kind,coin,message,body FROM ledger ORDER BY id').fetchall()
        index=next(i for i,row in enumerate(rows) if row[1:3]==(kind,'BTC'))
        t,k,c,msg,raw=rows[index]
        body=json.loads(raw)
        (body['data'] if k.startswith('shadow.') else body).update(fields)
        rows[index:index+1]=[(t,k,c,msg,canonical(body))]*copies
        prev='0'*64
        with db:
            db.execute('DELETE FROM ledger')
            for row in rows:
                h=digest([prev,*row])
                db.execute('INSERT INTO ledger(t,kind,coin,message,body,prev,hash) VALUES(?,?,?,?,?,?,?)',
                           (*row,prev,h))
                prev=h
        # These cases preserve balances, position history and every checkpoint hash.
        journal.verify(db)
        with self.assertRaises(ValueError):
            audit(db)

    def test_long_and_short_settle_multiple_hours_independently(self):
        self.tick(shadow=True)
        self.tick(T+2*HOUR,shadow=True,rates={FIRST:.001,FIRST+HOUR:-.0005})
        self.check_counts(marks=2,accounts=2,orders=4,fills=4,funding=8,pending=0,cancels=0,rejects=0)

    def test_late_rate_uses_pre_exit_inventory_and_original_oracle(self):
        self.tick()
        self.tick(T+HOUR)
        self.assertEqual(journal.read(self.db)['a']['pos']['BTC']['qty'],0.)
        self.check_counts(orders=4,fills=4,funding=0,pending=2)
        self.tick(T+HOUR+60000,rates={FIRST:.001},price=101.)
        self.assertAlmostEqual(journal.read(self.db)['a']['funding'],-3.)
        self.check_counts(marks=3,funding=2,pending=0)

    def test_partial_ioc_cancels_residual_and_retries_on_new_book(self):
        self.tick(partial=True)
        self.assertEqual(journal.read(self.db)['a']['pos']['BTC']['qty'],3.)
        self.check_counts(orders=2,fills=2,cancels=1)
        self.tick(T+60000)
        self.assertEqual(journal.read(self.db)['a']['pos']['BTC']['qty'],15.)
        self.check_counts(orders=3,fills=3,cancels=1)

    def test_no_fill_at_wide_spread_then_guarded_exit(self):
        self.tick()
        t=T+60000
        snap=book(t)
        snap['BTC'].update(bids=[[99.5,5000.]],funding=.001)
        paper.apply(self.db,t,proposal(t),snap,{},None,0)
        self.assertEqual(journal.read(self.db)['a']['pos']['BTC']['qty'],15.)
        self.check_counts(orders=3,fills=2,cancels=1)
        self.tick(t+60000)
        self.assertEqual(journal.read(self.db)['a']['pos']['BTC']['qty'],0.)
        self.check_counts(orders=4,fills=3,cancels=1)

    def test_no_accepted_fill_without_a_unique_order_and_correct_residual(self):
        self.tick(partial=True)
        for kind in ('order','cancel'):
            for copies in (0,2):
                with self.subTest(kind=kind,copies=copies):
                    self.rewrite(kind,copies=copies)
        self.rewrite('cancel',residual=11.)

    def test_order_must_explain_fill_price_quantity_and_identity(self):
        self.tick(shadow=True)
        for fields in (dict(levels=[[100.005,1.]]),dict(levels=[[100.03,5000.]]),
                       dict(ref='0'*24),dict(qty=14.)):
            with self.subTest(fields=fields):
                self.rewrite('order',**fields)
        self.rewrite('shadow.fill',ref='1'*24)

    def test_opening_cannot_bypass_a_guard_or_change_model(self):
        self.tick(shadow=True)
        self.rewrite('decision',guard='Daily loss limit')
        self.rewrite('shadow.decision',model='wrong-model')
        self.rewrite('order',model='wrong-model')
        self.rewrite('shadow.fill',model='wrong-model')

    def test_zero_dollar_funding_still_requires_exact_inventory_hour_and_owner(self):
        self.tick(shadow=True)
        self.tick(T+HOUR,shadow=True,rates={FIRST:0.})
        self.check_counts(funding=4,pending=0)
        for fields in (dict(qty=30.),dict(oracle=120.),dict(h=FIRST-HOUR),
                       dict(name='Short'),dict(coin='ETH'),dict(copies=0),dict(copies=2)):
            with self.subTest(fields=fields):
                self.rewrite('funding',**fields)
        self.rewrite('shadow.funding',name='Example')

    def test_ambiguous_pre_boundary_quote_gets_no_settlement_credit(self):
        self.tick()
        t=FIRST+50
        snap=book(FIRST-50)
        paper.apply(self.db,t,proposal(t),snap,{c:{FIRST:.0001} for c in COINS},None,0)
        journal.verify(self.db)
        with self.assertRaisesRegex(ValueError,'oracle time'):
            audit(self.db)

    def test_paper_soak_requires_correct_eth_quantity_precision(self):
        paper.apply(self.db,T,proposal(T),book(T,101.),{},None,0)
        journal.verify(self.db)
        with self.assertRaisesRegex(ValueError,'executable quantity'):
            audit(self.db)

    def test_busy_caller_preserves_transaction(self):
        self.db.execute('BEGIN IMMEDIATE')
        with self.assertRaisesRegex(ValueError,'idle connection'):
            audit(self.db)
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()

    def test_operator_exit_and_release(self):
        self.tick(shadow=True)
        journal.stop(self.db)
        self.tick(T+60000,shadow=True)
        journal.stop(self.db,True)
        self.tick(T+120000,shadow=True)
        self.check_counts(orders=8,fills=8,pending=0,marks=3)
