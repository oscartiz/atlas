"""No SDK, connections or wallets. Negative checks for dispatch and replay."""
from contextlib import closing
from copy import deepcopy
import json
import sqlite3
import unittest
from unittest.mock import Mock

import execution_audit as audit
from gateway import GuardError, TESTNET
from tests.test_margin_hold import account
from tests.test_gateway import NOW
from testnet_wire import Session, action


class Transport(unittest.TestCase):
    def setUp(self):
        self.sender = Mock()
        self.guard = Mock()
        self.url = TESTNET + '/exchange'
        self.client = Session(self.sender, self.url)
        self.plan = dict(coin='ETH', instrument=dict(asset=4,digits=4), cloid='0x'+'b'*32,
                         qty='-0.0100',price='1532.40',reduce_only=True)
        self.body = dict(action=action(self.plan,False), vaultAddress=None, nonce=NOW,
                         signature=None, expiresAfter=NOW+5000)

    def permit(self):
        return self.client.authorize(self.body['action'], self.body['expiresAfter'], self.guard)

    def send(self, body=None, url=None):
        return self.client.post(url or self.url, json=body or self.body, timeout=6)

    def test_only_one_shot_even_if_transport_raises_same_error_class(self):
        self.sender.post.side_effect = GuardError('downstream error')
        with self.assertRaises(GuardError):
            self.send()
        with self.permit() as permission:
            with self.assertRaisesRegex(GuardError,'downstream error'):
                self.send()
            self.assertTrue(permission.used)
            self.assertFalse(permission.denied)
            with self.assertRaisesRegex(GuardError,'duplicate'):
                self.send()
            self.assertFalse(permission.denied)
        with self.assertRaises(GuardError):
            self.send()
        self.sender.post.assert_called_once()
        self.guard.assert_called_once()

    def test_wrong_target_payload_and_numeric_types(self):
        for key,val in [('vaultAddress','x'),('expiresAfter',NOW+4999),('nonce',True),
                        ('other',None),('action',action(self.plan,True))]:
            with self.subTest(key=key),self.permit() as permission:
                with self.assertRaises(GuardError):
                    self.send(dict(self.body,**{key:val}))
                self.assertTrue(permission.denied)
        for key,val in [('b',0),('r',1),('s','0.01 '),('p',1532.4),('t',{'limit':{'tif':'Gtc'}})]:
            body=deepcopy(self.body)
            body['action']['orders'][0][key]=val
            with self.subTest(key=key),self.permit(),self.assertRaises(GuardError):
                self.send(body)
        with self.permit(),self.assertRaises(GuardError):
            self.send(url=self.url+'/other')
        self.sender.post.assert_not_called()
        self.guard.assert_not_called()

    def test_request_is_detached_from_mutations_during_the_last_check(self):
        def mutate(nonce, attempt):
            self.body['action']['orders'][0].update(b=True,r=False)
            self.body['nonce']=NOW+1
        self.guard.side_effect=mutate
        with self.permit():
            self.send()
        sent=self.sender.post.call_args.kwargs['json']
        self.assertEqual(sent['nonce'],NOW)
        self.assertEqual(sent['action']['orders'],[dict(a=4,b=False,s='0.01',p='1532.4',
                           r=True,c=self.plan['cloid'],t={'limit':{'tif':'Ioc'}})])

    def test_cancel_only_by_original_instrument_and_client_id(self):
        original = action(self.plan,True)
        self.body['action']=original
        self.assertEqual(original,{'type':'cancelByCloid',
                                  'cancels':[dict(asset=4,cloid=self.plan['cloid'])]})
        for key,val in [('asset',1),('cloid','0x'+'a'*32)]:
            body=deepcopy(self.body)
            body['action']['cancels'][0][key]=val
            with self.permit(),self.assertRaises(GuardError):
                self.send(body)
        self.sender.post.assert_not_called()


class ExecutionReplay(unittest.TestCase):
    def test_offline_replay_rejects_backdated_previously_accepted_balance(self):
        with account() as f:
            f.tick()
            f.advance(1000)
            f.tick()
            with closing(sqlite3.connect(f.target)) as db, db:
                key, body=db.execute("SELECT id,detail FROM events WHERE kind='equity' "
                                     "ORDER BY id DESC LIMIT 1").fetchone()
                db.execute("UPDATE events SET detail=? WHERE id=?",
                           (json.dumps(dict(json.loads(body),account_ms=NOW-1)),key))
            with self.assertRaisesRegex(GuardError,'account clock regressed'):
                audit.replay(f.target)

    def test_no_flat_confirmation_using_a_previous_balance_after_regression(self):
        events=[dict(id=1,kind='equity',detail=json.dumps(dict(account_ms=NOW))),
                dict(id=2,kind='stop'),
                dict(id=3,kind='account_regression',detail=json.dumps(
                     dict(stage='poll',account_ms=NOW-1,through=NOW))),
                dict(id=4,kind='confirmed_flat',detail=json.dumps(dict(account_ms=NOW)))]
        with self.assertRaisesRegex(GuardError,'flat time'):
            audit._account_clock(events,[events[1]])

    def test_order_and_cancel_reservations_are_bound_to_one_order(self):
        intent=dict(ref='one',ts=NOW,cloid='cid',plan=json.dumps(dict(expiry=NOW+2000)))
        def evt(kind,**fields):
            return dict(ref='one',kind=kind,detail=json.dumps(fields))
        order=evt('sdk_reservation',action='order',nonce=NOW,expiry=NOW+2000,
                  cloid='cid',start=NOW)
        cancel=dict(action='cancelByCloid',nonce=NOW+1,expiry=NOW+5000,cloid='cid',start=NOW)
        begin=[evt('intent'),order,evt('cancel_intent')]
        audit._sdk_reservations(begin+[evt('sdk_reservation',**cancel)],[intent])
        for bad in [dict(nonce=NOW),dict(nonce=True),dict(cloid='other'),dict(start=NOW+2),
                    dict(expiry=NOW+5001),dict(action='order'),dict(extra='invalid')]:
            with self.subTest(bad=bad),self.assertRaises(GuardError):
                audit._sdk_reservations(begin+[evt('sdk_reservation',**{**cancel,**bad})],[intent])
        with self.assertRaises(GuardError):
            audit._sdk_reservations(begin[:2]+[order],[intent])

