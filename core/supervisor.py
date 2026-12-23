"""Optional bounded TESTNET session. Operator presence and explicit consent required.

Not imported by Atlas paper services. No CLI, account discovery, background thread
or restart daemon. A caller may resume the same journal after interruption.
"""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import closing
import sqlite3
import time
from pathlib import Path

import gateway as gw
import rehearsal as r
import execution_audit
import execution_guard
import owner_budget
import settlement

CONSENT = 'AUTHORIZE BOUNDED SUPERVISED TESTNET POLLING AND EXIT RECOVERY'
POLL_S = 5
RECOVERY_S = 120
EXIT_REQUESTS = r.EXIT_REQUESTS


def _state(permit, source, target):
    if not target.exists() or not target.stat().st_size:
        return None
    # An interrupted SQLite commit can require hot-journal recovery on open.
    with closing(sqlite3.connect(target.as_uri()+'?mode=rw',uri=True,timeout=1)) as db:
        db.execute('BEGIN')
        owner = db.execute('SELECT account FROM owner').fetchall()
        gw._require(owner==[(permit.owner,)],'testnet owner mismatch')
        row = db.execute('SELECT approval,origin,halt FROM rehearsal WHERE id=1').fetchone()
        gw._require(row and row[:2]==(r.canonical(r.asdict(permit)),str(source)),
                    'approval or paper source changed')
        orders = db.execute('SELECT ref,opening,state FROM intents ORDER BY rowid').fetchall()
        return dict(halt=row[2],exit_count=sum(1 for _,opening,_ in orders if not opening),
                    entered=any(opening for _,opening,_ in orders),
                    pending=[ref for ref,_,status in orders if status not in gw.TERMINAL])


def _attention(reason):
    """Review is a nonterminal condition. Never imply that the venue is flat."""
    return dict(state='review_required',flat_confirmed=False,reason=reason)


def _report_flat(gateway,result):
    gw._require(not gateway.pending(), 'uncertain intent')
    snap = gateway.flat_snapshot
    with gateway._write(flat=True):
        gateway._event(r.ENTRY,'confirmed_flat',dict(result,account_ms=snap['time'],cash=str(snap['cash'])))
        flat_id = gateway.db.execute('SELECT last_insert_rowid()').fetchone()[0]
    # History reads always follow the position check. Failures here must never
    # send a new order, suppress a reduction or reuse an earlier successful audit.
    try:
        evidence = settlement.capture(gateway)
        record = dict(flat_id=flat_id,evidence=evidence)
    except Exception as exc:
        record = dict(flat_id=flat_id,error=type(exc).__name__)
    with gateway._write():
        gateway._event(r.ENTRY,'account_history',record)
    try:
        checked=execution_guard.head(gateway.db)
        accounting = execution_audit.replay(gateway.path,check_guard=True)['accounting']
        if accounting['state']=='reconciled':
            with gateway._write():
                owner_budget.confirm(gateway.db,gateway.witness.key,checked)
    except Exception:
        accounting = settlement.review('execution journal failed replay')
    return dict(result,flat_confirmed=True,accounting=accounting)


def supervise(permit:r.Approval,paper_db:Path,testnet_db:Path,*,
              consent:str,controller_consent:str,gateway_consent:str):
    """Poll one bound approval. On a loss of visibility latch an exit and reconcile.

    All three distinct consent values and the operator's existing authorization
    are required. No implicit decisions from a template, signal alone, or account.
    User interrupts propagate after attempting a local stop. Monitor the actual
    exchange for any result other than confirmed flat.
    """
    return _drive(permit,paper_db,testnet_db,consent=consent,controller_consent=controller_consent,
                  gateway_consent=gateway_consent)


