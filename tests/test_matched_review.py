"""Forward replay on isolated, synthetic midnight observations. No installed state."""
from contextlib import closing
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import atlas
import book_tape
import cohort
import decision_audit
import decision_review
import discovery
from history import COINS, DAY, EVIDENCE, canonical, digest, load, save
import journal
import matched_review as review
import paper
import uptime


class Review(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = cohort.protocol()
        cls.t = cls.p['start']
        cls.base = Path(cls.enterClassContext(TemporaryDirectory()))
        data = load()
        for c, rows in load(EVIDENCE/'decision-bars.json.gz').items():
            data[c].extend(rows)
        save(cls.base/'rolling.gz', data)
        part, signals = decision_audit.locked_models(data, cls.t-DAY)
        trial = discovery.run(part, None)
        discovery.attach(signals, trial, None)
        with closing(journal.connect(cls.base)) as db:
            for dt in (-120_000, -60_000, 0):
                t = cls.t+dt
                quotes = {c: dict(t=t, mark=px, oracle=px, bids=[[px-.1, 50.]],
                                  asks=[[px+.1, 50.]], funding=0., oi=1e5, volume=1e9,
                                  decimals=d) for c, px, d in [('BTC', 48000., 5), ('ETH', 1600., 4)]}
                paper.apply(db,t,signals,quotes,{c:{cls.t:.00001} for c in COINS},None,t,trial=trial)
                book_tape.append(cls.base, db, quotes)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))/'test'
        copytree(self.base, self.root)
        self.db = self.enterContext(closing(journal.connect(self.root)))
        self.enterContext(patch.object(review, 'TRIAL', self.t-120_000))
        self.enterContext(patch('atlas.now', return_value=self.t+1))
        self.enterContext(patch('matched_review.now', return_value=self.t+1))
        self.enterContext(patch('continuity.managed', return_value=True))
        self.enterContext(patch('atlas.STATE', self.root))
        atlas.archive(self.db, paper.evidence(), self.root)

    def view(self):
        return review.display(self.db, self.root, self.t+1)

    def test_full_baseline_and_standalone_replay(self):
        self.assertEqual(self.view()['phase'], 'pending')
        head = journal.head(self.db)
        review.advance(self.root)
        view = self.view()
        self.assertEqual(view['phase'], 'observing', view)
        self.assertEqual(view['days'], 0)
        self.assertEqual(view['audit']['accounts'], 10)
        self.assertEqual(view['audit']['baseline'], self.t-60_000)
        self.assertEqual(view['audit']['books'], 1)
        self.assertTrue(view['audit']['verified'])
        self.assertFalse(view['approved_for_trading'])
        self.assertEqual(view['rows'], [])
        with patch('decision_audit.replay', side_effect=AssertionError('duplicate full replay')):
            review.advance(self.root)
        review._replayed.pop(self.root)
        self.assertEqual(self.view()['phase'], 'pending')
        self.assertEqual(review.verify(self.root)['review'], view)
        self.assertEqual(self.view(), view)
        self.assertEqual(head, journal.head(self.db))

    def test_resealed_raw_result_or_null_anchor_cannot_pass(self):
        review.advance(self.root)
        path = self.root/review.RAW
        original = json.loads(path.read_text())
        for change in (dict(anchor=None), dict(days=90, phase='complete'), dict(anchor=[1, 'a'*64])):
            edited = dict(original, **change)
            edited.pop('checksum')
            path.write_bytes(uptime.seal(edited))
            self.assertEqual(self.view()['phase'], 'pending')
            with self.assertRaises(ValueError):
                review.verify(self.root)

    def test_resealing_both_outputs_cannot_replace_the_replay(self):
        review.advance(self.root)
        path = self.root/review.RESULT
        data = json.loads(path.read_text())
        data['audit']['books'] += 1
        data['audit'].pop('checksum')
        data['audit']['checksum'] = digest(data['audit'])
        data.pop('checksum')
        path.write_bytes(uptime.seal(data))
        self.assertEqual(self.view()['phase'], 'pending')
        with self.assertRaisesRegex(ValueError, 'differs from reconstruction'):
            review.verify(self.root)

    def test_failed_execution_revokes_result_and_cannot_freeze_review(self):
        review.advance(self.root)
        self.assertTrue(self.view()['audit']['verified'])
        with patch('uptime.due', return_value=True), patch('cohort.cache') as cache,\
             patch('uptime.replay', side_effect=ValueError('unexplained fill')):
            atlas.archive(self.db, paper.evidence(), self.root)
        cache.assert_not_called()
        self.assertEqual(self.view()['phase'], 'pending')
        with self.assertRaisesRegex(ValueError, 'execution audit'):
            review.advance(self.root)

    def test_failure_between_replays_is_visible(self):
        review.advance(self.root)
        (self.root/review.ERROR).write_text('{}')
        self.assertEqual(self.view()['phase'], 'pending')
        self.assertFalse(self.view()['rows'])

    def test_newer_decision_error_requires_fresh_replay_even_after_resolution(self):
        review.advance(self.root)
        (self.root/decision_review.ERROR).write_text(canonical(dict(t=self.t,stage='verification')))
        with patch('decision_review.read',return_value=dict(checked=self.t-1)):
            self.assertEqual(self.view()['phase'], 'pending')
        with patch('decision_review.read',return_value=dict(checked=self.t+1)):
            self.assertEqual(self.view()['phase'], 'pending')
            review.advance(self.root)
            self.assertTrue(self.view()['audit']['verified'])

    def test_missing_observer_cannot_prevent_a_new_backup(self):
        with patch.dict('sys.modules', {'matched_review': None}), patch('uptime.due',return_value=True):
            atlas.archive(self.db, paper.evidence(), self.root)
            self.assertFalse(atlas.comparison(self.db,self.root,self.t)['rows'])
        self.assertTrue(json.loads((self.root/uptime.DAILY).read_text())['ok'])
        self.assertTrue((self.root/'daily.sqlite3').exists())

    def test_earlier_commit_after_cutoff_invalidates_evidence(self):
        review.advance(self.root)
        with journal.transaction(self.db, self.t-5) as (_, emit):
            emit('control', 'Halt latched by operator')
        self.assertEqual(self.view()['phase'], 'pending')
        with self.assertRaises(ValueError):
            review.verify(self.root)

    def test_missing_baseline_book_withholds_score(self):
        rows = list(book_tape.rows(self.root, self.db))
        with patch('book_tape.rows', return_value=iter([rows[0], rows[2]])):
            review.advance(self.root)
        self.assertEqual(self.view()['phase'], 'invalid')
        self.assertFalse(self.view()['audit']['verified'])
        self.assertIn('order book', self.view()['errors'][0])

    def test_rollover_requires_new_execution_audit(self):
        review.advance(self.root)
        self.assertEqual(review.display(self.db, self.root, self.t+DAY)['phase'], 'pending')
        row = dict(ok=True, t=self.t, uptime=dict(last_ok=self.t-1))
        with patch('uptime.cached', return_value=row):
            self.assertTrue(review.needs_boundary(self.db, self.root, self.t))
            with self.assertRaisesRegex(ValueError, 'midnight'):
                review.advance(self.root)

    def test_earlier_frozen_review_cannot_be_silently_replaced(self):
        interim, end = self.p['interim'], self.p['end']
        pair = tuple(json.loads(uptime.seal(dict(marker=i))) for i in (1, 2))
        review.issue(self.root, self.p, interim, {interim: pair})
        path = self.root/'review-30.json'
        self.assertEqual(json.loads(path.read_text()), pair[0])
        path.write_text('{"changed":true}')
        with self.assertRaisesRegex(ValueError, 'Fixed review differs'):
            review.issue(self.root, self.p, end, {interim: pair, end: pair})
        self.assertEqual(path.read_text(), '{"changed":true}')
        self.assertFalse((self.root/'review-90.json').exists())

    def test_forecast_veto_preserves_registered_score(self):
        raw = dict(rows=[dict(name=n, role=r, eligible=r=='model', failures=[])
                    for n,r in [('Discovery','model'),('Carry blend','model'),('Capped long','benchmark')]],
                   errors=[], phase='complete')
        seen = canonical(raw)
        audit = dict(verified=True, holds={'Discovery':['Forecast unavailable']})
        self.assertEqual([x['eligible'] for x in review.presentation(raw,audit)['rows']], [False,True,False])
        audit['holds']['Capped long'] = ['Forecast unavailable']
        self.assertFalse(any(x['eligible'] for x in review.presentation(raw,audit)['rows']))
        self.assertEqual(canonical(raw),seen)

