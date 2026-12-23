"""Host-only emergency console for the installed Atlas paper accounts."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import closing,redirect_stdout,ExitStack
import argparse
import fcntl
import io
import json
import os
from pathlib import Path
import time

import atlas
import cohort
import continuity as c
import history
import journal
import pair_forward as hedge
import safety
import stop_check

ROOT=history.ROOT
EXPECTED={'primary':set(cohort.MODELS+cohort.CONTROLS),'hedge':set(hedge.NAMES)}


def registered():
    c.require(history.DEPLOYED==c.APP/'source.txt' and history.DEPLOYED.is_file()
              and history.DEPLOYED.read_text()==str(ROOT) and c.RECOVERY==c.APP/'recovery',
              'Run from the original registered Atlas source on the paper host')


def halt():
    """Write both local indicators before waiting on either writer or replica."""
    registered()
    failures={}
    for kind in EXPECTED:
        try:
            c.set_stop(kind)
        except Exception as exc:
            failures[kind+' marker']=str(exc)
    for kind in EXPECTED:
        try:
            directory=c.paths(kind)[0].parent
            if kind=='primary':
                atlas.control(directory,False)
            else:
                with redirect_stdout(io.StringIO()):
                    hedge.run(directory,'halt')
        except Exception as exc:
            failures[kind+' ledger']=str(exc)
    return failures


def inspect(kind):
    source,_=c.paths(kind)
    with closing(c.existing(source,timeout=1)) as db:
        db.execute('BEGIN')
        return observation(db,kind)


def observation(db,kind):
    tip=c._last(db,kind)
    if kind=='primary':
        s=journal.read(db)
        rows=safety.residuals(s)
        latched=bool(s['a']['halt'])
        observed=safety.stopped_mark(db,s)
        pending=not safety.cleared(s)
        last=s['last_ok']
    else:
        s,_=hedge.last(db)
        rows={name:dict(spot=a['long']/hedge.SCALE,perp=-a['short']/hedge.SCALE)
              for name,a in s['books'].items()}
        latched=bool(s.get('operator'))
        observed=s.get('stop')=='Operator halt' and not s.get('stage')
        pending=bool(s.get('stage') or any(a.get('exit_due') for a in s['books'].values()))
        last=s['last']
    c.require(set(rows)==EXPECTED[kind],'Unexpected account roster')
    # Never offset a long against a short or one account against another.
    legs=sum(qty!=0 for row in rows.values() for qty in row.values())
    return dict(head=tip['hash'],record=tip['id'],observed_ms=last,latched=latched,
                post_stop_observation=observed,accounts=len(rows),open_legs=legs,
                pending_instructions=pending,unsettled=len(s['obligations']),
                error=s['error'],positions=rows)


def final_pair(stack,kind,row,base):
    paths=c.paths(kind)
    if base:
        c.require(tuple(map(stop_check.identity,paths))==base['files'],'Ledger file replaced')
    src,mirror,tip,ack=stack.enter_context(c._pair(*paths,kind,False))
    anchor=c._anchor(paths[0],kind,required=True)
    c.require(ack==anchor and ack['id']==tip['id'] and ack['hash']==tip['hash'],
              'Current observation is not mirrored and anchored')
    current=observation(src,kind)
    if base:
        extra=stop_check.follow(kind,base,row,src,mirror,tip,current)
        row.update(replayed=True,replay_record=base['tip']['id'],additional_observations=extra)
    row.update(current,marker=c.stopped(kind),mirrored=True)


def report(verify=False):
    registered()
    with ExitStack() as resources:
        return _report(verify,resources)


def _report(verify,resources):
    groups={}
    bases={}
    for kind in EXPECTED:
        row=groups[kind]=dict(verified=False,mirrored=False)
        try:
            row.update(inspect(kind))
            if verify:
                bases[kind]=stop_check.capture(kind,row,resources)
        except Exception as exc:
            row['problem']=str(exc) or type(exc).__name__
    if verify:
        try:
            stop_check.recheck(bases)
        except Exception as exc:
            for kind in bases:
                groups[kind]['problem']=str(exc) or type(exc).__name__
    # The slow replays have finished. Pin both read views through the final
    # cross-check. Never wait on the operator lock or hold it across replay.
    with ExitStack() as stack:
        if verify:
            try:
                lock=c.paths('primary')[0].parent/'operator.lock'
                handle=stack.enter_context(lock.open('rb'))
                fcntl.flock(handle,fcntl.LOCK_SH|fcntl.LOCK_NB)
            except OSError:
                groups['primary'].setdefault('problem','Operator lock missing or busy. Retry.')
        for kind in ('hedge','primary'):
            row=groups[kind]
            try:
                row['marker']=c.stopped(kind)
                if 'problem' not in row:
                    final_pair(stack,kind,row,bases.get(kind))
            except Exception as exc:
                row['problem']=str(exc) or type(exc).__name__
        # WAL readers do not block new primary commits. Read the current
        # head on a separate connection while both replica views are pinned.
        for kind in ('hedge','primary'):
            row=groups[kind]
            if 'problem' in row:
                continue
            try:
                paths=c.paths(kind)
                if verify:
                    c.require(tuple(map(stop_check.identity,paths))==bases[kind]['files'],
                              'Ledger replaced during verification')
                    c.require(stop_check.unchanged(bases[kind]),'History changed during final checks. Retry.')
                c.require(row['marker']==c.stopped(kind),'Stop marker changed during verification')
                with closing(c.existing(paths[0],timeout=1)) as live:
                    live.execute('BEGIN')
                    tip=c._last(live,kind)
                    c.require((tip['id'],tip['hash'])==(row['record'],row['head']),
                              'Observation changed during final checks. Retry.')
            except Exception as exc:
                row['mirrored']=False
                row['problem']=str(exc) or type(exc).__name__
        t=history.now()
    for row in groups.values():
        row['fresh']=bool(row.get('observed_ms') and 0<=t-row['observed_ms']<=180000)
        row['stopped_flat']=bool('problem' not in row and row['mirrored'] and row['marker']
                and row['fresh'] and stop_check.flat(row))
        row['verified']=row['stopped_flat'] and row.get('replayed',False)
    ok=all(r['verified'] for r in groups.values())
    return dict(paper_only=True,as_of_ms=t,verified_stopped_and_flat=ok,groups=groups)


def wait_for_flat(seconds=120,interval=10):
    """Read only. Poll quickly before spending time on the full history.

    The deadline limits time spent waiting to start a replay. Always let a
    started audit finish, even on a slow machine. Only an audit can confirm.
    """
    if not (type(seconds) is int and 0<=seconds<=3600 and type(interval) is int and 1<=interval<=60):
        raise ValueError('Invalid polling interval or deadline')
    start=time.monotonic()
    attempts=polls=0
    while True:
        result=report(False)
        polls+=1
        rows=result['groups']
        if set(rows)==set(EXPECTED) and all(r.get('stopped_flat') for r in rows.values()):
            attempts+=1
            result=report(True)
            if result['verified_stopped_and_flat']:
                break
        remaining=seconds-(time.monotonic()-start)
        if remaining<=0:
            break
        time.sleep(min(interval,remaining))
    result['polls']=polls
    result['verification_attempts']=attempts
    return result


def main():
    os.umask(0o077)
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('command',choices=('halt','status','verify','wait'))
    action=args.parse_args().command
    failures=halt() if action=='halt' else {}
    result=wait_for_flat() if action=='wait' else report(action=='verify')
    if action=='halt':
        result.update(request_errors=failures,
                      follow_up='Keep both workers running. Run python3 core/emergency.py verify after fresh observations.')
    print(json.dumps(result,indent=2,allow_nan=False))
    if action in ('verify','wait') and not result['verified_stopped_and_flat']:
        raise SystemExit(2)
    if failures or any('problem' in r or (action=='halt' and not (r['marker'] and r['latched']))
                       for r in result['groups'].values()):
        raise SystemExit(1)


if __name__=='__main__':
    main()