def _drive(permit,paper_db,testnet_db,*,consent,controller_consent,gateway_consent,
           monitor=None,recovery_only=False):
    """The optional process monitor can only narrow the original authority."""
    gw._require(consent==CONSENT and controller_consent==r.CONSENT and gateway_consent==gw.CONSENT,
                'supervised session consent required')
    permit.validate()
    source,target = Path(paper_db).resolve(),Path(testnet_db).resolve()
    gw._require(source!=target and not (source.exists() and target.exists()
                and source.samefile(target)),'separate journals required')
    opts=dict(consent=controller_consent,gateway_consent=gateway_consent,
              monitor=monitor,recovery_only=recovery_only)
    end = time.monotonic()+r.MAX_HOLD/1000
    deadline = time.monotonic()+RECOVERY_S if recovery_only else None
    failures = 0
    reason = None
    while True:
        try:
            snapshot = _state(permit,source,target)
            if recovery_only and not (snapshot and snapshot['entered']):
                return _attention('No committed opening to recover. Check venue before any further action.')
            if monitor is not None and not monitor('connect'):
                if not snapshot:
                    return _attention('Monitor unavailable before startup.')
                reason='monitor unavailable'
            if reason:
                if snapshot is None:
                    return _attention(reason)
                r._persist_exit(permit,source,target,reason)
            if deadline is not None and time.monotonic()>=deadline:
                return _attention('Recovery time limit. Check exchange inventory and pending orders.')
            with r._session(permit,source,target,**opts) as session:
                session.closing_audit=True
                session.hold_deadline=end
                # A process may die after the venue accepts an IOC but before
                # the stop is saved. Reconciliation must not turn it into a hold.
                if session.witness.busy(session.db):
                    session.latch('unconfirmed order' if session.pending() else 'supervisor restarted')
                while True:
                    # Check before dispatch. The signed IOC also has its own expiry.
                    if monitor is not None and not monitor('cycle'):
                        session.latch('monitor unavailable')
                    stamp=time.monotonic()
                    if stamp>=end:
                        session.latch('supervisor time limit')
                    if gw._marker(session.stop):
                        session.latch('operator stop')
                    stopped=session.db.execute('SELECT halt FROM rehearsal').fetchone()[0]
                    if stopped and deadline is None:
                        deadline=stamp+RECOVERY_S
                    if deadline is not None and stamp>=deadline:
                        return _attention('Recovery time limit. Check exchange inventory and pending orders.')
                    exit_count=session.db.execute('SELECT count(*) FROM intents WHERE opening=0').fetchone()[0]
                    if exit_count>=EXIT_REQUESTS:
                        # No additional exit orders here. Confirm flat or escalate.
                        session.latch('exit request cap')
                        if session.resolve_pending() is not None:
                            # The cap is on new reduction orders. Give a delayed
                            # fill or cancel the same bounded recovery window.
                            time.sleep(POLL_S)
                            continue
                        if not session.pending() and session.info.open_orders(permit.owner)==[]:
                            pos=session.check_position(session.info.user_state(permit.owner))
                            if not pos:
                                snap = session.flat_snapshot
                                reason = session.observe(snap['cash'],snap['time'])
                                return _report_flat(session,dict(state='flat',halt=reason))
                        return _attention('Exit order cap. Reconcile remaining exposure directly.')
                    result=session.cycle(False)
                    if result['state']=='flat':
                        return _report_flat(session,result)
                    if result['state'] in ('uncertain','open'):
                        session.latch('unconfirmed order')
                        if deadline is None:
                            deadline=time.monotonic()+RECOVERY_S
                    failures=0
                    delay = POLL_S
                    if result['state']=='holding' or (result.get('ref')==r.ENTRY and
                                                       result['state'] in ('filled','partial')):
                        delay = min(delay,end-time.monotonic(),(session.hold_until-gw._ms())/1000)
                    time.sleep(max(0,delay))
        except (KeyboardInterrupt,SystemExit):
            try:
                if _state(permit,source,target):
                    r._persist_exit(permit,source,target,'supervisor interrupted')
            finally:
                raise
        except execution_guard.Conflict:
            return _attention('Journal or approval conflict. Preserve both copies and check exchange activity.')
        except (sqlite3.Error,BlockingIOError) as exc:
            return _attention(type(exc).__name__+' while accessing journal. Check active writer and exchange.')
        except Exception as exc:
            # No retry of an entry, including when visibility was lost before an ACK.
            reason = 'supervisor fault | '+type(exc).__name__
            try:
                snapshot=_state(permit,source,target)
                if not snapshot:
                    return _attention(reason)
                r._persist_exit(permit,source,target,reason)
                if not snapshot['entered']:
                    return _attention(reason)
            except Exception:
                return _attention('Unable to persist a stop. Check journal and exchange.')
            if deadline is None:
                deadline=time.monotonic()+RECOVERY_S
            if time.monotonic()>=deadline:
                return _attention(reason)
            failures += 1
            time.sleep(min(2**min(failures,4),15))
