"""Exercise the margin interlock with a disposable journal and an independent fake venue."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal as D
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from execution_drill import Venue, fixture, supervise, check, ABRUPT
import execution_audit
import execution_guard
import rehearsal
from history import ROOT, EVIDENCE

PROOF=EVIDENCE/'margin-drill.json'
VETO={'cross_20x':'require 1x cross margin', 'low_capacity':'insufficient testnet capacity',
      'high_mark':'testnet budget exceeded', 'unavailable':'asset margin unavailable'}
CRASH=('settlement_mark','settlement_leverage')
SCENARIOS=tuple(VETO)+CRASH+('holding_mark','partial_close','half_lot','normal')


class Simulated(Venue):
    def __init__(self,target,scenario):
        super().__init__(target,scenario)
        self.samples=0
        self.active_reads=0
        self.partial_exit=scenario=='partial_close'
        self.next_book=False
        self.quoted=None

    def post(self,route,body):
        self.active_reads+=1
        check(not self.orders,'entry-only data read after dispatch')
        data=super().post(route,body)
        if self.case=='cross_20x':
            data['leverage']['value']=20
        if self.case=='low_capacity':
            data['availableToTrade'][1]='10'
        if self.case=='high_mark':
            data['markPx']='50700'
        if self.case=='unavailable':
            raise TimeoutError('simulated unavailable asset')
        return data

    def user_state(self,owner):
        reply=super().user_state(owner)
        if self.case=='high_mark':
            self.equity=reply['withdrawable']='354'
            reply['marginSummary'].update(accountValue='354',totalRawUsd='354')
        if not reply['assetPositions']:
            return reply
        self.samples+=1
        p=reply['assetPositions'][0]['position']
        if self.samples==1 and self.case=='settlement_leverage':
            p['leverage']['value']=20
        if ((self.samples==1 and self.case=='settlement_mark') or
                (self.samples==2 and self.case in ('holding_mark','partial_close'))):
            p['positionValue']=reply['marginSummary']['totalNtlPos']='20.30'
            self.next_book=self.samples==2
        return reply

    def l2_snapshot(self,coin):
        result=super().l2_snapshot(coin)
        if self.next_book:
            # The first quote represents $19.95 and the concurrent mark is $20.30.
            # The reduction's separate quote returns to the fixture's original prices.
            self.next_book=False
            for side,px in zip(result['levels'],('56999','57000')):
                side[0]['px']=px
            self.quoted=str(abs(D(self.position))*57000)
        return result

    def order(self,*args,**kwargs):
        result=super().order(*args,**kwargs)
        if self.case=='half_lot':
            self.position=self.fills[0]['sz']='0.000005'
            self.venue[0]['order']['sz']=self.orders[0]['sz']='0.000345'
            result['response']['data']['statuses'][0]['filled']['totalSz']=self.position
            self.save()
        return result

    def advance(self,seconds):
        if self.case=='normal' and self.samples>=2:
            (self.db.parent/'STOP_TESTNET').touch()
        super().advance(seconds)


def cut_after_stop(folder,scenario):
    check(folder.name.startswith('atlas-margin-') and not any(folder.iterdir()) and
          scenario in CRASH,'require an empty disposable test')
    args=fixture(folder,True)
    original=rehearsal._Session._settlement_observed

    def interrupt(session,state):
        original(session,state)
        check(not session.db.in_transaction and session.pending()==[rehearsal.ENTRY],
              'expected committed stop before terminal intent')
        os._exit(ABRUPT)

    with patch.object(rehearsal._Session,'_settlement_observed',interrupt):
        supervise(folder,Simulated(args[2],scenario),args)
    raise RuntimeError('missing simulated failure')


def inspect(folder,target):
    with patch.object(execution_guard,'ROOT',folder/'guards'):
        return execution_audit.replay(target,check_guard=True)


def replay(folder,scenario):
    stopped_before_restart=None
    if scenario in CRASH:
        cmd='import sys,margin_drill as m; m.cut_after_stop(m.Path(sys.argv[1]),sys.argv[2])'
        child=subprocess.run([sys.executable,'-B','-c',cmd,str(folder),scenario],cwd=ROOT,timeout=40)
        check(child.returncode==ABRUPT,'unexpected simulated worker exit')
        args=fixture(folder,False)
        report=inspect(folder,args[2])
        stopped_before_restart=report['halt']
        expected='testnet exposure limit' if scenario=='settlement_mark' else 'testnet margin policy'
        check(stopped_before_restart==expected and report['pending']==[rehearsal.ENTRY] and
              report['margin']['breaches'][0]['stage']=='settlement','lost settlement stop')
        # The original bad sample disappears on reboot. Entry margin must not be queried again.
        api=Venue(args[2])
        def unexpected(*args):
            api.queried_again=True
            raise AssertionError('unexpected margin query')
        api.post=unexpected
    else:
        args=fixture(folder,True)
        api=Simulated(args[2],scenario)
    result=supervise(folder,api,args)
    report=inspect(folder,args[2])
    legs=[o['reduceOnly'] for o in api.orders]
    audit=report['margin']
    check(report['host_guard']['matched'],'host binding failed')
    if scenario not in CRASH:
        check(api.active_reads==1,'expected exactly one opening query')
    else:
        check(not getattr(api,'queried_again',False),'margin query on recovery')
    if scenario in VETO:
        check(not legs and not result['flat_confirmed'] and not report['pending'] and
              not report['orders'] and not audit['opening'] and report['halt']==VETO[scenario],
              'rejected opening reached venue')
        outcome='entry blocked'
    elif scenario=='half_lot':
        check(legs==[False] and not result['flat_confirmed'] and
              report['pending']==[rehearsal.ENTRY] and D(api.position)==D('0.000005'),
              'invalid fill settled or repeated')
        outcome='unresolved'
    else:
        check(legs==[False,True]+([True] if scenario=='partial_close' else []) and
              result['flat_confirmed'] and report['accounting']['state']=='reconciled' and
              report['host_guard']['closing_audit_committed'] and
              D(report['accounting']['unexplained'])==0 and not D(api.position),
              'unreconciled account '+scenario+' '+str(result))
        if scenario in ('partial_close','holding_mark'):
            check(D(api.quoted)==D('19.95') and audit['breaches'][0]['stage']=='poll' and
                  audit['breaches'][0]['marked']['gross']=='20.30' and
                  report['halt']=='testnet exposure limit','ignored account exposure')
        if scenario=='partial_close':
            check(D(api.orders[-1]['origSz'])==D('0.00025'),'wrong residual')
        if stopped_before_restart:
            check(report['halt']==stopped_before_restart,'post-crash stop changed')
        if scenario=='normal':
            check(not audit['breaches'] and report['halt']=='operator stop','false positive')
        outcome='closed'
    return dict(case=scenario,outcome=outcome,entry_orders=legs.count(False),
                reduce_orders=legs.count(True),pending=report['pending'],trigger=report['halt'],
                stopped_before_restart=stopped_before_restart,margin=audit,
                book_notional_at_breach=getattr(api,'quoted',None),
                remaining_btc=str(abs(D(api.position))),flat_confirmed=result['flat_confirmed'],
                accounting=report['accounting']['state'])


def run():
    rows=[]
    for scenario in SCENARIOS:
        with TemporaryDirectory(prefix='atlas-margin-') as root:
            row=replay(Path(root).resolve(),scenario)
        print(scenario,row['outcome'],row['entry_orders'],'entries',row['reduce_orders'],'reductions',
              flush=True)
        rows.append(row)
    report=dict(synthetic=True,network=False,signed=False,approved_for_trading=False,
                paper_hours=0,cases=rows)
    if PROOF.exists():
        check(json.loads(PROOF.read_text())==report,'margin rehearsal changed')
    else:
        with PROOF.open('x') as stream:
            stream.write(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    run()

