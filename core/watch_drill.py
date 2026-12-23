"""Offline process-monitor exercises with isolated databases and a durable fake exchange."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import ExitStack,closing
from decimal import Decimal
from functools import partial
import json
import os
from pathlib import Path
import signal
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import patch

import execution_audit
import execution_guard
import gateway
import process_guard as guard
import rehearsal
import supervisor
from execution_drill import ABRUPT, START, Venue, check, fixture
from history import EVIDENCE


PROOF=EVIDENCE/'watched-recovery.json'
CASES=('normal','before_intent','before_send','entry_reply','settlement_read',
       'holding','frozen','partial_exit','final_reply','second_crash')


class Exchange(Venue):
    def advance(self,seconds):
        if self.case=='damaged_receipt' and len(self.orders)==1:
            Path(str(self.db)+'.watch').write_bytes(b'invalid')
        if self.case=='frozen':
            # No simulated ticks, no process message and no network. The parent
            # must use its own clock and wait for this worker to disappear.
            while True:
                signal.pause()
        if self.case=='normal':
            (self.db.parent/'STOP_TESTNET').touch()
        return super().advance(seconds)

    def user_state(self,owner):
        if self.case=='settlement_read' and len(self.orders)==1:
            os._exit(ABRUPT)
        return super().user_state(owner)

def _simulation(case,channel,args,options,recovery):
    """Replace every external boundary within the spawned interpreter."""
    permit,source,target=args
    folder=target.parent
    check(folder.name.startswith('atlas-watch-') and fixture(folder,False)==args and
          case in (*CASES,'damaged_receipt','orphan'),'expected a disposable simulation')
    attempt='exit_only' if recovery else 'supervised'
    with (folder/'launches').open('a') as f:
        f.write(attempt+'\n')
    if case=='before_intent' and not recovery:
        os._exit(ABRUPT)
    api=Exchange(target,None if recovery else case)
    if case=='second_crash':
        api.case='final_reply' if recovery else 'holding'
    def capture(session,ref,kind,detail):
        original(session,ref,kind,detail)
        if case=='settlement_read' and not recovery and kind=='fills_seen':
            (folder/'observed').write_text('fill observations recorded')
    original=rehearsal._Session._event
    with ExitStack() as stack:
        stack.enter_context(patch.object(execution_guard,'ROOT',folder/'guards'))
        stack.enter_context(patch.object(gateway,'_connect',return_value=(api,str)))
        stack.enter_context(patch('socket.socket.connect',side_effect=AssertionError('network disabled')))
        stack.enter_context(patch('subprocess.run',side_effect=AssertionError('Keychain disabled')))
        stack.enter_context(patch.object(rehearsal._Session,'_event',capture))
        stack.enter_context(patch.object(gateway,'_ms',side_effect=lambda:api.account_time))
        stack.enter_context(patch.object(supervisor.time,'monotonic',
                                  side_effect=lambda:(api.account_time-START)/1000))
        stack.enter_context(patch.object(supervisor.time,'sleep',side_effect=api.advance))
        guard._worker(channel,args,options,recovery)


def watched(case,args):
    target=args[2]
    with ExitStack() as stack:
        stack.enter_context(patch.object(execution_guard,'ROOT',target.parent/'guards'))
        stack.enter_context(patch.object(gateway,'_ms',return_value=START+1000))
        stack.enter_context(patch.object(gateway,'_connect',side_effect=AssertionError('parent connected')))
        if case=='frozen':
            stack.enter_context(patch.object(guard,'SILENT_SECONDS',1.5))
        return guard._watch(*args,consent=guard.CONSENT,supervisor_consent=supervisor.CONSENT,
                            controller_consent=rehearsal.CONSENT,gateway_consent=gateway.CONSENT,
                            worker=partial(_simulation,case))


def run_case(case):
    check(case in CASES,'unknown simulated interruption')
    with TemporaryDirectory(prefix='atlas-watch-') as tmp:
        folder=Path(tmp).resolve()
        args=fixture(folder,True)
        target=args[2]
        result=watched(case,args)
        venue=folder/'venue.json'
        orders=json.loads(venue.read_text())['orders'] if venue.exists() else []
        directions=[o['reduceOnly'] for o in orders]
        launches=(folder/'launches').read_text().splitlines()
        check(launches==[x['mode'] for x in result['attempts']] and launches[0]=='supervised'
              and launches.count('supervised')==1 and len(launches)<=2,
              'unexpected workers '+str(result))
        check(len(orders)==len({o['cloid'] for o in orders}) and directions.count(False)<=1,
              'duplicate dispatch')
        if case=='before_intent':
            check(not result['flat_confirmed'] and not target.exists() and len(launches)==1,
                  'retry before a durable entry '+str(result))
            again=watched(case,args)
            check(not again['flat_confirmed'] and not again['attempts'] and
                  (folder/'launches').read_text().splitlines()==launches,'unexpected second chance')
            moved=watched(case,(*args[:2],folder/'different.sqlite3'))
            check(not moved['attempts'] and not moved['flat_confirmed'] and
                  (folder/'launches').read_text().splitlines()==launches,
                  'a fresh path granted a second chance')
        elif case=='before_send':
            check(not result['flat_confirmed'] and not directions and len(launches)==2,
                  'unconfirmed dispatch should remain locked')
            with closing(sqlite3.connect(target)) as db:
                check([x[0] for x in db.execute('SELECT state FROM intents')]==['uncertain'],
                      'lost outstanding intent')
        else:
            check(directions==[False,True]+([True] if case=='partial_exit' else []),
                  'incorrect exit after '+case+' '+str(result))
            if case=='frozen':
                check(result['attempts'][0]['outcome']=='timeout','did not detect frozen worker')
            if case=='settlement_read':
                check((folder/'observed').is_file(),'missing fill observation')
                with closing(sqlite3.connect(target)) as db:
                    rows=db.execute("SELECT count(*) FROM events WHERE kind='fills_seen' AND ref=?",
                                    (rehearsal.ENTRY,)).fetchone()[0]
                    check(rows==1,'first fill was lost or duplicated')
            if case=='second_crash':
                check(not result['flat_confirmed'] and len(launches)==2,'guessed flat after double crash')
                proof=watched(case,args)
                check([x['mode'] for x in proof['attempts']]==['exit_only'] and
                      json.loads(venue.read_text())['orders']==orders,'unplanned dispatch on resumption')
            else:
                proof=result
                check(len(launches)==(1 if case=='normal' else 2),'unplanned worker count')
            with patch.object(execution_guard,'ROOT',folder/'guards'):
                audit=execution_audit.replay(target,check_guard=True)
            check(proof['flat_confirmed'] and proof['accounting']==audit['accounting'] and
                  proof['accounting']['state']=='reconciled' and not audit['pending'] and
                  Decimal(proof['accounting']['unexplained'])==0 and
                  audit['host_guard']['closing_audit_committed'] and
                  Decimal(json.loads(venue.read_text())['position'])==0,
                  'position or balance disagreement '+case+' '+str(proof))
        return dict(fault=case,attempts=result['attempts'],entry_orders=directions.count(False),
                    reduce_orders=directions.count(True),state=result['state'],
                    confirmed_flat=result['flat_confirmed'],
                    accounting=result.get('accounting',{}).get('state'),
                    subsequent_exit_only_check=case=='second_crash')


def run():
    records=[]
    for case in CASES:
        record=run_case(case)
        records.append(record)
        print(case, record['state'],record['entry_orders'],'entries',record['reduce_orders'],
              'reductions',record['accounting'],flush=True)
    report=dict(synthetic=True,network=False,signed=False,approved_for_trading=False,paper_hours=0,
                timeout_in_freeze_exercise_seconds=1.5,cases=records)
    if PROOF.exists():
        check(json.loads(PROOF.read_text())==report,'process exercise differs')
    else:
        with PROOF.open('x') as f:
            f.write(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    run()

