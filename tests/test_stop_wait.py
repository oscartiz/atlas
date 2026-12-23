"""Emergency polling and detection of in-place changes during full verification."""
from contextlib import closing
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase,skipUnless
from unittest.mock import patch

import continuity as c
import emergency
import emergency_drill as drill
import stop_check


class Wait(TestCase):
    def setUp(self):
        self.elapsed=0
        self.pauses=[]
        fake=SimpleNamespace(sleep=self.pause,monotonic=lambda:self.elapsed)
        self.enterContext(patch.object(emergency,'time',fake))

    def pause(self,seconds):
        self.elapsed+=seconds
        self.pauses.append(seconds)

    def test_only_full_replay_can_confirm(self):
        with drill.isolated() as clock:
            self.assertFalse(emergency.halt())
            def wait(seconds):
                self.pause(seconds)
                clock[0]+=seconds*1000
                # New workers can observe the request at different times.
                if self.elapsed==10:
                    drill.primary_tick(clock[0],False)
                if self.elapsed==20:
                    drill.hedge_tick(clock[0],False)
            with patch.object(emergency.time,'sleep',wait),patch.object(
                    emergency,'halt',side_effect=AssertionError('wait cannot request a stop')):
                row=emergency.wait_for_flat(30)
            self.assertTrue(row['verified_stopped_and_flat'],row)
            self.assertEqual((row['polls'],row['verification_attempts']),(3,1))
            self.assertEqual(self.pauses,[10,10])

    def test_open_positions_never_trigger_expensive_replay(self):
        with drill.isolated(),patch.object(stop_check,'capture') as capture:
            row=emergency.wait_for_flat(23)
            self.assertEqual(self.pauses,[10,10,3])
            self.assertEqual(row['polls'],4)
            self.assertFalse(row['verified_stopped_and_flat'])
            capture.assert_not_called()

    def test_retries_busy_operator_without_reissuing_halt(self):
        with drill.isolated() as clock:
            emergency.halt()
            clock[0]+=60000
            drill.primary_tick(clock[0],False)
            drill.hedge_tick(clock[0],False)
            old=emergency.report
            checks=[]
            def check(verify):
                checks.append(verify)
                if checks==[False,True]:
                    with c.lock('primary','operator'):
                        return old(verify)
                return old(verify)
            with patch.object(emergency,'report',side_effect=check):
                result=emergency.wait_for_flat(20)
            self.assertTrue(result['verified_stopped_and_flat'])
            self.assertEqual(checks,[False,True,False,True])
            self.assertEqual(self.pauses,[10])

    def test_bounded_polling_with_unavailable_ledger(self):
        with drill.isolated():
            path=c.paths('primary')[0]
            path.rename(path.with_suffix('.offline'))
            row=emergency.wait_for_flat(0)
            self.assertIn('problem',row['groups']['primary'])
            self.assertFalse(row['verified_stopped_and_flat'])
            self.assertFalse(path.exists())
            self.assertFalse(self.pauses)

    def test_wait_follows_an_initial_copy_race(self):
        with drill.isolated() as clock:
            self.assertFalse(emergency.halt())
            # The primary worker has committed, but the replica has yet to advance.
            with patch.object(c,'after_commit',return_value=True):
                clock[0]+=60000
                drill.primary_tick(clock[0],False)
            drill.hedge_tick(clock[0],False)
            self.assertIn('problem',emergency.report(False)['groups']['primary'])
            def catch_up(seconds):
                self.pause(seconds)
                c.publish('primary')
            with patch.object(emergency.time,'sleep',catch_up):
                result=emergency.wait_for_flat(20)
            self.assertTrue(result['verified_stopped_and_flat'])
            self.assertEqual(self.pauses,[10])

    def test_invalid_timer(self):
        for args in ((-1,2),(10,0),(10,True),(3601,3)):
            with self.assertRaises(ValueError):
                emergency.wait_for_flat(*args)


