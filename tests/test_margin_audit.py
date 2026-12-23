"""Offline margin, timing and fractional-lot fault injection, with no network or signer."""
from contextlib import closing, contextmanager
from decimal import Decimal as D
import json
import sqlite3
import unittest
from unittest.mock import patch

import execution_audit
import execution_guard
import gateway as gw
from tests import test_reconciliation, test_gateway
from tests.test_margin_hold import account, marked


class MarginReplay(unittest.TestCase):
    def test_recorded_margin_is_audited_after_a_consistent_rewrite(self):
        with account() as f:
            self.assertEqual(f.tick()['state'],'filled')
            report=execution_audit.replay(f.target,check_guard=True)
            opening=report['margin']['opening']
            self.assertEqual(opening['leverage'],dict(type='cross',value=1))
            self.assertEqual(D(opening['gross']),D('17.51750'))
            self.assertEqual(report['margin']['held_samples'],1)
            self.assertFalse(report['margin']['breaches'])
            with closing(sqlite3.connect(f.target)) as db:
                original=db.execute('SELECT plan FROM intents').fetchone()[0]
                for mutate in [lambda p:p.pop('margin'),
                               lambda p:p.update(exposure='10'),
                               lambda p:p['margin'].update(start=test_gateway.NOW-4000),
                               lambda p:p['margin'].update(received=test_gateway.NOW+1),
                               lambda p:p['margin']['data'].update(markPx='50400'),
                               lambda p:p['margin']['data'].update(coin='ETH'),
                               lambda p:p['margin']['data'].update(maxTradeSzs=['1','0.00034']),
                               lambda p:p['margin']['data']['leverage'].update(value=10)]:
                    change=json.loads(original)
                    mutate(change)
                    with db:
                        db.execute('UPDATE intents SET plan=?',(json.dumps(change),))
                        db.execute("UPDATE events SET detail=? WHERE kind='intent'",(json.dumps(change),))
                    with self.assertRaises(gw.GuardError):
                        execution_audit.replay(f.target)

    def test_lost_or_changed_settlement_risk_record_fails_replay(self):
        with account() as f:
            with marked(f,'20.30'):
                self.assertEqual(f.tick()['state'],'filled')
            report=execution_audit.replay(f.target,check_guard=True)
            stop,=report['margin']['breaches']
            self.assertEqual(stop['stage'],'settlement')
            self.assertEqual(stop['reason'],report['halt'])
            self.assertEqual(D(stop['marked']['value']),D('20.30'))
            self.assertEqual(D(stop['cap']),D('20'))
            with closing(sqlite3.connect(f.target)) as db:
                original=db.execute("SELECT detail FROM events WHERE id=?",(stop['event'],)).fetchone()[0]
                for mutate in [lambda e:e.update(margin_stop=None),
                               lambda e:e.update(marked=None),
                               lambda e:e['marked'].update(size='0.00040'),
                               lambda e:e.update(stage='poll'),
                               lambda e:e.pop('marked')]:
                    sample=json.loads(original)
                    mutate(sample)
                    with db:
                        db.execute('UPDATE events SET detail=? WHERE id=?',
                                   (json.dumps(sample),stop['event']))
                    with self.assertRaises(gw.GuardError):
                        execution_audit.replay(f.target)
                with db:
                    db.execute('UPDATE events SET detail=? WHERE id=?',(original,stop['event']))
                    db.execute("DELETE FROM events WHERE kind='stop'")
                    db.execute("UPDATE rehearsal SET halt=NULL")
                with self.assertRaisesRegex(gw.GuardError,'margin breach'):
                    execution_audit.replay(f.target)

    def test_earlier_partial_status_must_be_a_whole_number_of_lots(self):
        with account() as f:
            f.sdk.status='open'
            f.tick()
            self.assertEqual(f.tick()['state'],'flat')
            self.assertFalse(execution_audit.replay(f.target)['pending'])
            with closing(sqlite3.connect(f.target)) as db,db:
                db.execute("""UPDATE events SET detail=json_set(detail,'$.remaining','0.000345')
                              WHERE kind='order_seen'""")
            with self.assertRaisesRegex(gw.GuardError,'off-lot'):
                execution_audit.replay(f.target)

    def test_margin_age_bound_with_stalled_wall_clock(self):
        for times,committed in [([0,0,4_500_000_001,4_500_000_001],False),
                                ([0,0,0,1000,1_500_000_001],True),
                                ([0,0,4_400_000_000,4_400_000_001,4_500_000_001],True)]:
            with self.subTest(times=times),account() as f:
                with patch.object(gw.time,'monotonic_ns',side_effect=times):
                    if committed:
                        self.assertEqual(f.tick()['state'],'rejected')
                    else:
                        with self.assertRaises(gw.GuardError):
                            f.tick()
                self.assertFalse(f.sdk.orders)
                with closing(sqlite3.connect(f.target)) as db:
                    self.assertEqual(db.execute('SELECT count(*) FROM intents').fetchone()[0],int(committed))

    def test_entry_margin_outage_and_reduction_recovery(self):
        with account() as f:
            with patch.object(f.sdk,'post',side_effect=TimeoutError('private detail')):
                with self.assertRaisesRegex(gw.GuardError,'margin unavailable'):
                    f.tick()
                self.assertFalse(f.sdk.orders)
                self.assertNotIn(b'private detail',f.target.read_bytes())
        with account() as f:
            f.tick()
            with patch.object(f.sdk,'post',side_effect=TimeoutError) as endpoint:
                self.assertEqual(f.tick(flatten=True)['state'],'filled')
                self.assertEqual(f.tick()['state'],'flat')
                endpoint.assert_not_called()

    def test_loss_observed_before_unavailable_margin_or_book_cannot_rebound(self):
        with account() as f:
            original=f.sdk.user_state
            seen=0
            def dip(owner):
                nonlocal seen
                seen+=1
                result=original(owner)
                if seen==2:
                    result['marginSummary'].update(accountValue='498.90',totalRawUsd='498.90')
                return result
            with patch.object(f.sdk,'user_state',side_effect=dip),patch.object(
                    f.sdk,'post',side_effect=TimeoutError) as endpoint:
                with self.assertRaisesRegex(gw.GuardError,'risk stop'):
                    f.tick()
                endpoint.assert_not_called()
            self.assertEqual(f.tick()['halt'],'testnet loss limit')
            self.assertFalse(f.sdk.orders)
            report=execution_audit.replay(f.target,check_guard=True)
            self.assertEqual(report['halt'],'testnet loss limit')

    def test_slow_sqlite_reservation_aborts_before_attempt_is_consumed(self):
        with account() as f:
            original=execution_guard.Witness.write
            asset=f.sdk.post
            def slow_asset(*args):
                f.advance(4400)
                return asset(*args)
            @contextmanager
            def delay(witness,db,**options):
                with original(witness,db,**options):
                    if options.get('opening'):
                        f.advance(4550)
                    yield
            with patch.object(f.sdk,'post',side_effect=slow_asset),patch.object(
                    execution_guard.Witness,'write',delay):
                with self.assertRaisesRegex(gw.GuardError,'deadline'):
                    f.tick()
            self.assertFalse(f.sdk.orders)
            report=execution_audit.replay(f.target,check_guard=True)
            self.assertIsNone(report['owner_entry_number'])
            self.assertEqual(report['orders'],[])
            self.assertFalse(report['host_guard']['awaiting_flat_observation'])

    def test_replayed_expiry_includes_observed_elapsed_time(self):
        with account() as f:
            f.tick()
            with closing(sqlite3.connect(f.target)) as db,db:
                change="json_set(plan,'$.entry_clock.reserved_ns',3000000000)"
                db.execute('UPDATE intents SET plan='+change)
                db.execute("UPDATE events SET detail=(SELECT plan FROM intents) WHERE kind='intent'")
            with self.assertRaisesRegex(gw.GuardError,'deadline'):
                execution_audit.replay(f.target)


