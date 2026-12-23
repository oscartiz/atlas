"""Opt-in supervised testnet process monitoring. No CLI or unattended service."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import contextmanager
from dataclasses import asdict
from decimal import Decimal
import fcntl
import json
import multiprocessing
import os
from pathlib import Path
import signal
from time import monotonic

import execution_audit
import execution_guard
import gateway
from history import canonical, digest
import rehearsal
import supervisor


CONSENT='AUTHORIZE A WATCHED TESTNET WORKER AND ONE EXIT-ONLY RECOVERY PROCESS'
# One slow API call must not cause a competing writer. Only a fully reaped
# process can be replaced. Setup includes a potentially slow Keychain prompt.
SETUP_SECONDS=65
SILENT_SECONDS=45
REPLY_SECONDS=1
JOIN_SECONDS=3
MAX_MESSAGE=8192


class _Record:
    def __init__(self,path,data):
        self.path,self.data=path,data

    def verify(self):
        opened=os.fstat(self.stream.fileno())
        execution_guard.require((opened.st_dev,opened.st_ino)==execution_guard.Witness.identity(self.path)
                                and opened.st_uid==os.getuid() and opened.st_mode&0o077==0
                                and opened.st_size==len(self.data) and
                                os.pread(self.stream.fileno(),len(self.data),0)==self.data,
                                'testnet monitor receipt changed')

    @contextmanager
    def lock(self):
        flags=os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK
        try:
            fd=os.open(self.path,flags|os.O_CREAT|os.O_EXCL,0o600)
            fresh=True
        except FileExistsError:
            fd=os.open(self.path,flags)
            fresh=False
        with os.fdopen(fd,'r+b',buffering=0) as stream:
            self.stream=stream
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if fresh:
                execution_guard.require(stream.write(self.data)==len(self.data),'partial monitor receipt')
                os.fsync(fd)
                folder=os.open(self.path.parent,os.O_RDONLY)
                try:
                    os.fsync(folder)
                finally:
                    os.close(folder)
            self.verify()
            yield fresh


class _Receipt:
    """Consume the opportunity both by approval and by path before startup."""
    def __init__(self,permit,source,target):
        data=(canonical(dict(version=1,scope='testnet',approval=digest(asdict(permit)),
                         paths=digest([str(source),str(target)])))+'\n').encode()
        self.path=Path(str(target)+'.watch')
        self.local=_Record(self.path,data)
        self.host=_Record(execution_guard.watch_path(permit),data)

    def verify(self):
        self.host.verify()
        self.local.verify()

    @contextmanager
    def lock(self):
        folder=self.host.path.parent
        folder.mkdir(mode=0o700,parents=True,exist_ok=True)
        execution_guard.require(not folder.is_symlink() and folder.is_dir()
                                and folder.stat().st_uid==os.getuid()
                                and not folder.stat().st_mode&0o077,'unsafe monitor directory')
        with self.host.lock() as fresh:
            execution_guard.require(self.path.exists()!=fresh,'monitor receipts disagree')
            with self.local.lock() as new_path:
                execution_guard.require(fresh==new_path,'monitor registration changed')
                yield fresh


class _Heartbeat:
    """Synchronous supervision checks. Losing the monitor is irreversible."""
    def __init__(self,channel):
        self.channel=channel
        self.lost=False

    def __call__(self,kind):
        if self.lost:
            return False
        try:
            self.channel.send_bytes(kind.encode('ascii'))
            if self.channel.poll(REPLY_SECONDS) and self.channel.recv_bytes(8)==b'ok':
                return True
        except (EOFError,OSError,ValueError):
            pass
        self.lost=True
        return False


def _worker(channel,args,options,recovery):
    # Process arguments contain the public approval and paths, never wallet material.
    if multiprocessing.parent_process() is not None:
        # The foreground parent handles Ctrl-C by withdrawing the heartbeat.
        signal.signal(signal.SIGINT,signal.SIG_IGN)
    with channel:
        try:
            outcome=supervisor._drive(*args,**options,monitor=_Heartbeat(channel),recovery_only=recovery)
            data=canonical(outcome).encode()
            if len(data)<MAX_MESSAGE:
                channel.send_bytes(b'='+data)
        except (Exception,KeyboardInterrupt,SystemExit):
            # Never return SDK errors, account data or stack traces over IPC.
            return


def _reap(process):
    """Stop only the child created by this call. Never signal a PID from disk."""
    if process.is_alive():
        process.terminate()
    process.join(JOIN_SECONDS)
    if process.is_alive():
        process.kill()
        process.join(JOIN_SECONDS)
    if process.exitcode is None:
        raise RuntimeError('controller still running, no takeover possible')


def _attempt(args,options,receipt,recovery,worker):
    """Return a result only after child exit and a complete outcome message."""
    context=multiprocessing.get_context('spawn')
    parent,child=context.Pipe(duplex=True)
    process=context.Process(target=worker,args=(child,args,options,recovery),
                            name='atlas-testnet-exit' if recovery else 'atlas-testnet-controller')
    start=monotonic()
    deadline=start+supervisor.RECOVERY_S+(0 if recovery else rehearsal.MAX_HOLD/1000)
    quiet=start+SETUP_SECONDS
    acknowledged=False
    with parent,child:
        try:
            process.start()
            child.close()
            while True:
                left=min(deadline,quiet)-monotonic()
                if left<=0 or not parent.poll(left):
                    return None,'timeout'
                try:
                    msg=parent.recv_bytes(MAX_MESSAGE)
                except (EOFError,OSError):
                    return None,'lost worker'
                if monotonic()>=min(deadline,quiet):
                    return None,'timeout'
                receipt.verify()
                if msg.startswith(b'='):
                    result=json.loads(msg[1:])
                    process.join(JOIN_SECONDS)
                    if process.exitcode!=0:
                        return None,'unclean exit'
                    if (type(result) is not dict or type(result.get('flat_confirmed')) is not bool or
                        (result.get('state'),result['flat_confirmed']) not in
                        (('flat',True),('review_required',False))):
                        return None,'invalid result'
                    return result,'returned'
                if msg not in (b'connect',b'cycle',b'entry'):
                    return None,'unknown message'
                if msg==b'entry':
                    if recovery or acknowledged:
                        return None,'entry denied'
                    acknowledged=True
                try:
                    parent.send_bytes(b'ok')
                except (EOFError,OSError):
                    return None,'lost worker'
                quiet=monotonic()+(SETUP_SECONDS if msg==b'connect' else SILENT_SECONDS)
        finally:
            if process.pid is not None:
                try:
                    if process.is_alive() and monotonic()<min(quiet,deadline):
                        # Loss of the receipt, parent interrupt, or broken protocol:
                        # let a responsive controller observe the closed pipe and
                        # finish its protective exit under its existing authority.
                        parent.close()
                        process.join(supervisor.POLL_S+supervisor.RECOVERY_S)
                finally:
                    _reap(process)
            process.close()


def _stop(args):
    """Best effort, including interruptions before a reply. Never create an order journal."""
    if args[2].is_file() and args[2].stat().st_size:
        rehearsal._persist_exit(*args,'controller process interrupted')


def _verify_outcome(args,outcome):
    if not outcome.get('flat_confirmed'):
        return outcome
    permit,source,target=args
    checkpoint=supervisor._state(*args)
    gateway._require(checkpoint and not checkpoint['pending'],'unconfirmed controller outcome')
    snapshot=execution_audit.replay(target,check_guard=True)
    gw=snapshot['host_guard']
    gateway._require(snapshot['model']==permit.model and snapshot['coin']==permit.coin and
                     snapshot['last_confirmed_flat_ms'] and not snapshot['pending'] and
                     not Decimal(snapshot['last_recorded_position']) and
                     gw['matched'] and not gw['awaiting_flat_observation'],'unconfirmed flat record')
    if outcome['accounting']['state']=='reconciled':
        gateway._require(snapshot['accounting']==outcome['accounting'] and
                         gw['closing_audit_committed'] is True,'unconfirmed accounting')
    return outcome


def _watch(permit,paper_db,testnet_db,*,consent,supervisor_consent,controller_consent,
           gateway_consent,worker):
    gateway._require(consent==CONSENT and supervisor_consent==supervisor.CONSENT and
                     controller_consent==rehearsal.CONSENT and gateway_consent==gateway.CONSENT,
                     'explicit watched testnet consents required')
    permit.validate()
    source,target=Path(paper_db).resolve(),Path(testnet_db).resolve()
    gateway._require(source!=target and (not target.exists() or not source.exists()
                     or not target.samefile(source)), 'separate journals required')
    args=permit,source,target
    options=dict(consent=supervisor_consent,controller_consent=controller_consent,
                 gateway_consent=gateway_consent)
    receipt=_Receipt(*args)
    attempts=[]
    try:
        if not receipt.path.exists():
            gateway._require(not target.exists() and not Path(str(target)+'.lock').exists(),
                             'unregistered monitor cannot take over an existing journal')
            gateway._require(0<permit.valid_until_ms-gateway._ms()<=30000,
                             'opening approval expired or too far ahead')
        with receipt.lock() as fresh:
            if fresh:
                gateway._require(not target.exists() and not Path(str(target)+'.lock').exists(),
                                 'a new monitored approval needs a new journal')
            try:
                for recovery in ((False,True) if fresh else (True,)):
                    receipt.verify()
                    if recovery:
                        # No second entry-capable worker, even before the first intent existed.
                        _stop(args)
                        previous=supervisor._state(*args)
                        if not previous or not previous['entered']:
                            return dict(supervisor._attention('No committed entry to recover. Verify the account.'),
                                        attempts=attempts)
                    outcome,status=_attempt(args,options,receipt,recovery,worker)
                    attempts.append(dict(mode='exit_only' if recovery else 'supervised',outcome=status))
                    if outcome is not None:
                        receipt.verify()
                        return dict(_verify_outcome(args,outcome),attempts=attempts)
                _stop(args)
                return dict(supervisor._attention('Exit worker unavailable. Check positions and orders now.'),
                            attempts=attempts)
            except BaseException:
                try:
                    _stop(args)
                except Exception:
                    pass
                raise
    except Exception as exc:
        return dict(supervisor._attention(type(exc).__name__+' in process monitor. Check venue and journal.'),
                    attempts=attempts)


def run(permit:rehearsal.Approval,paper_db:Path,testnet_db:Path,*,consent:str,
        supervisor_consent:str,controller_consent:str,gateway_consent:str):
    """One authorized foreground session. A later invocation can only reconcile or reduce.

    May cause signed TESTNET actions from an isolated worker. Only use on an
    independently authorized account with an operator watching the exchange.
    Spawn from a guarded main function. The original approval is never renewed.
    """
    return _watch(permit,paper_db,testnet_db,consent=consent,supervisor_consent=supervisor_consent,
                  controller_consent=controller_consent,gateway_consent=gateway_consent,worker=_worker)

