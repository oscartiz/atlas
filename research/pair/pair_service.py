"""macOS paper-only observer for unregistered HYPE research, isolated from BTC/ETH."""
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
import fcntl
import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path
import plistlib
import subprocess
import sys
from history import APP, ROOT, DEPLOYED, write
from pair_forward import DIR, replay, last
import continuity

LABEL='local.atlas.hyperliquid.hedge-paper'
PLIST=Path.home()/'Library'/'LaunchAgents'/(LABEL+'.plist')
DOMAIN=f'gui/{os.getuid()}'
TARGET=DOMAIN+'/'+LABEL
WORKER=APP/'hedge-worker'
LEGACY_SHA256='d62afda2836756e1dfa9ae88b868f8c19a4a4e32a3ef26426aef8143d5885fbd'
GUARD_V2='f19de23a76a6719e580a7d2b9f54ef166fa57be4b297fde7f5d3a318cd16a2ab'
GUARD_V3='7539611af3f7f815f5f0ca69c6834141531872f810294a38451523b7430964e8'
FILES=('history.py','journal.py','continuity.py','market.py','model.py','risk.py','pair_history.py',
       'pair_model.py','pair_sim.py','pair_depth.py','pair_recovery.py','pair_forward.py','evidence/pair-history.json.gz')


def config():
    return dict(Label=LABEL,ProgramArguments=[sys.executable,'-B','-u',str(WORKER/'pair_forward.py'),'observe'],
                StartInterval=60,RunAtLoad=True,ProcessType='Background',
                StandardErrorPath=str(DIR/'stderr.log'),StandardOutPath=str(DIR/'stdout.log'))


def launch(*args):
    subprocess.run(['/bin/launchctl',*args],check=True)


def install():
    if (DEPLOYED.read_text()!=str(ROOT) or WORKER.exists() or PLIST.exists() or DIR.exists()
            or continuity.paths('hedge')[1].exists()):
        raise SystemExit('Expected original Atlas source and a fresh observer. No existing files replaced.')
    DIR.mkdir(mode=0o700)
    continuity.provision('hedge')
    WORKER.mkdir(mode=0o700)
    for f in FILES:
        dest=WORKER/f
        dest.parent.mkdir(exist_ok=True)
        with dest.open('xb') as out:
            out.write((ROOT/f).read_bytes())
    with PLIST.open('xb') as out:
        plistlib.dump(config(),out)
    launch('bootstrap',DOMAIN,str(PLIST))


def update_guard():
    """Update a recognized paper worker only between fully replayed observations."""
    if DEPLOYED.read_text()!=str(ROOT) or plistlib.loads(PLIST.read_bytes())!=config():
        raise SystemExit('Hedge observer definition or source differs')
    expected={'pair_recovery.py':'72e8609945046ced82aee545e7b6aee8b4b04f14a811457f71f053b1559ce1e2',
              'pair_forward.py':'c5da217ac4d5cdf332d41f992178d5dff313a1a170e728fa33bae86e33275435'}
    changed={}
    with (DIR/'writer.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        for f in FILES:
            current=(WORKER/f).read_bytes()
            content=(ROOT/f).read_bytes()
            if current==content:
                continue
            old=hashlib.sha256(current).hexdigest()
            if f=='pair_recovery.py' and hashlib.sha256(content).hexdigest()!=GUARD_V3:
                raise SystemExit('Unexpected hedge execution revision')
            if old!=expected.get(f) and not (f=='pair_recovery.py' and old==GUARD_V2):
                raise SystemExit(f'Unrecognized observer file {f}')
            compile(content,f,'exec')
            changed[f]=content
        if not changed:
            return
        ack=continuity.publish('hedge')
        with closing(continuity.existing(continuity.paths('hedge')[0])) as db:
            db.execute('BEGIN')
            state,head=last(db)
            if (head!=ack['hash'] or replay(db)['head']!=head or state.get('stage') or
                    any(a['long']!=a['short'] for a in state['books'].values())):
                raise SystemExit('Hedge history or a pending stage requires attention')
        for file,content in changed.items():
            write(WORKER/file,content)
        print('Preserved hedge history through',ack['id'])


def upgrade():
    """Publish the helper first, then swap the entry point. Preserve every prior row."""
    if DEPLOYED.read_text()!=str(ROOT) or plistlib.loads(PLIST.read_bytes())!=config():
        raise SystemExit('Hedge observer definition or source differs')
    for f in FILES:
        if f=='continuity.py' and not (WORKER/f).exists():
            continue
        if f not in ('pair_forward.py','pair_recovery.py') and (WORKER/f).read_bytes()!=(ROOT/f).read_bytes():
            raise SystemExit(f'Unexpected change outside the two-leg execution code: {f}')
    sources={f:(ROOT/f).read_bytes() for f in ('continuity.py','pair_recovery.py','pair_forward.py')}
    for f,source in sources.items():
        compile(source,f,'exec')
    with (DIR/'writer.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if hashlib.sha256((WORKER/'pair_forward.py').read_bytes()).hexdigest()!=LEGACY_SHA256:
            raise SystemExit('Expected original single-transaction observer. No changes made.')
        if (WORKER/'pair_recovery.py').exists() and (WORKER/'pair_recovery.py').read_bytes()!=sources['pair_recovery.py']:
            raise SystemExit('Unexpected recovery module in installed observer')
        snapshot=DIR/'before-two-phase.sqlite3'
        with closing(sqlite3.connect((DIR/'lab.sqlite3').as_uri()+'?mode=ro',uri=True)) as src:
            src.execute('BEGIN')
            evidence=replay(src)
            if any(a['long']!=a['short'] for a in last(src)[0]['books'].values()):
                raise SystemExit('Legacy hedge has unpaired exposure. Review before upgrading.')
            if not snapshot.exists():
                with closing(sqlite3.connect(snapshot)) as dst:
                    src.backup(dst)
                    if replay(dst)!=evidence:
                        raise SystemExit('Backup verification failed')
            else:
                with closing(sqlite3.connect(snapshot.as_uri()+'?mode=ro',uri=True)) as dst:
                    saved=replay(dst)
                    head=src.execute('SELECT hash FROM history ORDER BY id LIMIT 1 OFFSET ?',
                                     (saved['records']-1,)).fetchone()
                    if saved['records']==0 or head!=(saved['head'],):
                        raise SystemExit('Existing backup does not match this ledger')
        if DIR==continuity.paths('hedge')[0].parent:
            if not continuity.paths('hedge')[1].exists():
                continuity.seed(*continuity.paths('hedge'),'hedge')
            continuity.publish('hedge')
        for f,source in sources.items():
            write(WORKER/f,source)
        print('Retained hedge ledger',evidence)


if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1:]==['install']:
        install()
    elif sys.argv[1:]==['upgrade']:
        upgrade()
    elif sys.argv[1:]==['update-guard']:
        update_guard()
    elif sys.argv[1:]==['show']:
        launch('print',TARGET)
    elif sys.argv[1:] in (['disable'],['start']):
        if plistlib.loads(PLIST.read_bytes())!=config() or DEPLOYED.read_text()!=str(ROOT):
            raise SystemExit('Hedge observer definition or source differs')
        if sys.argv[1]=='disable':
            launch('disable',TARGET)
            launch('bootout',TARGET)
        else:
            launch('enable',TARGET)
            launch('bootstrap',DOMAIN,str(PLIST))
    else:
        raise SystemExit('usage: python3 research/pair/pair_service.py install | show | disable | start | upgrade | update-guard')