class ExactLots(unittest.TestCase):
    def setUp(self):
        self.f=f=test_reconciliation.Reconciliation()
        self.addCleanup(f.doCleanups)
        f.setUp()

    def test_off_lot_partial_cannot_settle_or_trigger_an_impossible_reduction(self):
        f=self.f
        f.exchange.size='0.000005'
        self.assertEqual(f.send()['state'],'uncertain')
        for _ in range(2):
            self.assertEqual(f.send()['state'],'uncertain')
            with self.assertRaisesRegex(gw.GuardError,'outstanding'):
                f.send('again')
        self.assertEqual(len(f.exchange.orders),1)
        with f.session() as session:
            self.assertEqual(session.pending(),['entry'])
            self.assertFalse(session.db.execute("SELECT 1 FROM events WHERE kind IN ('partial','filled')").fetchall())

    def test_two_bad_fills_cannot_sum_to_a_valid_lot(self):
        f=self.f
        fill=f.delayed()
        f.exchange.fills=[dict(fill,sz='0.000005'),
                          dict(fill,sz='0.000395',startPosition='0.000005',tid=45)]
        self.assertEqual(f.send()['state'],'uncertain')
        f.exchange.fills=[fill]
        self.assertEqual(f.send()['state'],'filled')
        self.assertEqual(len(f.exchange.orders),1)

    def test_initial_off_lot_or_duplicate_position_is_not_valid_for_reduction(self):
        f=self.f
        f.exchange.position='0.000405'
        with self.assertRaisesRegex(gw.GuardError,'off-lot'):
            f.send(size='-0.00040',reduce=True)
        f.exchange.position='0.00020'
        state=f.exchange.user_state(test_gateway.ACCOUNT)
        state['assetPositions']*=2
        with patch.object(f.exchange,'user_state',return_value=state),self.assertRaisesRegex(
                gw.GuardError,'ambiguous'):
            f.send(size='-0.00040',reduce=True)
        self.assertFalse(f.exchange.orders)
        with f.session() as session:
            self.assertFalse(session.pending())

    def test_open_off_lot_quantity_is_not_authentication_to_cancel(self):
        f=self.f
        f.exchange.status='open'
        self.assertEqual(f.send()['state'],'open')
        f.exchange.orders[0]['sz']='0.000395'
        with f.session() as session:
            self.assertEqual(session.cancel('entry')['state'],'uncertain')
            self.assertEqual(session.pending(),['entry'])
        self.assertFalse(f.exchange.cancelled)

