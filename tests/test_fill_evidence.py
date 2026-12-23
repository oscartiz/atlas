"""Reopen disposable execution journals between polls. No SDK, signing or network."""
from contextlib import closing
import json
import sqlite3
import unittest
from unittest.mock import patch

import execution_audit
import gateway
import rehearsal
from tests import test_reconciliation, test_rehearsal


def evidence(path):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        return [(kind,json.loads(detail)) for kind,detail in db.execute(
            "SELECT kind,detail FROM events WHERE kind IN ('fills_seen','fill_conflict') ORDER BY id")]


class FillRecovery(unittest.TestCase):
    def setUp(self):
        f=self.f=test_reconciliation.Reconciliation()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.api=f.exchange

    def test_commit_precedes_open_orders_and_account_reads(self):
        fill=self.f.delayed()
        def interrupt(*args):
            # A second connection must see the evidence before either read.
            self.assertEqual(evidence(self.f.path),[('fills_seen',[fill])])
            raise KeyboardInterrupt()
        for method in ('open_orders','user_state'):
            with patch.object(self.api,method,side_effect=interrupt),self.assertRaises(KeyboardInterrupt):
                self.f.send()
        self.assertEqual(self.f.send()['state'],'filled')
        self.assertEqual(evidence(self.f.path),[('fills_seen',[fill])])
        self.assertEqual(len(self.api.orders),1)

    def test_incomplete_prefix_survives_missing_page_and_accepts_late_fills(self):
        fill=self.f.delayed('A')
        first=dict(fill,sz='.0001',fee='.003')
        second=dict(fill,sz='.0003',fee='.007',tid=77,startPosition='-.0001')
        for history in ([first],[],[first]):
            self.api.fills=history
            self.assertEqual(self.f.send(size='-.0004')['state'],'uncertain')
            self.assertEqual(evidence(self.f.path),[('fills_seen',[first])])
        self.api.fills=[second,dict(reversed(list(first.items())))]
        result=self.f.send(size='-.0004')
        self.assertEqual(result['state'],'filled')
        self.assertEqual(result['fills'],[first,second])
        self.assertEqual(evidence(self.f.path),[('fills_seen',[first]),('fills_seen',[first,second])])
        self.assertEqual(len(self.api.orders),1)

    def test_capped_page_cannot_settle_or_lose_validated_fills(self):
        fill=self.f.delayed()
        self.api.fills=[fill]+[{'oid':i+100} for i in range(499)]
        self.assertEqual(self.f.send()['state'],'uncertain')
        self.assertEqual(evidence(self.f.path),[('fills_seen',[fill])])
        self.api.fills=[fill]
        self.assertEqual(self.f.send()['state'],'filled')

    def test_equal_total_does_not_authorize_replacement_trade(self):
        fill=self.f.delayed()
        self.api.fills=[dict(fill,sz='.0001')]
        self.assertEqual(self.f.send()['state'],'uncertain')
        self.api.fills=[fill]
        self.assertEqual(self.f.send()['state'],'uncertain')
        self.assertEqual(evidence(self.f.path)[-1],('fill_conflict',[fill]))
        with self.f.session() as session:
            self.assertEqual(session.pending(),['entry'])
            with self.assertRaisesRegex(gateway.GuardError,'reconcile'):
                session.submit('extra','BTC','.0004',valid_until_ms=gateway._ms()+5000,
                               reduce_only=False)
        self.assertEqual(len(self.api.orders),1)

    def test_changed_trade_id_after_account_failure_blocks_even_if_later_hidden(self):
        fill=self.f.delayed()
        with patch.object(self.api,'user_state',side_effect=TimeoutError):
            self.assertEqual(self.f.send()['state'],'uncertain')
        other=dict(fill,tid=fill['tid']+1)
        self.api.fills=[other]
        self.assertEqual(self.f.send()['state'],'uncertain')
        self.api.fills=[fill]
        self.assertEqual(self.f.send()['state'],'uncertain')
        self.assertEqual(evidence(self.f.path),[('fills_seen',[fill]),('fill_conflict',[other])])
        self.assertEqual(len(self.api.orders),1)

    def test_trade_id_cannot_retain_a_revised_fee(self):
        fill=self.f.delayed()
        with patch.object(self.api,'open_orders',side_effect=TimeoutError):
            self.assertEqual(self.f.send()['state'],'uncertain')
        changed=dict(fill,fee='.00001')
        self.api.fills=[changed]
        self.assertEqual(self.f.send()['state'],'uncertain')
        self.assertEqual(evidence(self.f.path)[-1],('fill_conflict',[changed]))


