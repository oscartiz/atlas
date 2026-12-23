"""Process loss, consent, stop authority and durable one-use registration. Offline only."""
from contextlib import closing
from decimal import Decimal
import json
import multiprocessing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import execution_audit
import execution_guard
import gateway
import process_guard as guard
import rehearsal
import supervisor
import watch_drill as drill
from tests import test_supervisor


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(TemporaryDirectory(prefix='atlas-watch-'))).resolve()
        self.args=drill.fixture(self.folder,True)
        self.permit,self.paper,self.target=self.args
        self.enterContext(patch.object(execution_guard,'ROOT',self.folder/'guards'))
        self.enterContext(patch.object(gateway,'_ms',return_value=drill.START))
        self.enterContext(patch.object(gateway,'_connect',side_effect=AssertionError('connection forbidden')))
        self.opts=dict(consent=guard.CONSENT,supervisor_consent=supervisor.CONSENT,
                       controller_consent=rehearsal.CONSENT,gateway_consent=gateway.CONSENT)

    def test_approval_required_before_lock_or_spawn(self):
        with patch.object(guard,'_attempt') as worker:
            for key in self.opts:
                with self.subTest(key=key),self.assertRaises(gateway.GuardError):
                    guard.run(*self.args,**{**self.opts,key:''})
            with patch.object(gateway,'_ms',return_value=self.permit.valid_until_ms):
                result=guard.run(*self.args,**self.opts)
            self.assertFalse(result['flat_confirmed'])
            worker.assert_not_called()
        self.assertFalse(execution_guard.watch_path(self.permit).exists())
        self.assertFalse(self.target.exists())

    def test_cannot_adopt_previous_unguarded_journal(self):
        self.target.write_bytes(b'other')
        with patch.object(guard,'_attempt') as worker:
            self.assertFalse(guard.run(*self.args,**self.opts)['flat_confirmed'])
            worker.assert_not_called()
        self.assertEqual(self.target.read_bytes(),b'other')
        self.assertFalse(Path(str(self.target)+'.watch').exists())

    def test_receipt_holds_lock_and_survives_partial_deletion(self):
        receipt=guard._Receipt(*self.args)
        with patch.object(guard,'_attempt') as worker:
            with receipt.lock() as fresh:
                self.assertTrue(fresh)
                self.assertFalse(guard.run(*self.args,**self.opts)['flat_confirmed'])
                receipt.verify()
            receipt.path.unlink()
            result=guard.run(*self.args,**self.opts)
            self.assertFalse(result['flat_confirmed'])
            with self.assertRaises(gateway.GuardError):
                rehearsal.step(self.permit,self.paper,self.folder/'other.db',consent=rehearsal.CONSENT,
                               gateway_consent=gateway.CONSENT)
            worker.assert_not_called()

    def test_child_message_alone_does_not_prove_flat(self):
        with patch.object(guard,'_attempt',return_value=(dict(state='flat',flat_confirmed=True,
                          accounting=dict(state='reconciled')),'returned')) as worker:
            result=guard.run(*self.args,**self.opts)
            self.assertFalse(result['flat_confirmed'])
            self.assertEqual(result['state'],'review_required')
            worker.assert_called_once()

    def test_new_path_after_crash_is_not_another_approval(self):
        result=drill.run_case('before_intent')
        self.assertEqual(result['entry_orders'],0)
        self.assertEqual(len(result['attempts']),1)

    def test_real_worker_timeout_then_reduction(self):
        result=drill.run_case('frozen')
        self.assertTrue(result['confirmed_flat'])
        self.assertEqual(result['attempts'][0]['outcome'],'timeout')
        self.assertEqual([r['mode'] for r in result['attempts']],['supervised','exit_only'])

    def test_damaged_monitor_record_permits_only_protective_exit(self):
        result=drill.watched('damaged_receipt',self.args)
        self.assertFalse(result['flat_confirmed'])
        self.assertEqual(result['state'],'review_required')
        self.assertEqual((self.folder/'launches').read_text().splitlines(),['supervised'])
        self.check_exit()

    def check_exit(self):
        venue=json.loads((self.folder/'venue.json').read_text())
        self.assertEqual([x['reduceOnly'] for x in venue['orders']],[False,True])
        self.assertEqual(Decimal(venue['position']),0)
        audit=execution_audit.replay(self.target,check_guard=True)
        self.assertEqual(audit['halt'],'monitor unavailable')
        self.assertEqual(audit['accounting']['state'],'reconciled')
        self.assertTrue(audit['host_guard']['closing_audit_committed'])

    def disconnect(self,after_entry):
        # Use a real pipe. Never terminate the test runner or an unrelated process.
        context=multiprocessing.get_context('spawn')
        parent,child=context.Pipe(duplex=True)
        options=dict(consent=supervisor.CONSENT,controller_consent=rehearsal.CONSENT,
                     gateway_consent=gateway.CONSENT)
        with guard._Receipt(*self.args).lock(),parent,child:
            worker=context.Process(target=drill._simulation,
                args=('orphan',child,self.args,options,False))
            worker.start()
            child.close()
            try:
                for msg in [b'connect',b'cycle',b'entry']+([b'cycle'] if after_entry else []):
                    self.assertTrue(parent.poll(10))
                    self.assertEqual(parent.recv_bytes(),msg)
                    if msg==b'entry' and not after_entry:
                        break
                    if msg==b'cycle' and (self.folder/'venue.json').exists():
                        break
                    parent.send_bytes(b'ok')
                parent.close()
                worker.join(12)
                self.assertEqual(worker.exitcode,0)
            finally:
                guard._reap(worker)
                worker.close()

    def test_parent_loss_blocks_dispatch_after_intent(self):
        self.disconnect(False)
        self.assertFalse((self.folder/'venue.json').exists())
        with closing(sqlite3.connect(self.target)) as db:
            self.assertEqual(db.execute('SELECT state FROM intents').fetchall(),[('rejected',)])
            self.assertEqual(db.execute('SELECT halt FROM rehearsal').fetchone(),('monitor unavailable',))

    def test_parent_loss_while_holding(self):
        self.disconnect(True)
        self.check_exit()

    def test_second_failure_needs_explicit_exit_only_check(self):
        entry=drill.run_case('second_crash')
        self.assertEqual(len(entry['attempts']),2)
        self.assertFalse(entry['confirmed_flat'])
        self.assertTrue(entry['subsequent_exit_only_check'])


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.f=f=test_supervisor.Supervision()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.args=(f.permit,f.source.resolve(),f.target.resolve())

    def test_direct_flatten_only_records_a_stop_while_watched(self):
        f=self.f
        with guard._Receipt(*self.args).lock():
            with rehearsal._session(*self.args,consent=rehearsal.CONSENT,gateway_consent=gateway.CONSENT,
                                    monitor=lambda phase:True) as session:
                session.closing_audit=True
                self.assertEqual(session.cycle(False)['state'],'filled')
            f.connect.reset_mock()
            with self.assertRaisesRegex(gateway.GuardError,'monitor'):
                rehearsal.step(*self.args,consent=rehearsal.CONSENT,gateway_consent=gateway.CONSENT,
                               flatten=True)
            f.connect.assert_not_called()
            self.assertEqual(len(f.sdk.orders),1)
            self.assertEqual(supervisor._state(*self.args)['halt'],'operator stop')

    def test_recovery_mode_has_no_startup_or_opening_path(self):
        f=self.f
        result=supervisor._drive(*self.args,**f.base,monitor=lambda kind:True,recovery_only=True)
        self.assertFalse(result['flat_confirmed'])
        self.assertFalse(f.target.exists())
        f.connect.assert_not_called()

    def test_unreadable_stop_marker_blocks_entry(self):
        with patch.object(Path,'lstat',side_effect=PermissionError('unavailable')):
            self.assertTrue(gateway._marker(self.f.target.parent/'STOP_TESTNET'))

    def test_dangling_stop_marker_vetoes_before_entry(self):
        f=self.f
        (f.target.parent/'STOP_TESTNET').symlink_to('missing-file')
        answer=f.run_session()
        self.assertTrue(answer['flat_confirmed'])
        self.assertEqual(answer['halt'],'operator stop')
        self.assertEqual(f.sdk.orders,[])

    def test_dangling_stop_marker_still_allows_protective_reduction(self):
        f=self.f
        marker=f.target.parent/'STOP_TESTNET'
        f.on_tick=lambda:marker.symlink_to('missing-file') if not marker.is_symlink() else None
        self.assertTrue(f.run_session()['flat_confirmed'])
        self.assertEqual([o['reduceOnly'] for o in f.sdk.orders],[False,True])

    def test_reduction_cap_cannot_be_bypassed_via_direct_step(self):
        f=self.f
        def reject():
            f.sdk.status='rejected'
            (f.target.parent/'STOP_TESTNET').touch()
        f.on_tick=reject
        result=f.run_session()
        self.assertFalse(result['flat_confirmed'])
        self.assertEqual(len(f.sdk.orders),1+supervisor.EXIT_REQUESTS)
        with self.assertRaisesRegex(gateway.GuardError,'request cap'):
            rehearsal.step(*self.args,consent=rehearsal.CONSENT,gateway_consent=gateway.CONSENT,
                           flatten=True)
        self.assertEqual(len(f.sdk.orders),1+supervisor.EXIT_REQUESTS)

