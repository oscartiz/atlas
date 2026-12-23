"""Rebuild independent copies from the two paper extracts. No runtime handles."""
from unittest import TestCase
from unittest.mock import patch

from history import load
import recovery_replay as replay


class OfflineRestore(TestCase):
    def test_recover_both_real_paper_extracts(self):
        with patch('market._info',side_effect=AssertionError('offline only')), \
             patch('continuity.paths',side_effect=AssertionError('installation access')):
            report=replay.run()
        self.assertFalse(report['approved_for_trading'])
        self.assertEqual(report['primary']['accounts'],10)
        self.assertEqual(report['primary']['funding'],26)
        self.assertEqual(report['hedge']['accounts'],3)
        for k in ('primary','hedge'):
            row=report[k]
            self.assertLess(row['initial'],row['enrolled'])
            self.assertLess(row['enrolled'],row['restored'])
            self.assertEqual(row['gaps'],0)
            self.assertEqual(row['unsettled'],0)

    def test_fail_on_missing_intermediate_commit(self):
        data=load(replay.DATA)
        data['rows']['ledger'].pop(5)
        with self.assertRaises(ValueError):
            replay.replay(data)

    def test_failed_binding_to_installation_rejected(self):
        data=load(replay.DATA)
        data['deployment']['hedge'][1]='0'*64
        with self.assertRaisesRegex(ValueError,'deployment'):
            replay.replay(data)

    def test_changed_last_hedge_state_rejected(self):
        data=load(replay.DATA)
        data['rows']['history'][-1][2]='{}'
        with self.assertRaises(ValueError):
            replay.replay(data)
