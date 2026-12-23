"""Exercise the one-time HYPE worker migration with a private, synthetic installation."""
from contextlib import closing,redirect_stdout
import fcntl
from hashlib import sha256
from io import StringIO
from pathlib import Path
import plistlib
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import pair_forward as f
import pair_service as service
from tests.test_pair_forward import books,POINT,T


class Upgrade(TestCase):
    def setUp(self):
        path=Path(self.enterContext(TemporaryDirectory()))
        old=b'version = 1\n'
        self.enterContext(patch.multiple(service,APP=path,ROOT=path/'src',DIR=path/'state',
            WORKER=path/'worker',DEPLOYED=path/'source.txt',PLIST=path/'agent.plist',
            LABEL='test.hedge',TARGET='test/hedge',DOMAIN='test',LEGACY_SHA256=sha256(old).hexdigest()))
        self.enterContext(patch.object(service,'launch',side_effect=AssertionError('unexpected launch')))
        self.enterContext(redirect_stdout(StringIO()))
        service.DIR.mkdir()
        service.DEPLOYED.write_text(str(service.ROOT))
        service.PLIST.write_bytes(plistlib.dumps(service.config()))
        for name in service.FILES:
            for root in (service.ROOT,service.WORKER):
                if root==service.WORKER and name=='pair_recovery.py':
                    continue
                dest=root/name
                dest.parent.mkdir(exist_ok=True)
                dest.write_bytes(old if root==service.WORKER and name=='pair_forward.py'
                                 else f'# {name}\nversion = 2\n'.encode())
        self.ledger=service.DIR/'lab.sqlite3'
        self.backup=service.DIR/'before-two-phase.sqlite3'
        self.append_tick(service.DIR,T)

    def append_tick(self,directory,t,late=None):
        with closing(f.connect(directory)) as db,db:
            s,h=f.last(db)
            event=f.cycle(s,POINT,books(t,late=late),{},t,None)
            f.append(db,h,s,event)

    def verify(self,path):
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            return f.replay(db)

    def files(self,root):
        return {p.relative_to(root):p.read_bytes() for p in root.rglob('*') if p.is_file()}

    def rejected(self,exc=SystemExit):
        before=self.files(service.WORKER)
        with self.assertRaises(exc):
            service.upgrade()
        self.assertEqual(self.files(service.WORKER),before)

    def test_verified_backup_and_publication(self):
        before=self.verify(self.ledger)
        schedule=service.PLIST.read_bytes()
        service.upgrade()
        self.assertEqual(self.verify(self.backup),before)
        self.assertEqual(self.verify(self.ledger),before)
        self.assertEqual(self.files(service.WORKER),self.files(service.ROOT))
        self.assertEqual(service.PLIST.read_bytes(),schedule)
        self.rejected()

    def test_wrong_source_schedule_or_unrelated_file(self):
        for path,other in ((service.DEPLOYED,b'elsewhere'),(service.PLIST,plistlib.dumps({})),
                           (service.ROOT/'risk.py',b'changed')):
            with self.subTest(path=path):
                original=path.read_bytes()
                path.write_bytes(other)
                self.rejected()
                path.write_bytes(original)
                self.assertFalse(self.backup.exists())

    def test_unknown_installed_version(self):
        (service.WORKER/'pair_forward.py').write_text('version = 42')
        self.rejected()
        self.assertFalse(self.backup.exists())

    def test_unknown_helper_is_never_overwritten(self):
        (service.WORKER/'pair_recovery.py').write_text('version = 42')
        self.rejected()
        self.assertFalse(self.backup.exists())

    def test_unpaired_legacy_inventory_requires_review(self):
        other=service.DIR/'unhedged'
        other.mkdir()
        self.append_tick(other,T,late=98.)
        with patch.object(service,'DIR',other):
            service.PLIST.write_bytes(plistlib.dumps(service.config()))
            self.rejected()
        self.assertFalse((other/self.backup.name).exists())

    def test_active_writer_lock(self):
        with (service.DIR/'writer.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.rejected(BlockingIOError)
        self.assertFalse(self.backup.exists())

    def test_damaged_early_row_prevents_backup(self):
        self.append_tick(service.DIR,T+60000)
        with closing(sqlite3.connect(self.ledger)) as db,db:
            db.execute("UPDATE history SET state='{}' WHERE id=1")
        self.rejected(ValueError)
        self.assertFalse(self.backup.exists())

    def test_existing_prefix_is_preserved_after_new_ticks(self):
        self.backup.write_bytes(self.ledger.read_bytes())
        original=self.backup.read_bytes()
        helper='pair_recovery.py'
        (service.WORKER/helper).write_bytes((service.ROOT/helper).read_bytes())
        self.append_tick(service.DIR,T+60000)
        before=self.verify(self.ledger)
        service.upgrade()
        self.assertEqual(self.backup.read_bytes(),original)
        self.assertEqual(self.verify(self.ledger),before)
        self.assertEqual(self.files(service.WORKER),self.files(service.ROOT))

    def test_valid_but_unrelated_backup_is_rejected(self):
        other=service.DIR/'other'
        other.mkdir()
        self.append_tick(other,T+1000)
        self.backup.write_bytes((other/'lab.sqlite3').read_bytes())
        original=self.verify(self.backup)
        self.rejected()
        self.assertEqual(self.verify(self.backup),original)

    def test_invalid_entry_point_cannot_publish_helper(self):
        (service.ROOT/'pair_forward.py').write_text('def broken(')
        self.rejected(SyntaxError)
