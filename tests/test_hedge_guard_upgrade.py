"""One-file paper guard migration using a disposable, mirrored hedge worker."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
import plistlib
import unittest
from unittest.mock import patch

import pair_service as service
from tests import test_hedge_stop


class GuardUpgrade(unittest.TestCase):
    def setUp(self):
        f=self.f=test_hedge_stop.PrimaryStop()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.enterContext(redirect_stdout(StringIO()))
        root=f.h.parent.parent
        src=root/'src'
        worker=root/'hedge-worker'
        self.enterContext(patch.multiple(service,ROOT=src,DIR=f.h.parent,WORKER=worker,
                          DEPLOYED=root/'source.txt',PLIST=root/'agent.plist'))
        self.enterContext(patch.object(service,'launch',side_effect=AssertionError('unexpected launch')))
        service.DEPLOYED.write_text(str(src))
        service.PLIST.write_bytes(plistlib.dumps(service.config()))
        self.new=src/'pair_recovery.py'
        self.active=worker/'pair_recovery.py'
        self.old=b'version = 2\n'
        for name in service.FILES:
            for directory in (src,worker):
                p=directory/name
                p.parent.mkdir(exist_ok=True,parents=True)
                p.write_text('# isolated fixture\n')
        self.new.write_bytes((Path(service.__file__).parent/self.new.name).read_bytes())
        self.assertEqual(sha256(self.new.read_bytes()).hexdigest(),service.GUARD_V3)
        self.active.write_bytes(self.old)
        self.enterContext(patch.object(service,'GUARD_V2',sha256(self.old).hexdigest()))

    def test_update_preserves_verified_history_and_is_idempotent(self):
        f=self.f
        f.prepare()
        f.complete()
        before=service.replay(f.db)
        service.update_guard()
        self.assertEqual(self.new.read_bytes(),self.active.read_bytes())
        self.assertEqual(service.replay(f.db),before)
        with patch.object(service,'write',side_effect=AssertionError('repeat installation')):
            service.update_guard()

    def test_interrupted_two_leg_observation_rejects_publication(self):
        self.f.prepare()
        with self.assertRaisesRegex(SystemExit,'pending stage'):
            service.update_guard()
        self.assertEqual(self.active.read_bytes(),self.old)

    def test_unrecognized_code_cannot_replace_active_guard(self):
        self.new.write_text('# edited\n')
        with self.assertRaisesRegex(SystemExit,'Unexpected hedge execution revision'):
            service.update_guard()
        self.assertEqual(self.active.read_bytes(),self.old)