class FillAudit(unittest.TestCase):
    def setUp(self):
        f=self.f=test_rehearsal.Rehearsal()
        self.addCleanup(f.doCleanups)
        f.setUp()

    def test_supervised_conflict_survives_restart_and_offline_audit(self):
        f=self.f
        original=f.sdk.user_state
        def account(owner):
            if f.sdk.fills:
                raise KeyboardInterrupt()
            return original(owner)
        with patch.object(f.sdk,'user_state',side_effect=account),self.assertRaises(KeyboardInterrupt):
            f.tick()
        pending=execution_audit.replay(f.target,check_guard=True)
        self.assertEqual(pending['pending'],[rehearsal.ENTRY])
        self.assertEqual(pending['fill_conflicts'],[])
        with patch.dict(f.sdk.fills[0],px='50040'):
            self.assertEqual(f.tick()['state'],'uncertain')
        self.assertEqual(f.tick(flatten=True)['state'],'uncertain')
        report=execution_audit.replay(f.target,check_guard=True)
        self.assertEqual(report['pending'],[rehearsal.ENTRY])
        self.assertEqual(report['fill_conflicts'],[rehearsal.ENTRY])
        self.assertTrue(report['host_guard']['awaiting_flat_observation'])
        self.assertIsNone(report['last_confirmed_flat_ms'])
        self.assertEqual(len(f.sdk.orders),1)

    def test_missing_or_replaced_observation_fails_even_without_host_index(self):
        f=self.f
        self.assertEqual(f.tick()['state'],'filled')
        self.assertEqual(execution_audit.replay(f.target,check_guard=True)['fills'],1)
        with closing(sqlite3.connect(f.target)) as db:
            with db:
                db.execute("UPDATE events SET detail=json_set(detail,'$[0].tid',999) WHERE kind='fills_seen'")
            with self.assertRaisesRegex(gateway.GuardError,'fill evidence'):
                execution_audit.replay(f.target)
            with db:
                db.execute("DELETE FROM events WHERE kind='fills_seen'")
            with self.assertRaisesRegex(gateway.GuardError,'fill evidence'):
                execution_audit.replay(f.target)

    def test_replay_compares_each_prefix_against_the_next(self):
        f=self.f
        def incomplete(*args):
            fill=f.sdk.fills[0]
            first=dict(fill,sz='.0001',fee='.003')
            second=dict(fill,sz=str(gateway.D(fill['sz'])-gateway.D(first['sz'])),
                        fee='.007',tid=77,startPosition='.0001')
            f.sdk.fills[:]=[second,first]
            return [first]
        with patch.object(f.sdk,'user_fills_by_time',side_effect=incomplete):
            self.assertEqual(f.tick()['state'],'uncertain')
        self.assertEqual(f.tick()['state'],'filled')  # Recover entry, then reduce.
        self.assertEqual(f.tick()['state'],'flat')
        self.assertEqual(execution_audit.replay(f.target,check_guard=True)['fills'],3)
        with closing(sqlite3.connect(f.target)) as db,db:
            db.execute("""UPDATE events SET detail=json_set(detail,'$[0].fee','0.004')
                          WHERE id=(SELECT min(id) FROM events WHERE kind='fills_seen')""")
        with self.assertRaisesRegex(gateway.GuardError,'fill evidence'):
            execution_audit.replay(f.target)
