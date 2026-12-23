"""Replay delayed quotes and interrupted holds against a disposable exchange."""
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
from decimal import Decimal as D
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import execution_audit
from execution_drill import check
import gateway
from history import EVIDENCE, digest
import journal
import paper
import rehearsal as r
import supervisor
from tests.test_gateway import ACCOUNT, NOW
from tests.test_paper import proposal, book
from tests.test_settlement import Ledger

PROOF = EVIDENCE/'hold-drill.json'
CASES = {
    'expiry': 'paper veto',
    'funding': 'paper veto',
    'late_payment': 'paper veto',
    'operator': 'operator stop',
    'short': 'paper emergency stop',
    'ledger': 'paper veto',
    'partial': 'operator stop',
    'disconnected': 'operator stop',
    'heartbeat': 'monitor unavailable',
    'elapsed': 'supervisor time limit',
    'late_account': 'stale holding snapshot',
    'older_book': 'holding book clock regressed',
    'commit': 'operator stop',
}


def run_case(folder, case):
    boundary = case in ('funding','late_payment')
    start = NOW-2000 if boundary else NOW
    target = folder/'orders.db'
    source = folder/'paper.sqlite3'
    stop = folder/'STOP_TESTNET'
    side = 'short' if case=='short' else 'long'
    forecast = proposal(start,-.15 if side=='short' else .15)
    model = forecast['Example']
    del model['id']
    model['id'] = digest(model)[:16]
    with closing(journal.connect(folder)) as db:
        paper.apply(db,start,forecast,book(start,50000),{},None,start)
    permit = r.Approval(ACCOUNT,start,model['id'],'BTC',side,start+20_000)
    api = Ledger(target,start)
    api.partial_exit = case=='partial'
    injected = None
    elapsed = 0
    cycles = []
    original_book = api.l2_snapshot
    original_event = r._Session._event
    original_cycle = r._Session.cycle

    def advance(seconds):
        api.account_time += round(seconds*1000)
        api.book_time = api.account_time
        check(len(cycles)<30 and api.account_time-start<=120_000,'unbounded polling')
        if case=='disconnected' and stop.exists():
            stop.unlink()  # recovery must remember the marker without rereading it
        if boundary and not api.payments and api.account_time>=NOW and D(api.position):
            api.payments.append(dict(time=NOW,hash='0x'+'a'*64,
                delta=dict(type='funding',coin='BTC',szi=api.position,
                           fundingRate='0.00002',usdc=str(-D(api.position)))))

    def quote(coin):
        nonlocal injected,elapsed
        # First allow a healthy poll. Intervene only during the next holding read.
        if (not boundary and case not in ('expiry','commit') and injected is None and
                len(api.orders)==1 and len(cycles)==2):
            injected = api.account_time-start
            if case in ('operator','partial','disconnected'):
                stop.touch()
                if case=='disconnected':
                    raise TimeoutError('synthetic outage')
            elif case=='short':
                (folder/'operator-stop').touch()
            elif case=='ledger':
                with closing(journal.connect(folder)) as db:
                    journal.stop(db)
            elif case=='elapsed':
                elapsed = r.MAX_HOLD
            elif case=='late_account':
                advance(10.001)
            elif case=='older_book':
                return dict(original_book(coin),time=start+5019)
        return original_book(coin)

    def event(session, ref, kind, detail):
        nonlocal injected
        original_event(session,ref,kind,detail)
        if case=='commit' and kind=='hold_check' and len(cycles)==2:
            injected = api.account_time-start
            stop.touch()

    def cycle(session, flatten):
        before = api.account_time-start
        try:
            outcome = original_cycle(session,flatten)
        except TimeoutError:
            cycles.append(dict(start_ms=before,end_ms=api.account_time-start,state='offline'))
            raise
        cycles.append(dict(start_ms=before,end_ms=api.account_time-start,state=outcome['state']))
        return outcome

    def monitor(_):
        return case!='heartbeat' or injected is None

    def funding(*_):
        return [dict(item,time=NOW+50) for item in api.payments]

    with ExitStack() as stack:
        stack.enter_context(patch('execution_guard.ROOT',folder/'guards'))
        stack.enter_context(patch('socket.socket.connect',side_effect=AssertionError('network forbidden')))
        stack.enter_context(patch('subprocess.run',side_effect=AssertionError('Keychain forbidden')))
        stack.enter_context(patch.object(gateway,'_connect',return_value=(api,str)))
        stack.enter_context(patch.object(gateway,'_ms',side_effect=lambda:api.account_time))
        stack.enter_context(patch.object(supervisor.time,'monotonic',
                            side_effect=lambda:(api.account_time-start+elapsed)/1000))
        stack.enter_context(patch.object(supervisor.time,'sleep',side_effect=advance))
        stack.enter_context(patch.object(api,'l2_snapshot',side_effect=quote))
        stack.enter_context(patch.object(r._Session,'_event',event))
        stack.enter_context(patch.object(r._Session,'cycle',cycle))
        if case=='late_payment':
            stack.enter_context(patch.object(api,'user_funding_history',side_effect=funding))
        result = supervisor._drive(permit,source,target,consent=supervisor.CONSENT,
                    controller_consent=r.CONSENT,gateway_consent=gateway.CONSENT,monitor=monitor)
        review = execution_audit.replay(target,check_guard=True)
    with closing(sqlite3.connect(target)) as db:
        stops = [t-start for t, in db.execute("SELECT ts FROM events WHERE kind='stop'")]
    check(result.get('flat_confirmed') and result['halt']==review['halt']==CASES[case] and
          not review['pending'] and not D(review['last_recorded_position']) and
          not D(api.position) and len(stops)==1,'missing stop or unresolved position')
    check([o['reduceOnly'] for o in api.orders]==[False,True]+[True]*(case=='partial') and
          len(api.fills)==len(api.orders),'unexpected order or fill count')
    check(all(o['side']!=api.orders[0]['side'] for o in api.orders[1:]) and
          sum(D(f['sz']) for f in api.fills[1:])==D(api.fills[0]['sz']),'incorrect reductions')
    check(review['accounting']==result['accounting'],'offline accounting differs')
    if case=='late_payment':
        check(result['accounting']==dict(state='review_required',reason='funding and fills overlap'),
              'ambiguous funding accepted')
    else:
        check(result['accounting']['state']=='reconciled' and
              D(result['accounting']['unexplained'])==0,'balance not reconciled')
    if boundary or case=='expiry':
        check(stops==[2000 if boundary else 90001],'late wake-up')
    else:
        check(injected==10020 and cycles[1]['state']=='holding' and
              cycles[2]['state']==('offline' if case=='disconnected' else
                                  'partial' if case=='partial' else 'filled'),
              'missed same-poll intervention')
    check(review['hold_checks']==sum(c['state']=='holding' for c in cycles)+(case=='commit'),
          'incorrect hold evidence')
    return dict(case=case,side=side,intervention_ms=injected,stop_ms=stops[0],
                halt=result['halt'],hold_checks=review['hold_checks'],cycles=cycles,
                orders=[dict(at_ms=o['timestamp']-start,reduce_only=o['reduceOnly'],
                             side='buy' if o['side']=='B' else 'sell',size=f['sz'])
                        for o,f in zip(api.orders,api.fills)],
                flat=result['flat_confirmed'],accounting=result['accounting'])


def run():
    rows=[]
    for case in CASES:
        with TemporaryDirectory(prefix='atlas-hold-') as root:
            row=run_case(Path(root).resolve(),case)
        print(case,row['stop_ms'],row['halt'],row['accounting']['state'],flush=True)
        rows.append(row)
    return dict(synthetic=True,network=False,signed=False,approved_for_trading=False,
                paper_hours=0,coin='BTC',cases=rows)


if __name__=='__main__':
    if sys.argv[1:] not in ([],['record']):
        raise SystemExit('usage: python3 -B hold_drill.py [record]')
    proof=run()
    if sys.argv[1:]:
        with PROOF.open('x') as out:
            out.write(json.dumps(proof,indent=2)+'\n')
    else:
        check(proof==json.loads(PROOF.read_text()),'holding exercise differs')
