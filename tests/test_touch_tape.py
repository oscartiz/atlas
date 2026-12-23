"""The quote writer only sees synthetic payloads in a private temporary directory."""
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import zlib

import touch_tape as tape


def payload(t):
    return dict(t=t,kind='segment',events=[dict(coin='BTC',bid='51000',t=t)]*50)


def seal(row):
    body = [row['seq'],row['prev'],row['payload']]
    row['hash'] = sha256(json.dumps(body,separators=(',',':'),sort_keys=True).encode()).hexdigest()
    return row


class TouchTape(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.folder/'public.sqlite3'

    def create(self, n=6):
        with tape.Writer(self.path) as out:
            return [out.append(payload(i+1)) for i in range(n)]

    def test_simultaneous_snapshot_and_resume(self):
        with tape.Writer(self.path,keep=3) as out:
            self.assertIsNone(out.latest())
            self.assertEqual(tape.tail(self.path),[])
            self.assertEqual(tape.verify(self.path),dict(count=0,first=0,last=0,head=tape.ZERO))
            item = payload(10)
            a = out.append(item)
            item['events'].clear()
            self.assertEqual(a,seal(dict(seq=1,prev=tape.ZERO,payload=payload(10))))
            with closing(sqlite3.connect(self.path)) as reader:
                reader.execute('BEGIN')
                before = reader.execute('SELECT * FROM quotes').fetchall()
                self.assertLess(len(before[0][2]),len(json.dumps(a['payload'])))
                self.assertEqual(json.loads(zlib.decompress(before[0][2])),a['payload'])
                b,c,d = [out.append(payload(t)) for t in (10,12,15)]
                self.assertEqual(reader.execute('SELECT * FROM quotes').fetchall(),before)
            self.assertEqual(tape.tail(self.path),[b,c,d])
            self.assertEqual(tape.tail(self.path,1),[d])
            self.assertEqual(tape.verify(self.path),dict(count=3,first=2,last=4,head=d['hash']))
        with tape.Writer(self.path,keep=1) as out:
            self.assertEqual(out.latest(),d)
            self.assertEqual(tape.tail(self.path),[d])
            e = out.append(payload(15))
            self.assertEqual((e['seq'],e['prev']),(5,d['hash']))
            self.assertEqual(tape.tail(self.path),[e])
        self.assertTrue(tape.check([a,b,c,d,e]))
        self.assertTrue(tape.check([d,e]))

    def test_input_types_and_clock(self):
        with tape.Writer(self.path) as out:
            anchor = out.append(dict(t=2))
            for invalid in ([],{},dict(t=True),dict(t=1),dict(t=0),dict(t=3.),dict(t=4,x=(4,)),
                            dict(t=3,x=float('nan')),dict(t=4,x={12:'1'})):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    out.append(invalid)
            self.assertEqual(out.latest(),anchor)
        for invalid in [True,0,-1,1.5]:
            with self.assertRaises(ValueError):
                tape.Writer(self.path,keep=invalid)
            with self.assertRaises(ValueError):
                tape.tail(self.path,invalid)

    def test_exported_row_chain_checks_shape_hash_link_order_clock(self):
        a,b,c = self.create(3)
        edited = deepcopy(b)
        edited['payload']['events'][0]['bid'] = '51001'
        before = seal(dict(c,payload=payload(1)))
        for rows in ([a,edited,c],[a,c],[b,b],[c,b],[a,dict(b,extra=1)],
                     [a,seal(dict(b,prev='a'*64))],[seal(dict(a,prev='a'*64))],
                     [seal(dict(c,prev=tape.ZERO))],[b,before],[dict(a,seq=True)]):
            with self.assertRaises(ValueError):
                tape.check(rows)

    def test_detect_storage_damage_even_after_close(self):
        for i,query in enumerate((
                "UPDATE quotes SET hash='bad' WHERE seq=4",
                "UPDATE quotes SET payload=x'1234' WHERE seq=3",
                "DELETE FROM quotes WHERE seq=2",
                "DELETE FROM quotes WHERE seq=6",
                "DELETE FROM quotes WHERE seq=1",
                "UPDATE receipt SET head=base",
                "DELETE FROM receipt")):
            with self.subTest(query=query):
                self.path = self.folder/f'fault-{i}'
                self.create()
                with closing(sqlite3.connect(self.path)) as db, db:
                    db.execute(query)
                for method in (tape.tail,tape.verify):
                    with self.assertRaises(ValueError):
                        method(self.path)
                with self.assertRaises(ValueError), tape.Writer(self.path,keep=1):
                    self.fail('accepted a damaged prefix during restart')

    def test_transaction_fails_after_insert_and_prune(self):
        with tape.Writer(self.path,keep=2) as out:
            old = [out.append(payload(i)) for i in (1,2)]
            with patch.object(tape,'_save',side_effect=OSError('receipt failure')):
                with self.assertRaises(OSError):
                    out.append(payload(3))
            self.assertEqual(tape.tail(self.path),old)
            self.assertEqual(out.latest(),old[-1])
            self.assertEqual(out.append(payload(4))['seq'],3)

    def test_process_crash_during_prune_keeps_last_commit(self):
        script = """
import os,sys,touch_tape as t
with t.Writer(sys.argv[1],keep=1) as out:
    out.append(dict(t=21))
    t._save=lambda *args: os._exit(73)
    out.append(dict(t=22))
"""
        result = subprocess.run([sys.executable,'-B','-c',script,str(self.path)],timeout=10,
                                cwd=Path(tape.__file__).parent)
        self.assertEqual(result.returncode,73)
        with tape.Writer(self.path) as out:
            self.assertEqual(out.latest()['payload'],dict(t=21))
            self.assertEqual(out.append(payload(25))['seq'],2)
        self.assertEqual(tape.verify(self.path)['count'],2)

    def test_missing_invalid_or_replaced_paths_and_stale_writer(self):
        with self.assertRaises(ValueError):
            tape.tail(self.path)
        self.assertFalse(self.path.exists())
        self.path.touch()
        with self.assertRaises(ValueError), tape.Writer(self.path):
            self.fail()
        other = self.folder/'alternative'
        with tape.Writer(other) as first, tape.Writer(other) as second:
            first.append(payload(1))
            with self.assertRaises(ValueError):
                second.append(payload(2))
        symlink = self.folder/'symlink'
        symlink.symlink_to(other)
        with self.assertRaises(ValueError):
            tape.verify(symlink)
        with self.assertRaises(ValueError), tape.Writer(symlink):
            self.fail()
        linked = self.folder/'hardlink'
        os.link(other,linked)
        with self.assertRaises(ValueError), tape.Writer(linked):
            self.fail()

    def test_orphaned_wal_and_concurrent_interior_change(self):
        missing = self.folder/'orphan'
        (self.folder/'orphan-wal').touch()
        with self.assertRaises(ValueError), tape.Writer(missing):
            self.fail()
        self.assertFalse(missing.exists())
        self.create()
        with tape.Writer(self.path) as out:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("DELETE FROM quotes WHERE seq=3")
            with self.assertRaises(ValueError):
                out.append(payload(7))
            with self.assertRaises(ValueError):
                out.latest()
