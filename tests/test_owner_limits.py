"""A dedicated testnet owner can have several separate, supervised journals."""
from contextlib import closing
from dataclasses import replace
import sqlite3
from unittest import TestCase
from unittest.mock import patch

import gateway as gw
from history import DAY
import journal
from tests import test_rehearsal
from tests.test_gateway import NOW


class OwnerLimits(TestCase):
    def setUp(self):
        f=self.f=test_rehearsal.Rehearsal()
        self.addCleanup(f.doCleanups)
        f.setUp()

    def session(self,number,equity='500'):
        f=self.f
        f.target=f.sdk.db=f.source.parent/f'orders-{number}.sqlite3'
        f.permit=replace(f.permit,valid_until_ms=f.clock.return_value+20_000+number)
        f.sdk.equity=equity

    def rejected(self,number,equity='500'):
        self.session(number,equity)
        self.f.sdk.status='rejected'
        self.assertEqual(self.f.tick()['state'],'rejected')
        self.assertEqual(self.f.tick()['state'],'flat')

    def blocked(self,reason='entry frequency cap'):
        f=self.f
        before=len(f.sdk.orders)
        with self.assertRaisesRegex(gw.GuardError,reason):
            f.tick()
        self.assertEqual(len(f.sdk.orders),before)
        if f.target.exists():
            with closing(sqlite3.connect(f.target.as_uri()+'?mode=ro',uri=True)) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM intents').fetchone(),(0,))

    def test_rejected_entries_count_across_journals(self):
        for n in range(3):
            self.rejected(n)
        self.session(3)
        self.blocked()

    def test_exact_loss_from_highest_opening_equity_blocks(self):
        self.rejected(0,'501.50')
        self.rejected(1,'500')
        self.session(2,'499.50')
        self.blocked('equity loss cap')

    def test_near_loss_limit_can_enter_and_full_cap_cannot_block_exit(self):
        f=self.f
        self.rejected(0,'501.50')
        self.rejected(1)
        self.session(2,'499.500001')
        f.sdk.status='filled'
        self.assertEqual(f.tick()['state'],'filled')
        f.sdk.equity='497'
        self.assertEqual(f.tick()['state'],'filled')
        self.assertEqual(f.tick()['state'],'flat')
        self.assertEqual([o['reduceOnly'] for o in f.sdk.orders],[False,False,False,True])
        self.assertEqual(gw.D(f.sdk.position),0)

    def test_another_owner_has_a_separate_limit(self):
        f=self.f
        for n in range(3):
            self.rejected(n)
        other='0x'+'b'*40
        f.permit=replace(f.permit,owner=other)
        with patch('tests.test_gateway.ACCOUNT',other):
            self.rejected(3,'490')
        self.assertEqual(len(f.sdk.orders),4)

    def test_rolling_window_requires_a_full_day_on_both_clocks(self):
        f=self.f
        # Offset the first session from the hourly paper funding boundary.
        f.advance(10_000)
        for n in range(3):
            self.rejected(n)
        # A fresh paper trial at the same host cannot reset the owner's limits.
        root=f.source.parent/'next'
        f.paper=journal.connect(root)
        self.addCleanup(f.paper.close)
        f.source=root/'paper.sqlite3'
        expiry=DAY+10_000
        f.advance(expiry-1)
        f.new_signal(t=NOW+expiry-1)
        f.permit=replace(f.permit,started=NOW+expiry-1)
        self.session(3,'490')
        self.blocked()
        f.advance(expiry)
        f.sdk.account_time-=1
        self.session(4,'490')
        self.blocked()
        f.advance(expiry)
        self.rejected(5,'490')
        self.assertEqual(len(f.sdk.orders),4)