@skipUnless(shutil.which('zsh'),'macOS shortcut uses zsh')
class Shortcut(TestCase):
    def test_initial_warning_never_skips_wait_or_grants_success(self):
        # Execute a private copy of the shell script with a stand-in CLI.
        # The real emergency module and host workers cannot be reached.
        source=Path(__file__).resolve().parents[1]/'scripts'/'Halt paper trading.command'
        script=source.read_text()
        self.assertEqual(script.count('/opt/homebrew/bin/python3 -B core/emergency.py'),2)
        with TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'scripts').mkdir()
            (root/'core').mkdir()
            path=root/'scripts'/source.name
            path.write_text(script.replace('/opt/homebrew/bin/python3',shlex.quote(sys.executable)))
            for request,wait in ((1,0),(1,2),(0,0),(0,2)):
                with self.subTest(request=request,wait=wait):
                    calls=root/'calls'
                    calls.write_text('')
                    (root/'core'/'emergency.py').write_text(
                        "import sys\n"
                        "with open('calls','a') as out: print(sys.argv[1],file=out)\n"
                        f"raise SystemExit({request} if sys.argv[1]=='halt' else {wait})\n")
                    p=subprocess.run([shutil.which('zsh'),'-f',str(path)],cwd=root,
                                     capture_output=True,text=True,timeout=10)
                    self.assertEqual(p.returncode,wait)
                    self.assertEqual(calls.read_text().splitlines(),['halt','wait'])
                    self.assertEqual('Initial stop check failed' in p.stderr,bool(request))
                    self.assertEqual('stopped and flat' in p.stdout,not wait)


class ConcurrentMutation(TestCase):
    def setUp(self):
        self.clock=self.enterContext(drill.isolated())
        self.assertFalse(emergency.halt())
        self.tick()

    def tick(self):
        self.clock[0]+=60000
        drill.primary_tick(self.clock[0],False)
        drill.hedge_tick(self.clock[0],False)

    def verify(self,change):
        old=stop_check.recheck
        changed=[]
        def interrupt(bases):
            change()
            changed.append(True)
            old(bases)
        with patch.object(stop_check,'recheck',side_effect=interrupt):
            result=emergency.report(True)
        self.assertEqual(changed,[True])
        return result

    def test_old_primary_row_edit_without_new_observation(self):
        def damage():
            with closing(c.existing(c.paths('primary')[0],write=True)) as db,db:
                db.execute("UPDATE ledger SET body='{}' WHERE id=1")
        result=self.verify(damage)
        self.assertFalse(result['verified_stopped_and_flat'],result)
        self.assertIn('Previously verified history',result['groups']['primary']['problem'])

    def test_old_mirrored_hedge_row_edit_alongside_valid_tick(self):
        def damage():
            self.tick()
            with closing(c.existing(c.paths('hedge')[1],write=True)) as db,db:
                db.execute("UPDATE history SET payload='{}' WHERE id=1")
        result=self.verify(damage)
        self.assertFalse(result['verified_stopped_and_flat'],result)
        self.assertIn('Previously verified history',result['groups']['hedge']['problem'])

    def test_equal_old_equity_edits_to_both_copies(self):
        def damage():
            self.tick()
            for path in c.paths('primary'):
                with closing(c.existing(path,write=True)) as db,db:
                    db.execute('UPDATE curve SET covered=99 WHERE t=(SELECT MIN(t) FROM curve)')
        result=self.verify(damage)
        self.assertFalse(result['verified_stopped_and_flat'])
        self.assertIn('equity index changed',result['groups']['primary']['problem'])

    def test_worker_advances_again_during_prefix_pass(self):
        old=stop_check.compare_prefix
        checked=[]
        def advance(*args):
            checked.append(True)
            if len(checked)==1:
                self.tick()
            old(*args)
        with patch.object(stop_check,'compare_prefix',side_effect=advance):
            result=self.verify(self.tick)
        self.assertGreaterEqual(len(checked),5)
        self.assertTrue(result['verified_stopped_and_flat'],result)
        self.assertTrue(all(r['additional_observations']==2 for r in result['groups'].values()))

    def test_write_after_last_stable_check_denies_confirmation(self):
        old=stop_check.recheck
        changed=[]
        def late(bases):
            old(bases)
            self.tick()
            changed.append(True)
        with patch.object(stop_check,'recheck',side_effect=late):
            result=emergency.report(True)
        self.assertEqual(changed,[True])
        self.assertFalse(result['verified_stopped_and_flat'])
        self.assertTrue(emergency.report(True)['verified_stopped_and_flat'])

