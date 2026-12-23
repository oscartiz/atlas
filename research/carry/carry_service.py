"""Isolated macOS schedule for read-only carry research. Never controls a paper worker."""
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

import carry_forward as cf
from history import ROOT,DEPLOYED,now
from unit_data import check

LABEL='local.atlas.hyperliquid.carry-research'
PLIST=Path.home()/'Library'/'LaunchAgents'/(LABEL+'.plist')
DOMAIN=f'gui/{os.getuid()}'
TARGET=DOMAIN+'/'+LABEL


def schedule():
    return dict(Label=LABEL,ProgramArguments=[sys.executable,'-B','-u',
                str(cf.WORKER/'carry_forward.py'),'observe'],StartInterval=300,
                RunAtLoad=True,ProcessType='Background',StandardErrorPath=str(cf.HOME/'stderr.log'),
                StandardOutPath=str(cf.HOME/'stdout.log'))


def launch(*args):
    subprocess.run(['/bin/launchctl',*args],check=True)


def files():
    return (*cf.FILES,'evidence/'+cf.PLAN.name)


def verify_installation():
    check(DEPLOYED.read_text()==str(ROOT) and plistlib.loads(PLIST.read_bytes())==schedule(),
          'Unrecognized observer definition or unregistered source')
    cf.config()
    for f in files():
        check((cf.WORKER/f).read_bytes()==(ROOT/f).read_bytes(),'Changed observer file '+f)


def install():
    study=cf.config()
    check(DEPLOYED.read_text()==str(ROOT) and now()<cf.BEGIN and
          not any(p.exists() or p.is_symlink() for p in (PLIST,cf.HOME,cf.WORKER)),
          'Expected a new observer in the registered installation before the start')
    cf.WORKER.mkdir(mode=0o700)
    cf.HOME.mkdir(mode=0o700)
    for f in files():
        source=(ROOT/f).read_bytes()
        if f.endswith('.py'):
            compile(source,f,'exec')
        dest=cf.WORKER/f
        dest.parent.mkdir(mode=0o700,exist_ok=True)
        with dest.open('xb') as fd:
            fd.write(source)
    with cf.log.writer(cf.HOME):
        cf.enrollment(cf.HOME,study,create=True)
        first=cf.tick(cf.HOME,study)
        check(first['phase']=='scheduled' and not first['events'],'Bad initial state')
    with PLIST.open('xb') as fd:
        plistlib.dump(schedule(),fd)
    verify_installation()
    launch('bootstrap',DOMAIN,str(PLIST))


def main():
    os.umask(0o077)
    if sys.platform!='darwin' or len(sys.argv)!=2:
        raise SystemExit('macOS usage: python3 research/carry/carry_service.py install | show | check | disable | start')
    action=sys.argv[1]
    if action=='install':
        install()
    elif action=='show':
        launch('print',TARGET)
    elif action=='disable':
        check(DEPLOYED.read_text()==str(ROOT) and plistlib.loads(PLIST.read_bytes())==schedule(),
              'Unrecognized observer')
        launch('disable',TARGET)
        launch('bootout',TARGET)
    elif action in ('start','check'):
        verify_installation()
        if action=='start':
            launch('enable',TARGET)
            launch('bootstrap',DOMAIN,str(PLIST))
        else:
            print('Observer matches registered source',len(files()),'files')
    else:
        raise SystemExit('Unknown command')


if __name__=='__main__':
    main()
