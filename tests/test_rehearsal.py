"""Offline rehearsal tests. Both the exchange and paper inventory are synthetic."""
from dataclasses import replace
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import gateway as gw
from history import digest
import journal
import paper
import rehearsal as r
from tests.test_gateway import ACCOUNT, NOW, FakeExchange
from tests.test_paper import book, proposal


class Rehearsal(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch('execution_guard.ROOT',root/'guards'))
        self.source = root/'paper.sqlite3'
        self.target = root/'dedicated.sqlite3'
        self.paper = journal.connect(root)
        self.addCleanup(self.paper.close)
        self.sdk = FakeExchange(self.target)
        self.connect = self.enterContext(patch.object(gw,'_connect',return_value=(self.sdk,str)))
        self.clock = self.enterContext(patch.object(gw,'_ms',return_value=NOW))
        self.new_signal()

    def new_signal(self,weight=.15,coin='BTC',t=NOW):
        fc = proposal(t,weight)
        model = fc['Example']
        del model['id']
        model['id'] = digest(model)[:16]
        paper.apply(self.paper,t,fc,book(t,50000),{},None,t)
        self.permit = r.Approval(ACCOUNT,NOW,model['id'],coin,
                                 'long' if weight>0 else 'short',NOW+20_000)

    def tick(self,permit=None,**options):
        args = dict(consent=r.CONSENT,gateway_consent=gw.CONSENT)
        args.update(options)
        return r.step(permit or self.permit,self.source,self.target,**args)

    def advance(self,elapsed):
        self.clock.return_value = NOW+elapsed
        self.sdk.account_time = self.sdk.book_time = NOW+elapsed

    def test_invalid_consent_signal_or_new_source_never_connects(self):
        for args in (dict(consent=''),dict(gateway_consent=''),dict(flatten=True),
                     dict(permit=replace(self.permit,valid_until_ms=NOW)),
                     dict(permit=replace(self.permit,valid_until_ms=NOW+30_001)),
                     dict(permit=replace(self.permit,side='short')),
                     dict(permit=replace(self.permit,coin='DOGE')),
                     dict(permit=replace(self.permit,model='1'*16)),
                     dict(permit=replace(self.permit,started=NOW-1))):
            with self.subTest(args=args),self.assertRaises(gw.GuardError):
                self.tick(**args)
        self.connect.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_single_order_restart_manual_exit(self):
        first = self.tick()
        self.assertEqual(first['state'],'filled')
        self.assertLessEqual(gw.D(first['qty'])*gw.D(self.sdk.orders[0]['limitPx']),20)
        self.assertEqual(self.tick()['state'],'holding')
        with self.assertRaisesRegex(gw.GuardError,'changed'):
            self.tick(replace(self.permit,valid_until_ms=NOW+25_000))
        self.assertEqual(self.tick(flatten=True)['state'],'filled')
        self.assertEqual(self.tick()['state'],'flat')
        self.assertEqual([x['reduceOnly'] for x in self.sdk.orders],[False,True])
        self.assertEqual(gw.D(self.sdk.position),0)
        self.assertEqual(journal.read(self.paper)['a']['pos']['BTC']['qty'],.03)

    def test_short_approval(self):
        self.new_signal(-.15,t=NOW+1000)
        # The paper engine flattens before reversing, requiring a second fresh book.
        self.new_signal(-.15,t=NOW+2000)
        self.advance(2000)
        self.assertLess(gw.D(self.tick()['qty']),0)
        self.assertEqual(gw.D(self.tick(flatten=True)['position']),0)

    def test_equity_loss_latches(self):
        self.tick()
        self.sdk.equity = '499'
        self.assertEqual(self.tick()['state'],'filled')
        self.sdk.equity = '500'
        self.assertEqual(self.tick()['halt'],'testnet loss limit')
        self.assertTrue(self.sdk.orders[-1]['reduceOnly'])

    def test_mode_failure_while_holding_reduces_without_opening_again(self):
        self.tick()
        with patch.object(self.sdk,'query_user_abstraction_state',side_effect=TimeoutError):
            self.assertEqual(self.tick()['state'],'filled')
            self.assertEqual(self.tick()['halt'],'account mode unavailable')
        self.assertEqual([o['reduceOnly'] for o in self.sdk.orders],[False,True])

    def test_deposit_during_preflight_latches_before_entry(self):
        original = self.sdk.user_state
        def deposit(account):
            state = original(account)
            self.sdk.equity = '501'
            return state
        self.sdk.user_state = deposit
        with self.assertRaisesRegex(gw.GuardError, 'balance changed'):
            self.tick()
        self.assertFalse(self.sdk.orders)
        self.assertEqual(self.tick()['halt'],'flat balance changed')

    def test_peak_drawdown_blocks_after_gain(self):
        self.tick()
        self.sdk.equity = '502'
        self.assertEqual(self.tick()['state'],'holding')
        self.sdk.equity = '500.5'
        self.tick()
        self.assertEqual(self.tick()['halt'],'testnet loss limit')

    def test_partial_exit_remains_latched_after_touch_removed(self):
        self.tick()
        stop = self.target.parent/'STOP_TESTNET'
        stop.touch()
        self.sdk.size = '0.00010'
        self.assertEqual(self.tick()['state'],'partial')
        stop.unlink()
        self.sdk.size = None
        self.assertEqual(self.tick()['state'],'filled')
        self.assertEqual(self.tick()['state'],'flat')
        self.assertTrue(all(o['reduceOnly'] for o in self.sdk.orders[1:]))

    def test_paper_halt_and_expired_approval_allow_only_exit(self):
        self.tick()
        journal.stop(self.paper)
        self.advance(25000)
        self.assertEqual(self.tick()['state'],'filled')
        self.assertTrue(self.sdk.orders[-1]['reduceOnly'])
        self.assertEqual(self.tick()['halt'],'paper veto')

    def test_stale_paper_state_flattens(self):
        self.tick()
        self.advance(90_001)
        self.assertEqual(self.tick()['state'],'filled')
        self.assertEqual(self.tick()['halt'],'paper veto')

    def test_final_check_rejects_halt_during_network_calls(self):
        original = self.sdk.l2_snapshot
        calls = 0
        def race(c):
            nonlocal calls
            calls += 1
            if calls==2:
                journal.stop(self.paper)
            return original(c)
        self.sdk.l2_snapshot = race
        with self.assertRaisesRegex(gw.GuardError,'paper veto'):
            self.tick()
        self.assertFalse(self.sdk.orders)

    def test_external_positions_block(self):
        self.sdk.position = '.001'
        with self.assertRaisesRegex(gw.GuardError,'disagrees'):
            self.tick()
        self.sdk.position = '0'
        self.assertEqual(self.tick()['halt'],'unexplained inventory')
        self.assertFalse(self.sdk.orders)

    def test_stale_testnet_book(self):
        self.sdk.book_time -= 10_001
        with self.assertRaisesRegex(gw.GuardError,'stale'):
            self.tick()
        self.assertFalse(self.sdk.orders)

    def test_insufficient_account_budget(self):
        self.sdk.equity = '110'
        with self.assertRaisesRegex(gw.GuardError,'insufficient'):
            self.tick()
        self.assertFalse(self.sdk.orders)

    def test_divergent_testnet_price(self):
        self.sdk.bid,self.sdk.ask = '44999','45000'
        with self.assertRaisesRegex(gw.GuardError,'divergent'):
            self.tick()
        self.assertFalse(self.sdk.orders)

    def test_interrupted_handoff_never_resends(self):
        self.sdk.fail = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.tick()
        self.sdk.status = 'unknown'
        self.assertEqual(self.tick()['state'],'uncertain')
        self.sdk.status = 'filled'
        self.sdk.fail = None
        self.assertEqual(self.tick()['state'],'filled')
        self.assertEqual(self.tick()['state'],'flat')
        self.assertEqual([o['reduceOnly'] for o in self.sdk.orders],[False,True])

    def test_lost_exit_reply_blocks_new_order(self):
        self.tick()
        self.sdk.fail = TimeoutError()
        self.assertEqual(self.tick(flatten=True)['state'],'uncertain')
        self.sdk.status = 'unknown'
        self.assertEqual(self.tick()['state'],'uncertain')
        self.sdk.status = 'filled'
        self.assertEqual(self.tick()['state'],'flat')
        self.assertEqual(len(self.sdk.orders),2)

    def test_unexpected_open_ioc_canceled_before_new_action(self):
        self.sdk.status = 'open'
        self.assertEqual(self.tick()['state'],'open')
        self.assertEqual(self.tick()['state'],'flat')
        self.assertEqual(len(self.sdk.cancelled),1)
        self.assertEqual(len(self.sdk.orders),1)

    def test_rejection_will_not_retry(self):
        self.sdk.status = 'rejected'
        self.assertEqual(self.tick()['state'],'rejected')
        self.assertEqual(self.tick()['state'],'flat')
        self.assertEqual(len(self.sdk.orders),1)

    def test_eth_routes_and_uses_its_lot_size(self):
        original = self.sdk.user_state
        def eth_state(account):
            state = original(account)
            for x in state['assetPositions']:
                x['position']['coin'] = 'ETH'
            return state
        self.sdk.user_state = eth_state
        self.permit = replace(self.permit,coin='ETH')
        self.assertEqual(gw.D(self.tick()['qty']),gw.D('0.0003'))
        self.assertEqual(self.sdk.orders[0]['coin'],'ETH')
        self.assertEqual(gw.D(self.tick(flatten=True)['position']),0)

    def test_no_mixed_journals(self):
        other = sqlite3.connect(self.target)
        other.execute("CREATE TABLE ledger(id INTEGER)")
        other.close()
        with self.assertRaisesRegex(gw.GuardError,'not a testnet journal'):
            self.tick()
        with self.assertRaisesRegex(gw.GuardError,'separate journals'):
            r.step(self.permit,self.source,self.source,
                   consent=r.CONSENT,gateway_consent=gw.CONSENT)
        self.connect.assert_not_called()

    def test_owner_mismatch_fails_before_transport(self):
        self.tick()
        with self.assertRaisesRegex(gw.GuardError,'owner mismatch'):
            self.tick(replace(self.permit,owner='0x'+'b'*40))
        self.assertEqual(self.connect.call_count,1)
        self.assertEqual(len(self.sdk.orders),1)

    def test_unsettled_funding_and_missing_paper_position_block(self):
        with journal.transaction(self.paper,NOW) as (s,_):
            s['obligations'] = [{'coin':'ETH'}]
        with self.assertRaisesRegex(gw.GuardError,'paper veto'):
            self.tick()
        with journal.transaction(self.paper,NOW) as (s,_):
            s['obligations'] = []
            s['a']['pos']['BTC']['qty'] = 0.
        with self.assertRaisesRegex(gw.GuardError,'paper signal'):
            self.tick()
        self.connect.assert_not_called()

    def test_recheck_loss_during_entry(self):
        original = self.sdk.user_state
        calls = 0
        def loss(account):
            nonlocal calls
            calls += 1
            if calls==2:
                self.sdk.equity = '498.99'
            return original(account)
        self.sdk.user_state = loss
        with self.assertRaisesRegex(gw.GuardError,'risk stop'):
            self.tick()
        self.assertFalse(self.sdk.orders)
        self.sdk.equity = '500'
        self.assertEqual(self.tick()['halt'],'testnet loss limit')

    def test_time_exit_even_with_current_paper_view(self):
        self.tick()
        self.advance(r.MAX_HOLD)
        self.new_signal(t=NOW+r.MAX_HOLD)
        self.assertEqual(self.tick()['state'],'filled')
        self.assertEqual(self.tick()['halt'],'holding time limit')
        self.assertTrue(self.sdk.orders[-1]['reduceOnly'])

    def test_late_entry_stays_blocked_after_cancel(self):
        self.sdk.fail = TimeoutError()
        self.assertEqual(self.tick()['state'],'uncertain')
        self.sdk.status = 'unknown'
        self.assertEqual(self.tick(flatten=True)['state'],'uncertain')
        self.sdk.fail = None
        self.sdk.status = 'filled'
        self.assertEqual(self.tick()['state'],'filled')
        self.assertEqual(self.tick()['state'],'flat')
        self.assertEqual([o['reduceOnly'] for o in self.sdk.orders],[False,True])

    def test_exit_survives_a_disconnected_operator_request(self):
        self.tick()
        self.connect.side_effect=TimeoutError('simulated outage during reconnect')
        with self.assertRaises(TimeoutError):
            self.tick(flatten=True)
        self.connect.side_effect=None
        self.assertEqual(self.tick()['state'],'filled')
        self.assertEqual(self.tick()['halt'],'operator stop')
        self.assertEqual([o['reduceOnly'] for o in self.sdk.orders],[False,True])
        self.assertEqual(gw.D(self.sdk.position),0)

    def test_wrong_approval_cannot_stop_another_rehearsal(self):
        self.tick()
        with self.assertRaisesRegex(gw.GuardError,'changed'):
            self.tick(replace(self.permit,model='3'*16),flatten=True)
        self.assertEqual(self.tick()['state'],'holding')
        self.assertEqual(len(self.sdk.orders),1)

    def test_stop_race_after_intent_and_before_dispatch(self):
        original=r._Session._event
        def hook(session,ref,kind,data):
            original(session,ref,kind,data)
            if kind=='intent':
                session.db.execute("UPDATE rehearsal SET halt='interlock'")
        with patch.object(r._Session,'_event',hook):
            self.assertEqual(self.tick()['state'],'rejected')
        self.assertFalse(self.sdk.orders)
        self.assertEqual(self.tick()['halt'],'interlock')
