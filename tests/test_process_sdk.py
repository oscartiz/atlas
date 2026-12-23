"""Actual SDK serialization across a child crash. No wallet, signatures or sockets."""
from contextlib import ExitStack,closing
from decimal import Decimal
from functools import partial
from importlib.util import find_spec
import json
import os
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
from execution_drill import fixture,START,ABRUPT
from tests import test_sdk_roundtrip


def _sdk_process(case,channel,args,options,recovery):
    """Record exchange state outside the controller, across two interpreters."""
    path=args[2].parent
    if not path.name.startswith('atlas-sdk-process-') or fixture(path,False)!=args:
        raise AssertionError('disposable simulation only')
    disk=path/'exchange.json'
    wires=path/'requests'
    fake=test_sdk_roundtrip.SDKRoundTrip()
    fake.clock=START
    fake.calls=[]
    fake.funding,fake.ledger,fake.history_queries=[],[],[]
    fake.drop_reply=fake.delay_fills=False
    fake.abstraction='disabled'
    fake.outcome={'open':'open','partial':'canceled'}.get(case,'filled')
    fake.position=Decimal(0)
    fake.orders,fake.fills={},[]
    if recovery:
        saved=json.loads(disk.read_text())
        fake.clock=saved['clock']+1000
        fake.position=Decimal(saved['position'])
        fake.orders,fake.fills=saved['orders'],saved['fills']
        fake.outcome='filled'
        if case=='changed_fill':
            fake.fills[0]['tid']+=5

    def store_venue():
        state=dict(clock=fake.clock,position=str(fake.position),orders=fake.orders,fills=fake.fills)
        with disk.open('w') as f:
            json.dump(state,f)
            f.flush()
            os.fsync(f.fileno())

    def transport(url,**kw):
        msg=kw['json']
        if url.endswith('/exchange'):
            action=msg['action']
            with wires.open('a') as f:
                f.write(json.dumps(action)+'\n')
            response=fake.post(url,**kw)
            store_venue()
            if not recovery and case!='changed_fill':
                os._exit(ABRUPT)
            return response
        if (not recovery and case=='changed_fill' and msg['type']=='clearinghouseState'
                and fake.fills and 'userFillsByTime' in fake.calls):
            with closing(sqlite3.connect(args[2])) as db:
                if db.execute("SELECT count(*) FROM events WHERE kind='fills_seen'").fetchone()!=(1,):
                    raise AssertionError('fill not committed before the account read')
            (path/'interruption').touch()
            os._exit(ABRUPT)
        return fake.post(url,**kw)

    def advance(seconds):
        fake.clock+=int(seconds*1000)
        if fake.clock>START+150000:
            raise RuntimeError('recovery overran simulated clock')

    with ExitStack() as stack:
        stack.enter_context(patch.object(execution_guard,'ROOT',path/'guards'))
        stack.enter_context(patch('socket.socket.connect',side_effect=AssertionError('no socket access')))
        stack.enter_context(patch.object(gateway,'_connect',side_effect=fake.connect))
        stack.enter_context(patch.object(gateway,'_ms',side_effect=lambda:fake.clock))
        stack.enter_context(patch('requests.sessions.Session.request',side_effect=AssertionError('no HTTP')))
        stack.enter_context(patch('requests.sessions.Session.post',side_effect=transport))
        fake.sign=stack.enter_context(patch('hyperliquid.exchange.sign_l1_action',return_value=None))
        # The SDK uses the system file utility during its architecture check.
        stack.enter_context(patch('subprocess.run',side_effect=AssertionError('no Keychain access')))
        stack.enter_context(patch('hyperliquid.exchange.get_timestamp_ms',side_effect=lambda:fake.clock))
        stack.enter_context(patch.object(supervisor.time,'sleep',side_effect=advance))
        stack.enter_context(patch.object(supervisor.time,'monotonic',side_effect=lambda:(fake.clock-START)/1000))
        guard._worker(channel,args,options,recovery)


@unittest.skipUnless(find_spec('hyperliquid'),'optional testnet SDK absent')
class ProcessSDK(unittest.TestCase):
    def run_session(self,case):
        self.folder=root=Path(self.enterContext(TemporaryDirectory(prefix='atlas-sdk-process-'))).resolve()
        permit,paper,target=fixture(root,True)
        self.enterContext(patch.object(execution_guard,'ROOT',root/'guards'))
        self.enterContext(patch.object(gateway,'_ms',return_value=START))
        self.enterContext(patch.object(gateway,'_connect',side_effect=AssertionError('parent connected')))
        with patch.object(guard,'_worker',partial(_sdk_process,case)):
            outcome=guard.run(permit,paper,target,consent=guard.CONSENT,
                              supervisor_consent=supervisor.CONSENT,
                              controller_consent=rehearsal.CONSENT,gateway_consent=gateway.CONSENT)
        self.assertEqual(outcome['attempts'],[{'mode':'supervised','outcome':'lost worker'},
                                             {'mode':'exit_only','outcome':'returned'}],outcome)
        self.wires=[json.loads(line) for line in (root/'requests').read_text().splitlines()]
        self.venue=json.loads((root/'exchange.json').read_text())
        self.audit=execution_audit.replay(target,check_guard=True)
        return outcome

    def test_real_serializer_preserves_partial_and_closes_only_filled_part(self):
        out=self.run_session('partial')
        self.assertTrue(out['flat_confirmed'])
        self.assertEqual(out['accounting']['state'],'reconciled')
        self.assertTrue(out['accounting']['round_trip'])
        self.assertEqual(Decimal(out['accounting']['unexplained']),0)
        self.assertEqual([x['type'] for x in self.wires],['order','order'])
        entry,reduction=[x['orders'][0] for x in self.wires]
        self.assertEqual((entry['b'],entry['r'],reduction['b'],reduction['r']),(True,False,False,True))
        self.assertNotEqual(entry['c'],reduction['c'])
        self.assertGreater(Decimal(entry['s']),Decimal(reduction['s']))
        self.assertEqual(Decimal(reduction['s']),Decimal('.0002'))
        self.assertEqual(Decimal(self.venue['position']),0)
        self.assertEqual([o['state'] for o in self.audit['orders']],['partial','filled'])

    def test_confirmed_open_order_canceled_by_exact_client_id(self):
        out=self.run_session('open')
        self.assertTrue(out['flat_confirmed'])
        self.assertEqual([x['type'] for x in self.wires],['order','cancelByCloid'])
        self.assertEqual(self.wires[0]['orders'][0]['c'],self.wires[1]['cancels'][0]['cloid'])
        self.assertFalse(out['accounting']['round_trip'])
        self.assertEqual(self.audit['orders'][0]['state'],'canceled')

    def test_restart_rejects_replaced_trade_id_in_real_sdk_reply(self):
        out=self.run_session('changed_fill')
        self.assertTrue((self.folder/'interruption').is_file())
        self.assertFalse(out['flat_confirmed'])
        self.assertEqual(len(self.wires),1)
        self.assertGreater(Decimal(self.venue['position']),0)
        self.assertEqual(self.audit['pending'],[rehearsal.ENTRY])
        self.assertEqual(self.audit['fill_conflicts'],[rehearsal.ENTRY])
        self.assertTrue(self.audit['host_guard']['awaiting_flat_observation'])
        self.assertFalse(self.audit['host_guard']['closing_audit_committed'])

