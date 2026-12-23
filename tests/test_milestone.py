"""Shortened clock for archive edge cases. soak.py exercises the actual 720h threshold."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import atlas
from history import HOUR
import journal
import paper
from tests.test_paper import T,book,proposal
import uptime


class Archive(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root/'paper.sqlite3'
        self.daily = self.root/uptime.DAILY
        self.receipt = self.root/uptime.MILESTONE
        self.db = self.enterContext(closing(journal.connect(self.root)))
        self.report = paper.evidence()
        self.enterContext(patch.multiple(uptime,WINDOW=120000,REQUIRED=118800))
        self.enterContext(patch('atlas.now',side_effect=lambda:self.t))
        self.enterContext(patch('journal.now',side_effect=lambda:self.t))
        self.tick(0)
        self.tick(1)

    def tick(self,i):
        self.t = T+i*60000
        snap = book(self.t)
        snap['ETH']['decimals']=4
        paper.apply(self.db,self.t,proposal(self.t),snap,{},None,0)

    def run_archive(self):
        atlas.archive(self.db,self.report,self.root)

    def screen(self):
        screen = atlas.status(self.db,self.report)
        gate = next(g for g in screen['gates'] if g['name']=='30 paper days')
        self.assertEqual(gate['ok'],screen['uptime']['passed'])
        return screen['uptime']

    def test_audit_before_credit_and_replay_after_further_transactions(self):
        self.run_archive()
        self.assertFalse(self.screen()['passed'])
        self.assertFalse(uptime.due(self.db,self.root,self.t))
        self.tick(2)
        self.assertTrue(uptime.due(self.db,self.root,self.t))
        self.assertEqual(self.screen()['projected_ms'],120000)
        self.assertFalse(self.screen()['passed'])
        self.run_archive()
        self.assertTrue(self.screen()['passed'])
        original = self.receipt.read_bytes()
        self.tick(3)
        self.assertTrue(self.screen()['passed'])
        self.run_archive()
        self.assertEqual(self.receipt.read_bytes(),original)
        current = journal.verify(self.db)
        proof = uptime.verify_milestone(self.path,self.t)
        self.assertEqual(proof['marks'],3)
        self.assertNotEqual(current['hash'],proof['head'])
        self.assertEqual(current,journal.verify(self.db))
        journal.stop(self.db)
        self.assertFalse(self.screen()['passed'])
        self.assertEqual(uptime.verify_milestone(self.path,self.t),proof)

    def test_late_poll_loses_exact_trailing_overlap(self):
        self.tick(2)
        self.run_archive()
        self.t += 1200
        self.assertTrue(self.screen()['passed'])
        self.t += 1
        self.assertFalse(self.screen()['passed'])
        self.tick(3)
        self.assertTrue(self.screen()['passed'])

    def test_execution_audit_failure_preserves_daily_ledger_without_award(self):
        self.tick(2)
        with patch('paper_audit.audit',side_effect=ValueError('unexplained fill')):
            self.run_archive()
        self.assertFalse(json.loads(self.daily.read_text())['ok'])
        with closing(sqlite3.connect(self.root/'daily.sqlite3')) as backup:
            self.assertEqual(journal.verify(backup),journal.verify(self.db))
        self.assertFalse(self.receipt.exists())
        self.assertFalse(self.screen()['passed'])
        self.assertFalse(uptime.due(self.db,self.root,self.t+HOUR-1))
        self.assertTrue(uptime.due(self.db,self.root,self.t+HOUR))

    def test_stop_during_backup_blocks_publication(self):
        self.tick(2)
        real = uptime.replay
        def race(*args):
            result = real(*args)
            journal.stop(self.db)
            return result
        with patch.object(uptime,'replay',side_effect=race):
            self.run_archive()
        self.assertFalse(self.receipt.exists())
        self.assertFalse(self.screen()['passed'])

    def test_positive_review_is_bound_to_its_own_ledger(self):
        self.tick(2)
        self.run_archive()
        self.assertTrue(self.screen()['passed'])
        other = self.root/'other'
        with closing(journal.connect(other)) as second:
            for i in range(3):
                t=T+i*60000
                paper.apply(second,t,proposal(t,0.),book(t),{},None,0)
            for path in (self.daily,self.receipt):
                (other/path.name).write_bytes(path.read_bytes())
            self.assertFalse(atlas.status(second,self.report)['uptime']['passed'])
            with self.assertRaises(ValueError):
                uptime.verify_milestone(other/self.path.name,self.t)

    def test_damaged_receipt_fails_closed(self):
        self.tick(2)
        self.run_archive()
        row = json.loads(self.receipt.read_text())
        row['uptime']['credited_ms'] += 1
        self.receipt.write_text(json.dumps(row))
        self.assertFalse(self.screen()['passed'])
        with self.assertRaises(ValueError):
            uptime.verify_milestone(self.path,self.t)
        self.tick(3)
        self.run_archive()
        self.assertEqual(row,json.loads(self.receipt.read_text()))

    def test_daily_review_cannot_substitute_for_milestone(self):
        self.tick(2)
        self.run_archive()
        self.receipt.write_bytes(self.daily.read_bytes())
        self.assertFalse(self.screen()['passed'])
        with self.assertRaises((ValueError,KeyError)):
            uptime.verify_milestone(self.path,self.t)

    def test_failed_recheck_survives_auxiliary_report_failure(self):
        self.tick(2)
        self.run_archive()
        self.assertTrue(self.screen()['passed'])
        with patch('uptime.due',return_value=True),patch('paper_audit.audit',side_effect=ValueError('fill')),\
             patch('forward.summarize',side_effect=RuntimeError('summary failed')):
            with self.assertRaises(RuntimeError):
                self.run_archive()
        self.assertFalse(self.screen()['passed'])
        self.assertFalse(json.loads(self.daily.read_text())['ok'])

    def test_independent_stop_vetoes_applicable_ledger_even_without_control_row(self):
        self.tick(2)
        self.run_archive()
        with patch('continuity.managed',return_value=True),patch('continuity.stopped',return_value=True),\
             patch('continuity._anchor'),patch('continuity.check',return_value=dict(id=1000,pending=0)):
            check = uptime.live_check(self.db,lambda:self.t)
            self.assertTrue(check['ledger_eligible'])
            self.assertTrue(check['stop_requested'])
            self.assertFalse(check['eligible'])

    def test_create_only_and_recomputed_checksum_cannot_replace_execution_proof(self):
        self.tick(2)
        self.run_archive()
        row = json.loads(self.receipt.read_text())
        for key in ['checksum','verification','report','prospective','checkpoint']:
            row.pop(key)
        with self.assertRaises(FileExistsError):
            uptime.publish(self.root,row,journal.verify(self.db),journal.read(self.db),
                           atlas.status(self.db,self.report),{})
        saved = json.loads(self.receipt.read_text())
        saved.pop('checksum')
        saved['checkpoint']['covered'] += 1
        self.receipt.write_bytes(uptime.seal(saved))
        self.assertFalse(self.screen()['passed'])
        with self.assertRaises(ValueError):
            uptime.verify_milestone(self.path,self.t)

    def test_broken_daily_review_invalidates_gate_and_is_rebuilt(self):
        self.tick(2)
        self.run_archive()
        self.daily.write_text('{}')
        self.assertFalse(self.screen()['passed'])
        self.run_archive()
        self.assertTrue(self.screen()['passed'])
        with patch('journal.verify',side_effect=ValueError('corrupt curve')),patch('uptime.due',return_value=True):
            with self.assertRaises(ValueError):
                self.run_archive()
        self.assertFalse(self.screen()['passed'])

