"""Final supervised heartbeat against synthetic clocks and the real SDK serializer."""
from contextlib import closing
from importlib.util import find_spec
import unittest
from unittest.mock import patch

import execution_audit
import gateway
from history import digest
import journal
import paper
import rehearsal
from tests import test_sdk_roundtrip
from tests.test_gateway import ACCOUNT, NOW
from tests.test_paper import book, proposal


@unittest.skipUnless(find_spec("hyperliquid"), "optional SDK absent")
class LastSignal(unittest.TestCase):
    def setUp(self):
        self.sdk=test_sdk_roundtrip.SDKRoundTrip()
        self.addCleanup(self.sdk.doCleanups)
        self.sdk.setUp()

    def exercise(self, stamp, clock, *, after_check=False, revoke=False, valid=False):
        sdk=self.sdk
        sdk.clock=clock
        path=sdk.path.parent
        forecasts=proposal(stamp)
        model=forecasts['Example']
        del model['id']
        model['id']=digest(model)[:16]
        with closing(journal.connect(path)) as db:
            paper.apply(db,stamp,forecasts,book(stamp,50000),{},None,stamp)
        approval=rehearsal.Approval(ACCOUNT,stamp,model['id'],'BTC','long',clock+20_000)
        callbacks=[]
        original=rehearsal._Session._entry_blocked
        def heartbeat(kind):
            callbacks.append(kind)
            if kind=='cycle':
                if revoke:
                    with closing(journal.connect(path)) as db:
                        journal.stop(db)
                elif not after_check:
                    sdk.clock+=200
            return True
        def last_marker(session):
            if after_check and callbacks[-1:]==['cycle']:
                sdk.clock+=200
            return original(session)
        with patch.object(rehearsal._Session,'_entry_blocked',last_marker), rehearsal._session(
                approval,path/'paper.sqlite3',sdk.path,consent=rehearsal.CONSENT,
                gateway_consent=gateway.CONSENT,monitor=heartbeat) as session:
            result=session.cycle(False)
        self.assertEqual(callbacks,['entry','cycle'])
        self.assertEqual(sdk.calls.count('order'),int(valid))
        self.assertEqual(result['state'],'filled' if valid else 'rejected')
        self.assertEqual(sdk.sign.call_count,1)
        recorded=execution_audit.replay(sdk.path,check_guard=True)
        self.assertEqual(recorded['pending'],[])
        self.assertEqual(recorded['fills'],int(valid))
        self.assertEqual(recorded['transport']['reservations'],1)
        held=recorded['transport']['withheld']
        self.assertEqual([x['stage'] for x in held],
                         [] if valid else ['deadline' if after_check else 'authority'])

    def test_cancel_cannot_reuse_an_order_nonce_after_restart(self):
        sdk=self.sdk
        sdk.outcome='open'
        with sdk.session() as client:
            self.assertEqual(sdk.buy(client)['state'],'open')
        # Simulate a clock rollback to the opening nonce while the venue
        # order time is still within the gateway's one-second skew allowance.
        sdk.clock=NOW
        with sdk.session() as client:
            outcome=client.cancel('buy')
            self.assertEqual((outcome['state'],outcome['stage']),('uncertain','reservation'))
            self.assertEqual(client.pending(),['buy'])
        self.assertNotIn('cancelByCloid',sdk.calls)
        sdk.clock+=1000
        with sdk.session() as client:
            self.assertEqual(client.cancel('buy')['state'],'canceled')
        self.assertEqual(sdk.calls.count('cancelByCloid'),1)
        self.assertEqual(sdk.calls.count('order'),1)

    def test_heartbeat_crosses_new_funding_hour(self):
        self.exercise(NOW-100,NOW-100)

    def test_heartbeat_crosses_max_signal_age(self):
        self.exercise(NOW,NOW+89900)

    def test_heartbeat_revokes_approval_via_paper_halt(self):
        self.exercise(NOW,NOW+1000,revoke=True)

    def test_new_hour_after_latest_read(self):
        self.exercise(NOW-100,NOW-100,after_check=True)

    def test_expiration_after_latest_read(self):
        self.exercise(NOW,NOW+89900,after_check=True)

    def test_boundary_inclusive_at_ninety_seconds(self):
        self.exercise(NOW,NOW+89800,valid=True)

