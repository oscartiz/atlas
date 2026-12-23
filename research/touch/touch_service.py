"""Install and inspect the independent public quote observer on the enrolled Mac."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile

import touch_feed as f
import touch_analysis as analysis
import touch_tape as tape

LABEL='local.atlas.hyperliquid.quotes'
DOMAIN=f'gui/{os.getuid()}'
TARGET=DOMAIN+'/'+LABEL
PLIST=Path.home()/'Library'/'LaunchAgents'/(LABEL+'.plist')
CLIENT='evidence/touch-client.json'
PIN='01c738d498e885651417efcce497a6ffdb1c9c03e200a30014615b17dc22081b'
FILES=('touch_stream.py','touch_feed.py','touch_exit.py','touch_tape.py','touch_analysis.py',
       'touch_service.py','touch_view.py',CLIENT)


def manifest():
    spec=json.loads((f.ROOT/CLIENT).read_text())
    f.require(f.digest(spec)==PIN,'changed dependency list')
    return spec['files']


def config():
    return dict(Label=LABEL,ProgramArguments=[sys.executable,'-I','-S','-B','-u',
                str(f.WORKER/'touch_stream.py'),'observe'],RunAtLoad=True,KeepAlive=True,
                ThrottleInterval=30,ProcessType='Background',Umask=0o077,
                StandardOutPath=str(f.HOME/'stdout.log'),StandardErrorPath=str(f.HOME/'stderr.log'))


def launch(*args):
    subprocess.run(['/bin/launchctl',*args],check=True)


def checked(path):
    f.require(path.is_file() and not path.is_symlink() and path.stat().st_nlink==1,
              'missing or replaced '+path.name)
    return path.read_bytes()


def runtime():
    f.require(f.WORKER.is_dir() and not f.WORKER.is_symlink() and not f.HOME.is_symlink() and
              f.WORKER.resolve()==f.WORKER and f.ARCHIVE.is_file() and
              not f.ARCHIVE.is_symlink(),'unexpected deployment or missing quote archive')
    expected=json.loads(checked(f.WORKER/'receipt.json'))
    f.require(set(expected)==set(FILES),'unexpected worker files')
    for rel,h in {**expected,**manifest()}.items():
        p=f.WORKER/rel
        f.require(f.sha256(checked(p)).hexdigest()==h,'different runtime file '+rel)
    files={str(p.relative_to(f.WORKER)) for p in f.WORKER.rglob('*') if not p.is_dir()}
    f.require(files==set(expected)|set(manifest())|{'receipt.json'},'unlisted worker files')
    return expected


def schedule():
    f.require(plistlib.loads(checked(PLIST))==config(),'unrecognized launch agent')


def verify():
    schedule()
    expected=runtime()
    f.require(checked(f.APP/'source.txt').decode()==str(f.ROOT) and
              all(f.sha256(checked(f.ROOT/rel)).hexdigest()==h for rel,h in expected.items()),
              'changed source or installation')
    return f.digest(expected)


def prepare(root,lib):
    worker=root/'worker'
    worker.mkdir(mode=0o700)
    receipts={}
    dep=manifest()
    for rel in (*FILES,*dep):
        src=(lib if rel in dep else f.ROOT)/rel
        raw=src.read_bytes()
        h=f.sha256(raw).hexdigest()
        if rel in dep:
            f.require(h==dep[rel] and not src.is_symlink(),'unexpected dependency '+rel)
        else:
            receipts[rel]=h
        if rel.endswith('.py'):
            compile(raw,rel,'exec')
        target=worker/rel
        target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with target.open('xb') as out:
            out.write(raw)
    with (worker/'receipt.json').open('x') as out:
        out.write(f.canonical(receipts))
    subprocess.run([sys.executable,'-I','-S','-B','-c',
         'import sys;sys.path.insert(0,sys.argv[1]);import websocket,touch_view,touch_stream;'
         'assert websocket.__version__=="1.9.2"',str(worker)],check=True,timeout=15)


def install():
    f.require(checked(f.APP/'source.txt').decode()==str(f.ROOT) and
              all(not x.exists() and not x.is_symlink() for x in [PLIST,f.HOME]),
              'needs the enrolled paper source and a new observer')
    latest=f.checkpoint()
    f.require(0<=f.now()-latest['through']<f.PAPER_AGE,'paper data unavailable')
    f.require(shutil.disk_usage(f.APP).free>512*1024**2,'low disk capacity')
    with tempfile.TemporaryDirectory(dir=f.APP,prefix='stream-stage-') as staging:
        root=Path(staging)/'touch'
        root.mkdir(mode=0o700)
        prepare(root,f.ROOT.parents[1]/'work'/'touch-lib')
        with tape.Writer(root/f.ARCHIVE.name) as out:
            f.require(out.latest() is None,'unexpected existing data')
        root.rename(f.HOME)
    with PLIST.open('xb') as out:
        plistlib.dump(config(),out)
    print('Worker',verify(),flush=True)
    launch('bootstrap',DOMAIN,str(PLIST))


def status():
    deployment=verify()
    rows=tape.tail(f.ARCHIVE,12)
    view=analysis.inspect(rows)
    s=view['stats']
    return dict(source=deployment,state=analysis.current(view,f.now()),through=s['end'],head=s['head'],
                retained_sample_start=s['start'],pairs=s['pairs'],priced=s['costed'],thin=s['thin'],
                unavailable=s['unpriced'],alert_samples=s['alerts'],segments=s['last'],
                approved_for_trading=False,paper_hours=0,orders_sent=0)


def main():
    os.umask(0o077)
    if sys.platform!='darwin' or len(sys.argv)!=2:
        raise SystemExit('macOS usage: python3 research/touch/touch_service.py install | show | check | verify | disable | start')
    task=sys.argv[1]
    if task=='install':
        install()
    elif task=='show':
        launch('print',TARGET)
    elif task=='check':
        row=status()
        print(f.canonical(row))
        f.require(row['state'] in ('Observing','Insufficient size'),'observer needs attention')
    elif task=='verify':
        print(verify(),f.canonical(tape.verify(f.ARCHIVE)))
    elif task=='disable':
        schedule()
        launch('disable',TARGET)
        launch('bootout',TARGET)
    elif task=='start':
        verify()
        f.require(f.ARCHIVE.is_file(),'archive missing')
        launch('enable',TARGET)
        launch('bootstrap',DOMAIN,str(PLIST))
    else:
        raise SystemExit('unknown action')


if __name__=='__main__':
    main()
