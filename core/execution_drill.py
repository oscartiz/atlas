"""Crash disposable controller processes against an isolated simulated venue."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import closing, ExitStack
from decimal import Decimal
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import execution_audit
import execution_guard
import gateway
import journal
import paper
import rehearsal
import supervisor
from history import EVIDENCE, ROOT, canonical, digest
from tests.test_gateway import ACCOUNT, NOW
from tests.test_paper import book, proposal
from tests.test_settlement import Ledger

PROOF=EVIDENCE/'execution-drill.json'
CASES=('before_send','entry_reply','entry_transaction','holding','partial_exit','final_reply')
START=NOW+100_000
ABRUPT=73


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def fixture(folder,create):
    forecasts=proposal(START,.15)
    model=forecasts['Example']
    del model['id']
    model['id']=digest(model)[:16]
    if create:
        with closing(journal.connect(folder)) as db:
            paper.apply(db,START,forecasts,book(START,50000),{},None,START)
    permit=rehearsal.Approval(ACCOUNT,START,model['id'],'BTC','long',START+20000)
    return permit,folder/'paper.sqlite3',folder/'orders.sqlite3'


class Venue(Ledger):
    """Persist venue state separately, before the caller learns of a fill."""
    FIELDS=('account_time','position','orders','fills','venue')

    def __init__(self, target, case=None):
        super().__init__(target,START)
        self.case=case
        self.partial_exit=case=='partial_exit'
        self.snapshot=target.parent/'venue.json'
        if case is None:
            state=json.loads(self.snapshot.read_text())
            for k in self.FIELDS:
                setattr(self,k,state[k])
            self.account_time+=1000
            self.book_time=self.account_time

    def save(self):
        with self.snapshot.open('w') as output:
            output.write(canonical({k:getattr(self,k) for k in self.FIELDS}))
            output.flush()
            os.fsync(output.fileno())

    def order(self,*args,**kwargs):
        if self.case=='before_send':
            self.save()
            os._exit(ABRUPT)
        reply=super().order(*args,**kwargs)
        if self.partial_exit and len(self.orders)==2:
            self.venue[-1]['status']='canceled'
        self.save()
        if ((self.case=='entry_reply' and not kwargs['reduce_only']) or
            (self.case in ('partial_exit','final_reply') and kwargs['reduce_only'])):
            os._exit(ABRUPT)
        return reply

    def query_order_by_cloid(self,owner,cloid):
        for row in self.venue:
            if row['order']['cloid']==cloid:
                return dict(status='order',order=row)
        return dict(status='unknownOid')

    def advance(self,seconds):
        if self.case=='holding':
            os._exit(ABRUPT)
        if self.case in ('partial_exit','final_reply'):
            (self.db.parent/'STOP_TESTNET').touch()
        self.account_time+=int(seconds*1000)
        self.book_time=self.account_time
        check(self.account_time<=START+150000,'Unbounded recovery')


def supervise(folder, api, args):
    original=rehearsal._Session._event
    def event(session,ref,kind,detail):
        original(session,ref,kind,detail)
        if api.case=='entry_transaction' and ref==rehearsal.ENTRY and kind=='filled':
            check(session.db.in_transaction,'Expected an open settlement transaction')
            os._exit(ABRUPT)

    with ExitStack() as stack:
        stack.enter_context(patch.object(execution_guard,'ROOT',folder/'guards'))
        stack.enter_context(patch.object(gateway,'_connect',return_value=(api,str)))
        stack.enter_context(patch('socket.socket.connect',side_effect=AssertionError('Network forbidden')))
        stack.enter_context(patch('subprocess.run',side_effect=AssertionError('Keychain forbidden')))
        stack.enter_context(patch.object(gateway,'_ms',side_effect=lambda:api.account_time))
        stack.enter_context(patch.object(rehearsal._Session,'_event',event))
        stack.enter_context(patch.object(supervisor.time,'monotonic',
                                          side_effect=lambda:(api.account_time-START)/1000))
        stack.enter_context(patch.object(supervisor.time,'sleep',side_effect=api.advance))
        return supervisor.supervise(*args,consent=supervisor.CONSENT,
                controller_consent=rehearsal.CONSENT,gateway_consent=gateway.CONSENT)


def interrupted(folder, case):
    check(folder.name.startswith('atlas-crash-') and folder.is_dir() and not any(folder.iterdir())
          and case in CASES,'Expected an empty disposable exercise')
    args=fixture(folder,True)
    result=supervise(folder,Venue(args[2],case),args)
    raise RuntimeError('Did not reach simulated interruption '+str(result))


def recover(case):
    with TemporaryDirectory(prefix='atlas-crash-') as temp:
        folder=Path(temp).resolve()
        program=('import sys,execution_drill as d; '
                 'd.interrupted(d.Path(sys.argv[1]),sys.argv[2])')
        child=subprocess.run([sys.executable,'-B','-c',program,str(folder),case],
                            cwd=ROOT,timeout=30)
        check(child.returncode==ABRUPT,'Unexpected child exit')
        args=fixture(folder,False)
        target=args[2]
        venue=Venue(target)
        with closing(sqlite3.connect(target.as_uri()+'?mode=rw',uri=True)) as db:
            before=[r[0] for r in db.execute('SELECT state FROM intents ORDER BY rowid')]
        check(before==(['filled','pending'] if case in ('partial_exit','final_reply')
                       else ['filled'] if case=='holding' else ['pending']),'Unexpected durable state')
        result=supervise(folder,venue,args)
        with patch.object(execution_guard,'ROOT',folder/'guards'):
            report=execution_audit.replay(target,check_guard=True)
        check(report['host_guard']==dict(matched=True,awaiting_flat_observation=case=='before_send',
                                        closing_audit_committed=case!='before_send'),
              'Host and controller disagree')
        directions=[x['reduceOnly'] for x in venue.orders]
        if case=='before_send':
            check(not directions and result['state']=='review_required' and not result['flat_confirmed']
                  and report['pending']==[rehearsal.ENTRY],'Unknown order guessed or resubmitted')
        else:
            check(directions==[False,True]+([True] if case=='partial_exit' else [])
                  and len({o['cloid'] for o in venue.orders})==len(venue.orders),
                  'Duplicate dispatch or unexpected exposure')
            money=report['accounting']
            check(result['flat_confirmed'] and money==result['accounting'] and
                  money['state']=='reconciled' and money['round_trip'] and not report['pending']
                  and Decimal(money['unexplained'])==0 and Decimal(venue.position)==0,
                  'Recovery accounting mismatch '+str(result))
            count=len(venue.orders)
            again=supervise(folder,venue,args)
            check(again['flat_confirmed'] and len(venue.orders)==count and
                  again['accounting']==money,'Extra order or changed settlement on replay')
        return dict(fault=case,stored_states=before,orders=len(directions),openings=directions.count(False),
                    reductions=directions.count(True),flat_confirmed=result['flat_confirmed'],
                    status=result['state'],pending=report['pending'],settlement=report['accounting']['state'],
                    fees=report['fees'],net=report['accounting'].get('net'))


def run():
    result=dict(synthetic=True,network=False,signed=False,credited_hours=0,approved_for_trading=False,
                process_exits=len(CASES),cases=[recover(c) for c in CASES])
    if PROOF.exists():
        check(json.loads(PROOF.read_text())==result,'Unexpected change in crash exercise')
    else:
        with PROOF.open('x') as out:
            out.write(json.dumps(result,indent=2)+'\n')
    return result


if __name__=='__main__':
    for row in run()['cases']:
        print(row['fault'],row['status'],row['settlement'],row['openings'],'entries',
              row['reductions'],'reductions')
