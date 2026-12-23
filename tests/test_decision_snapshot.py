"""The packaged decision proof binds both input streams to one ledger checkpoint."""
import unittest

import decision_snapshot as saved
from history import load


class DecisionSnapshot(unittest.TestCase):
    def test_replay_with_two_sided_inputs(self):
        result=saved.run()
        report=result['report']
        self.assertEqual(report['marks'],report['before_capture']+report['book_count'])
        self.assertEqual(report['book_gaps'],0)
        self.assertGreaterEqual(report['book_count'],3)
        self.assertEqual(report['head'],result['uptime']['head'])
        self.assertEqual(result['positions']['head'],report['head'])
        self.assertEqual(report['counts']['decisions'],report['counts']['no_order']+report['counts']['orders'])
        self.assertFalse(result['approved_for_trading'])
        self.assertEqual(len(report['accounts']),10)

    def test_unknown_ledger_prefix_and_input_extension_are_rejected(self):
        for key in ('bars','prior'):
            delta=load(saved.DATA)
            delta[key]='0'*64
            with self.assertRaises(ValueError):
                saved.replay(delta)

    def test_middle_book_omission_requires_review(self):
        delta=load(saved.DATA)
        del delta['books'][1]
        with self.assertRaisesRegex(ValueError,'incomplete decision statement'):
            saved.replay(delta)

