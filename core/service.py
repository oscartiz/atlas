"""Private paper deployment outside Documents. No exchange signing code installed."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import fcntl
import os
import plistlib
import sqlite3
import subprocess
import sys
from pathlib import Path
from contextlib import closing
from history import ROOT, APP, DEPLOYED, LOCAL_STATE, write
import continuity

LABEL = 'local.atlas.hyperliquid.paper'
DOMAIN = f'gui/{os.getuid()}'
TARGET = DOMAIN+'/'+LABEL
PLIST = Path.home()/'Library'/'LaunchAgents'/(LABEL+'.plist')
RUNTIME = APP / 'app'
DATA = APP / 'state'
FILES = ('decision_review.py','decision_audit.py','decision_path.py','forecast_math.py','book_tape.py',
         'matched_review.py','matched_evidence.py','matched_math.py',
         'position_report.py','carry_view.py','evidence/carry-schedule.json',
         'safety.py','confidence.py','confidence_forward.py','evidence/confidence-seed.json','evidence/confidence-result.json',
         'continuity.py','paper_audit.py','uptime.py','atlas.py','hedge_view.py','history.py','lab.py','discovery.py','model.py','liquidations.py','risk.py','paper.py',
         'journal.py','cohort.py','evidence/prospective.json','shadowbreak.py','challenger.py','forward.py','research.py','evaluation.py','hourly.py','evidence/corrected.json',
         'evidence/hourly-replay.json','evidence/hourly.json.gz','evidence/hourly-trace.json.gz',
         'evidence/corrected-replay.json.gz','market.py','dashboard.html','evidence/holdout.json',
         'evidence/history.json.gz','evidence/selection.json','evidence/replay.json.gz')


def config(root=RUNTIME, directory=DATA):
    return dict(Label=LABEL,ProgramArguments=[sys.executable,'-B','-u',str(root/'atlas.py'),'run'],
                RunAtLoad=True,KeepAlive=True,ThrottleInterval=60,ProcessType='Background',
                StandardErrorPath=str(directory/'stderr.log'),StandardOutPath=str(directory/'stdout.log'))


def run(*args):
    subprocess.run(['/bin/launchctl',*args],check=True)


def install(old):
    if APP.exists() and (not DEPLOYED.exists() or DEPLOYED.read_text()!=str(ROOT)):
        raise SystemExit("Unrecognized deployment directory")
    if old and old!=config(ROOT,LOCAL_STATE):
        raise SystemExit("Agent already installed or differs")
    if continuity.paths('primary')[1].exists():
        raise SystemExit('An enrolled trial exists. Use start or verify recovery.')
    if old:
        run('bootout',TARGET)
    DATA.mkdir(parents=True,exist_ok=True)
    LOCAL_STATE.mkdir(parents=True,exist_ok=True)
    with (LOCAL_STATE/'writer.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        db = 'paper.sqlite3'
        if (LOCAL_STATE/db).exists() and not (DATA/db).exists():
            with closing(sqlite3.connect(LOCAL_STATE/db)) as a, closing(sqlite3.connect(DATA/db)) as b:
                a.backup(b)
            if (LOCAL_STATE/'rolling.gz').exists():
                write(DATA/'rolling.gz',(LOCAL_STATE/'rolling.gz').read_bytes())
        if (DATA/db).exists():
            continuity.seed(*continuity.paths('primary'),'primary')
        else:
            continuity.provision('primary')
        for file in FILES:
            write(RUNTIME/file,(ROOT/file).read_bytes())
        write(DEPLOYED,str(ROOT).encode())
        write(PLIST,plistlib.dumps(config()))
    run('bootstrap',DOMAIN,str(PLIST))


def main():
    os.umask(0o077)
    if sys.platform!='darwin' or len(sys.argv)!=2:
        sys.exit('macOS usage: python3 core/service.py install | show | start | stop | restart | update | disable')
    action = sys.argv[1]
    if action=='show':
        return run('print',TARGET)
    old = plistlib.loads(PLIST.read_bytes()) if PLIST.exists() else None
    if action=='install':
        return install(old)
    if old!=config() or DEPLOYED.read_text()!=str(ROOT):
        sys.exit('Expected paper plist or source differs. No changes made.')
    if action=='start':
        run('enable',TARGET)
        run('bootstrap',DOMAIN,str(PLIST))
    elif action in ('stop','disable'):
        if action=='disable':
            run('disable',TARGET)
        run('bootout',TARGET)
    elif action=='restart':
        run('kickstart','-k',TARGET)
    elif action=='update':
        continuity.publish('primary')
        for file in FILES:
            if file.startswith('evidence/') or file in ('model.py','research.py','risk.py'):
                if (RUNTIME/file).exists() and (ROOT/file).read_bytes()!=(RUNTIME/file).read_bytes():
                    sys.exit('Cannot replace frozen evidence or policy')
        for file in FILES:
            if not (RUNTIME/file).exists() or (ROOT/file).read_bytes()!=(RUNTIME/file).read_bytes():
                write(RUNTIME/file,(ROOT/file).read_bytes())
        run('kickstart','-k',TARGET)
    else:
        raise SystemExit('Unknown command')


if __name__=='__main__':
    main()
