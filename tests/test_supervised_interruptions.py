"""Recovery boundaries using a temporary paper ledger and simulated exchange."""
from contextlib import closing
import sqlite3
import unittest
from unittest.mock import patch

import gateway as gw
import rehearsal as r
from tests import test_supervisor
from tests.test_gateway import NOW


class Interruptions(unittest.TestCase):
    def setUp(self):
        f=self.fixture=test_supervisor.Supervision()
        self.addCleanup(f.doCleanups)
        f.setUp()
        # The paper stop belongs to the source directory, not the order journal.
        self.marker=f.source.parent/'operator-stop'
        f.target=f.target.parent/'testnet'/f.target.name
        f.target.parent.mkdir()
        f.sdk.db=f.target

    def step(self):
        f=self.fixture
        return r.step(f.permit,f.source,f.target,consent=r.CONSENT,gateway_consent=gw.CONSENT)

    def recover_fill(self,state):
        f=self.fixture
        with closing(sqlite3.connect(f.target)) as db:
            self.assertEqual(db.execute('SELECT state FROM intents').fetchall(),[(state,)])
        f.sdk.fail=None
        f.sdk.status='filled'
        result=f.run_session()
        self.assertTrue(result['flat_confirmed'])
        self.assertEqual([o['reduceOnly'] for o in f.sdk.orders],[False,True])
        self.assertEqual(f.sdk.orders[1]['timestamp'],NOW,'Held the position after restart')
        with closing(sqlite3.connect(f.target)) as db:
            records=db.execute("SELECT kind FROM events WHERE ref=? AND kind IN "
                               "('stop','filled') ORDER BY id",(r.ENTRY,)).fetchall()
            self.assertEqual(records,[('stop',),('filled',)])

    def test_restart_after_execution_before_acknowledgement(self):
        self.fixture.sdk.fail=KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.step()
        self.recover_fill('pending')

    def test_restart_after_lost_reply_before_supervisor_stop(self):
        self.fixture.sdk.fail=TimeoutError()
        self.assertEqual(self.step()['state'],'uncertain')
        self.recover_fill('uncertain')

    def test_restart_after_open_order_fills_while_offline(self):
        sdk=self.fixture.sdk
        sdk.status='open'
        self.assertEqual(self.step()['state'],'open')
        order,=sdk.orders
        order['sz']='0'
        sdk.position=order['origSz']
        sdk.fills.append(dict(coin='BTC',oid=order['oid'],side='B',sz=sdk.position,
                              px=order['limitPx'],fee='0.01',time=NOW,tid=42,feeToken='USDC',
                              closedPnl='0',startPosition='0'))
        self.recover_fill('open')

    def test_stop_marker_precedes_paper_ledger_update(self):
        self.marker.write_bytes(b'stop')
        with self.assertRaises(gw.GuardError):
            self.step()
        self.fixture.connect.assert_not_called()
        self.assertFalse(self.fixture.sdk.orders)

    def test_stop_marker_forces_exit_while_signal_is_fresh(self):
        self.marker.write_bytes(b'clear')
        self.assertEqual(self.step()['state'],'filled')
        self.marker.write_bytes(b'stop')
        self.assertEqual(self.step()['state'],'filled')
        self.marker.write_bytes(b'clear')
        self.assertEqual(self.step()['state'],'flat')
        self.assertEqual([o['reduceOnly'] for o in self.fixture.sdk.orders],[False,True])

    def test_stop_marker_after_durable_intent_blocks_dispatch(self):
        original=r._Session._check_endpoint
        def after_commit(session):
            original(session)
            with closing(sqlite3.connect(self.fixture.target)) as db:
                if db.execute("SELECT 1 FROM intents WHERE state='pending'").fetchone():
                    self.marker.write_bytes(b'stop')
        with patch.object(r._Session,'_check_endpoint',after_commit):
            result=self.step()
        self.assertTrue(self.marker.exists())
        self.assertFalse(self.fixture.sdk.orders)
        self.assertEqual(result['state'],'rejected')

    def interrupted_loss(self,equity):
        f=self.fixture
        # Abort the stop write. An independent reader must never observe a
        # loss event committed on its own, even if equity recovers immediately.
        with closing(sqlite3.connect(f.target)) as db:
            db.execute("""CREATE TRIGGER interrupt_stop BEFORE INSERT ON events
                WHEN NEW.kind='stop' BEGIN SELECT RAISE(ABORT,'stop interrupted'); END""")
            before=db.execute("SELECT count(*) FROM events WHERE kind='equity'").fetchone()
            f.sdk.equity=equity
            with self.assertRaisesRegex(sqlite3.IntegrityError,'stop interrupted'):
                self.step()
            self.assertEqual(db.execute("SELECT count(*) FROM events WHERE kind='equity'").fetchone(),
                             before,'Loss observation survived a failed stop transaction')
            self.assertEqual(db.execute('SELECT halt FROM rehearsal').fetchone(),(None,))
            db.execute('DROP TRIGGER interrupt_stop')
        self.assertEqual(self.step()['state'],'filled')
        self.assertEqual(self.step()['halt'],'testnet loss limit')
        self.assertEqual([o['reduceOnly'] for o in f.sdk.orders],[False,True])

    def test_one_dollar_loss_and_stop_are_atomic(self):
        self.assertEqual(self.step()['state'],'filled')
        self.interrupted_loss('499')

    def test_peak_drawdown_and_stop_are_atomic(self):
        self.assertEqual(self.step()['state'],'filled')
        self.fixture.sdk.equity='502'
        self.assertEqual(self.step()['state'],'holding')
        self.interrupted_loss('500.50')
