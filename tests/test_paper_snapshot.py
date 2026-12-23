"""Evidence survives extraction without an installation, account or network."""
from unittest import TestCase
from unittest.mock import patch

from history import load
import paper_snapshot as snapshot


class PaperSnapshot(TestCase):
    def test_original_ledgers_offline(self):
        with patch('market._info',side_effect=AssertionError('unexpected network access')):
            report=snapshot.run()
        self.assertFalse(report['approved_for_trading'])
        primary=report['primary']
        self.assertAlmostEqual(primary['hours'],.85800722)
        self.assertEqual(primary['execution']['accounts'],10)
        self.assertEqual(primary['execution']['head'],primary['replay']['hash'])
        self.assertEqual(report['hedge']['phases'],dict(legacy=8,prepare=4,complete=4))

    def test_missing_history(self):
        rows=load(snapshot.DATA)
        rows['history'].pop(5)
        with self.assertRaises(ValueError):
            snapshot.verify(rows)

    def test_tampered_equity_curve(self):
        rows=load(snapshot.DATA)
        rows['curve'][0][1]+=1
        with self.assertRaises(ValueError):
            snapshot.verify(rows)

    def test_reject_unknown_tables(self):
        rows=load(snapshot.DATA)
        rows['spurious']=[]
        with self.assertRaises(ValueError):
            snapshot.verify(rows)
