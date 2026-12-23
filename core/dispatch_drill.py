"""Replay dispatch faults with the optional SDK, disabled signing and a simulated venue."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import ExitStack, closing
from decimal import Decimal
from functools import partial
from importlib.metadata import version
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import execution_audit
from execution_drill import ABRUPT, START, check, fixture
import execution_guard
import gateway
from history import EVIDENCE, canonical
import process_guard as monitor
import rehearsal
import supervisor
from tests.test_process_sdk import _sdk_process
from tests.test_sdk_roundtrip import SDKRoundTrip
import testnet_wire as wire

PROOF = EVIDENCE / 'dispatch-drill.json'
HELD = ('stop', 'paper_stop', 'expired_quote', 'size_changed', 'extended_expiry',
        'lost_supervision')
CRASH = ('before_http', 'filled', 'partial', 'open', 'stale_position', 'stale_flat',
         'exit_changed', 'cancel_changed')
CASES = HELD + CRASH


def _worker(case, channel, args, options, recovery):
    """Only process-local fault injection. The SDK fixture forbids network, wallet and real signing."""
    folder = args[2].parent
    check(case in CASES and folder.name.startswith('atlas-sdk-process-') and
          fixture(folder, False) == args, 'requires synthetic approval')
    issue = folder / 'injected'
    clock = 0
    after_signature = False
    readings = 0
    original_info = SDKRoundTrip.info
    original_post = wire.Session.post
    original_guard = rehearsal._Session._transport_guard
    original_beat = monitor._Heartbeat.__call__

    def inject():
        with issue.open('x') as out:
            out.write(case)

    def post(client, url, *, json, timeout):
        nonlocal clock, after_signature
        action = json['action']
        after_signature = True
        if not recovery and case in HELD:
            inject()
            if case == 'stop':
                (folder / 'STOP_TESTNET').touch()
            if case == 'paper_stop':
                (folder / 'operator-stop').touch()
            if case == 'expired_quote':
                clock += 1_501_000_000
            if case == 'size_changed':
                action['orders'][0]['s'] = '0.00001'
            if case == 'extended_expiry':
                json['expiresAfter'] += 1
        if recovery and not issue.exists():
            if case == 'exit_changed':
                inject()
                action['orders'][0]['r'] = False
            elif case == 'cancel_changed':
                inject()
                action['cancels'][0]['cloid'] = '0x' + '0'*32
        return original_post(client, url, json=json, timeout=timeout)

    def authorize(session, opening):
        if opening and case == 'before_http':
            with closing(sqlite3.connect(args[2])) as db:
                check(db.execute("SELECT count(*) FROM events WHERE kind='sdk_reservation'").fetchone()
                      == (1,), 'reservation not durable')
            # The simulated venue has no order. A new worker must not use
            # this external fixture as evidence of successful cancellation.
            (folder / 'exchange.json').write_text(canonical(dict(
                clock=START, position='0', orders={}, fills=[])))
            inject()
            os._exit(ABRUPT)
        return original_guard(session, opening)

    def heartbeat(instance, kind):
        if case == 'lost_supervision' and after_signature:
            return False
        return original_beat(instance, kind)

    def info(fake, request):
        nonlocal readings
        if case=='before_http' and request['type']=='orderStatus':
            return {'status':'unknownOid'}
        reply = original_info(fake, request)
        if recovery and request['type']=='clearinghouseState' and (
                (case=='stale_position' and len(fake.orders)==1) or
                (case=='stale_flat' and len(fake.orders)==2)):
            readings += 1
            if readings == 1:
                # A settlement snapshot can be slightly ahead of local time.
                reply['time'] += 500
            if readings == 2:
                inject()
                reply['time'] = max(x['statusTimestamp'] for x in fake.orders.values()) + 50
        return reply

    outcome = {'open':'open','cancel_changed':'open','partial':'partial'}.get(case,'filled')
    with ExitStack() as stack:
        stack.enter_context(patch.object(wire.Session,'post',post))
        stack.enter_context(patch.object(rehearsal._Session,'_transport_guard',authorize))
        stack.enter_context(patch.object(monitor._Heartbeat,'__call__',heartbeat))
        stack.enter_context(patch.object(SDKRoundTrip,'info',info))
        stack.enter_context(patch.object(gateway.time,'monotonic_ns',side_effect=lambda:clock))
        _sdk_process(outcome, channel, args, options, recovery)


def run_case(case):
    check(case in CASES,'unknown fault')
    with TemporaryDirectory(prefix='atlas-sdk-process-') as directory, ExitStack() as stack:
        folder=Path(directory).resolve()
        args=fixture(folder,True)
        stack.enter_context(patch.object(execution_guard,'ROOT',folder/'guards'))
        stack.enter_context(patch.object(gateway,'_ms',return_value=START))
        stack.enter_context(patch.object(gateway,'_connect',side_effect=AssertionError('parent connection')))
        result=monitor._watch(*args,consent=monitor.CONSENT,supervisor_consent=supervisor.CONSENT,
                           controller_consent=rehearsal.CONSENT,gateway_consent=gateway.CONSENT,
                           worker=partial(_worker,case))
        audit=execution_audit.replay(args[2],check_guard=True)
        with closing(sqlite3.connect(args[2])) as db:
            events=[(k,json.loads(r)) for k,r in db.execute('SELECT kind,detail FROM events ORDER BY id')]
        reservations=[x for k,x in events if k=='sdk_reservation']
        discarded=[x for k,x in events if k=='account_regression']
        expected_veto={'stop':'authority','paper_stop':'authority','lost_supervision':'authority',
                       'expired_quote':'deadline','size_changed':'request','extended_expiry':'request',
                       'exit_changed':'request','cancel_changed':'request'}.get(case)
        checked=audit['transport']
        check(checked['reservations']==len(reservations) and checked['rejected_snapshots']==discarded
              and [x['stage'] for x in checked['withheld']]==([expected_veto] if expected_veto else []),
              'dispatch audit differs from simulated incident')
        check(bool(discarded)==(case in ('stale_position','stale_flat')) and
              len(discarded)<=1,'unexpected clock verdict')
        if case not in ('filled','partial','open'):
            check((folder/'injected').read_text()==case, 'incident not exercised')
        path=folder/'requests'
        actions=[json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        attempts=[x['outcome'] for x in result['attempts']]
        check(attempts==(['returned'] if case in HELD else ['lost worker','returned']),
              'incorrect process recovery '+str(result))
        sent=[x['orders'][0] for x in actions if x['type']=='order']
        cancels=[x['cancels'][0] for x in actions if x['type']=='cancelByCloid']
        check(not sent or (not sent[0]['r'] and all(x['r'] for x in sent[1:]) and
              len({x['c'] for x in sent})==len(sent)), 'unexpected repeated entry')
        orders=[x['state'] for x in audit['orders']]
        if case in HELD:
            check(not actions and orders==['rejected'],'entry escaped veto')
        elif case=='before_http':
            check(not actions and len(reservations)==1 and audit['pending']==[rehearsal.ENTRY]
                  and audit['host_guard']['awaiting_flat_observation'],'lost uncertain intent')
        elif case in ('open','cancel_changed'):
            check(len(sent)==1 and cancels==[dict(asset=0,cloid=sent[0]['c'])]
                  and orders==['canceled'],'incorrect cancellation')
        else:
            check(len(sent)==2 and not cancels and sent[0]['b'] and not sent[1]['b'] and
                  sent[1]['s']==('0.0002' if case=='partial' else sent[0]['s']),
                  'incorrect exit')
            check(orders==(['filled','rejected','filled'] if case=='exit_changed' else
                  ['partial' if case=='partial' else 'filled','filled']),'unexpected fill path')
        settled=case!='before_http'
        check(result['flat_confirmed'] is settled and
              bool(audit['last_confirmed_flat_ms']) is settled and
              audit['host_guard']['closing_audit_committed'] is settled and
              (audit['accounting']['state']=='reconciled') is settled,'incorrect finality '+str(result))
        if settled:
            check(Decimal(audit['accounting']['unexplained'])==0,'unexplained balance')
        return dict(case=case,workers=len(attempts),order_results=orders,attempts=attempts,
                    reservations=len(reservations),simulated_requests=len(actions),
                    entered=bool(sent),cancellations=len(cancels),reductions=max(0,len(sent)-1),
                    rejected_snapshots=discarded,stage=result['state'],stop=audit['halt'],
                    pending=audit['pending'],flat_confirmed=settled,
                    accounting=audit['accounting']['state'],net=audit['accounting'].get('net'))


def run(record=False):
    sdk=version('hyperliquid-python-sdk')
    check(sdk=='0.24.1','requires the pinned optional SDK')
    items=[]
    for case in CASES:
        item=run_case(case)
        items.append(item)
        print(case,item['order_results'],item['accounting'],flush=True)
    proof=canonical(dict(sdk=sdk,network=False,signed=False,orders_sent=0,paper_hours=0,
                         approved_for_trading=False,cases=items))
    if record:
        with PROOF.open('x') as out:
            out.write(proof)
    else:
        check(PROOF.read_text()==proof,'results changed')


if __name__=='__main__':
    if sys.argv[1:] not in ([],['record']):
        raise SystemExit('usage: python3 -B dispatch_drill.py [record]')
    run(len(sys.argv)>1)

