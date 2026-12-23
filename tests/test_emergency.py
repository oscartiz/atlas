"""Exercise the registered source path on disposable clones. Never contact a worker."""
from contextlib import closing
import unittest
from unittest.mock import patch

import atlas
import continuity as c
import emergency
import emergency_drill as drill
import history
import journal


class EmergencyTests(unittest.TestCase):
    def test_reproduces_balances_and_hashes(self):
        self.assertTrue(drill.run()['observations'][-1]['verified'])

    def test_both_markers_precede_the_first_ledger_even_if_missing(self):
        with drill.isolated():
            path=c.paths('primary')[0]
            path.rename(path.with_suffix('.away'))
            def fail(*args):
                self.assertTrue(all(c.stopped(k) for k in emergency.EXPECTED))
                raise OSError('first ledger unavailable')
            with patch.object(atlas,'control',side_effect=fail):
                self.assertEqual(emergency.halt(),{'primary ledger':'first ledger unavailable'})
            result=emergency.report(True)
            self.assertFalse(path.exists())
            self.assertFalse(result['verified_stopped_and_flat'])
            self.assertTrue(result['groups']['hedge']['latched'])
            self.assertEqual(result['groups']['hedge']['open_legs'],6)
            self.assertIn('problem',result['groups']['primary'])

    def test_unregistered_copy_cannot_halt(self):
        with drill.isolated():
            history.DEPLOYED.write_text('/a/different/copy')
            with self.assertRaises(ValueError):
                emergency.halt()
            self.assertFalse(any(c.stopped(k) for k in emergency.EXPECTED))

    def test_stale_unmirrored_or_changed_records_cannot_verify(self):
        with drill.isolated() as clock:
            self.assertFalse(emergency.halt())
            clock[0]+=60000
            drill.primary_tick(clock[0],False)
            drill.hedge_tick(clock[0],False)
            self.assertTrue(emergency.report(True)['verified_stopped_and_flat'])
            self.assertFalse(emergency.report()['verified_stopped_and_flat'])
            clock[0]+=180001
            self.assertFalse(emergency.report(True)['verified_stopped_and_flat'])
            clock[0]-=180001
            original=c.drill
            def change(*args):
                result=original(*args)
                if args[1]=='hedge':
                    with closing(c.existing(c.paths('primary')[0],write=True)) as db:
                        journal.error(db,TimeoutError('late outage'))
                return result
            with patch.object(c,'drill',side_effect=change):
                self.assertFalse(emergency.report(True)['verified_stopped_and_flat'])
            result=emergency.report(True)
            self.assertIn('problem',result['groups']['primary'])
            self.assertFalse(result['verified_stopped_and_flat'])

    def test_damaged_history_is_not_verified_even_when_flat(self):
        with drill.isolated() as clock:
            emergency.halt()
            clock[0]+=60000
            drill.primary_tick(clock[0],False)
            drill.hedge_tick(clock[0],False)
            with closing(c.existing(c.paths('hedge')[1],write=True)) as db,db:
                db.execute("UPDATE history SET payload='{}' WHERE id=1")
            result=emergency.report(True)
            self.assertEqual(result['groups']['hedge']['open_legs'],0)
            self.assertIn('problem',result['groups']['hedge'])
            self.assertFalse(result['verified_stopped_and_flat'])

    def test_corruption_at_start_of_primary_copy_blocks_release(self):
        with drill.isolated() as clock:
            emergency.halt()
            clock[0]+=60000
            drill.primary_tick(clock[0],False)
            path,mirror=c.paths('primary')
            with closing(c.existing(mirror,write=True)) as db,db:
                db.execute("UPDATE ledger SET message='changed' WHERE id=1")
            with self.assertRaisesRegex(ValueError,'corruption'):
                atlas.control(path.parent,True)
            self.assertTrue(c.stopped('primary'))
            self.assertTrue(emergency.inspect('primary')['latched'])

    def test_concurrent_operator_cannot_produce_a_verified_stop(self):
        with drill.isolated() as clock:
            emergency.halt()
            clock[0]+=60000
            drill.primary_tick(clock[0],False)
            drill.hedge_tick(clock[0],False)
            with c.lock('primary','operator'):
                result=emergency.report(True)
                self.assertFalse(result['verified_stopped_and_flat'])
                self.assertIn('busy',result['groups']['primary']['problem'])
            self.assertTrue(emergency.report(True)['verified_stopped_and_flat'])
            atlas.control(c.paths('primary')[0].parent,True)
            self.assertFalse(emergency.report(True)['verified_stopped_and_flat'])
            self.assertTrue(c.stopped('hedge'))

    def test_damage_only_in_active_ledger_is_not_hidden_by_healthy_copy(self):
        with drill.isolated() as clock:
            emergency.halt()
            clock[0]+=60000
            drill.primary_tick(clock[0],False)
            drill.hedge_tick(clock[0],False)
            with closing(c.existing(c.paths('hedge')[0],write=True)) as db,db:
                db.execute("UPDATE history SET payload='{}' WHERE id=1")
            result=emergency.report(True)
            self.assertIn('problem',result['groups']['hedge'])
            self.assertFalse(result['verified_stopped_and_flat'])
