"""Isolated macOS login job for the read-only intraday study."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import os
from pathlib import Path
import plistlib
import subprocess
import sys

from history import DEPLOYED, ROOT, now, canonical, HOUR
import flow_study as study
from flow_alpha import check

LABEL='local.atlas.hyperliquid.intraday'
PLIST=Path.home()/'Library'/'LaunchAgents'/(LABEL+'.plist')
DOMAIN=f'gui/{os.getuid()}'
TARGET=DOMAIN+'/'+LABEL
MASK=0o077


def schedule():
    # Quarter-hour spacing also covers UTC offsets that include 15, 30 or 45 minutes.
    slots=[dict(Minute=k+j) for k in range(0,60,15) for j in (0,1,2,4)]
    return dict(Label=LABEL,RunAtLoad=True,ProcessType='Background',
                StartCalendarInterval=slots,
                ProgramArguments=[sys.executable,'-B','-u',str(study.WORKER/'flow_study.py'),'observe'],
                StandardErrorPath=str(study.HOME/'stderr.log'),
                StandardOutPath=str(study.HOME/'stdout.log'))


def launch(*args):
    subprocess.run(['/bin/launchctl',*args],check=True)


def files():
    return (*study.FILES,'evidence/'+study.LOCK.name)


def registered():
    check(DEPLOYED.read_text()==str(ROOT) and PLIST.is_file() and not PLIST.is_symlink() and
          plistlib.loads(PLIST.read_bytes())==schedule(),'unrecognized observer schedule')


def verify():
    registered()
    cfg=study.config()
    for f in files():
        copy=study.WORKER/f
        check(copy.is_file() and not copy.is_symlink() and copy.read_bytes()==(ROOT/f).read_bytes(),
              'unverified installation '+f)
    return study.enrollment(study.HOME,cfg)


def install():
    cfg=study.config()
    check(DEPLOYED.read_text()==str(ROOT) and now()<cfg['start'] and
          all(not p.exists() and not p.is_symlink() for p in (PLIST,study.HOME,study.WORKER)),
          'expected a new observer in the registered installation before the start')
    current=study.feed.state(study.BASE)
    check(not current['paused'] and cfg['trial']==current['trial'] and
          current['policy']==cfg['policy'] and 0<=now()-current['through']<180_000,
          'paper trial unavailable')
    study.WORKER.mkdir(mode=0o700)
    study.HOME.mkdir(mode=0o700)
    for f in files():
        raw=(ROOT/f).read_bytes()
        if f.endswith('.py'):
            compile(raw,f,'exec')
        dst=study.WORKER/f
        dst.parent.mkdir(mode=0o700,exist_ok=True)
        with dst.open('xb') as out:
            out.write(raw)
    with study.log.writer(study.HOME):
        study.enrollment(study.HOME,cfg,create=True)
        first=study.observe(study.HOME,cfg)
        check(first['events']==0 and first['report']['phase']=='scheduled','unexpected initial event')
    with PLIST.open('xb') as f:
        plistlib.dump(schedule(),f)
    verify()
    launch('bootstrap',DOMAIN,str(PLIST))


def status():
    verify()
    row=study.log.read(study.HOME/'latest.json')
    cfg=study.config()
    problem=study.HOME/'problem.json'
    failure=study.log.read(problem) if problem.exists() else {}
    study.check_tail(study.HOME,cfg,row,now())
    due=cfg['start']+row['events']*HOUR+cfg['deadline']
    stale=(row['events']<=cfg['hours'] and now()>=due) or failure.get('t',0)>row['checked']
    check(row['study']==cfg['id'],'wrong study')
    return dict(study=row['study'],events=row['events'],last_report=row['checked'],
                next_deadline=due if row['events']<=cfg['hours'] else None,
                stale=stale,phase=row['report']['phase'],issues=row['report'].get('issues',0),
                files=len(files()),approved_for_trading=False)


def main():
    os.umask(MASK)
    if sys.platform!='darwin' or len(sys.argv)!=2:
        raise SystemExit('macOS usage: python3 research/flow/flow_service.py install | show | check | disable | start')
    task=sys.argv[1]
    if task=='install':
        install()
    elif task=='show':
        launch('print',TARGET)
    elif task=='disable':
        registered()
        launch('disable',TARGET)
        launch('bootout',TARGET)
    elif task=='start':
        verify()
        launch('enable',TARGET)
        launch('bootstrap',DOMAIN,str(PLIST))
    elif task=='check':
        row=status()
        print(canonical(row))
        check(not row['stale'] and not row['issues'],'review observer failures')
    else:
        raise SystemExit('unknown action')


if __name__=='__main__':
    main()

