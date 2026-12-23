import unittest

from history import load
import position_replay as p


class RecordedStatement(unittest.TestCase):
    def test_reproducible(self):
        statement=p.run()
        book=statement['positions']
        self.assertTrue(book['paper_only'])
        self.assertFalse(statement['approved_for_trading'])
        self.assertEqual(book['head'],statement['uptime']['head'])
        self.assertEqual((book['open_count'],book['closed_count'],book['pending']),(2,0,0))
        self.assertAlmostEqual(book['net'],1.2239431587548462)
        self.assertEqual(sum(t['settlements'] for t in book['open']),8)

    def test_mixed_history_fails(self):
        delta=load(p.DATA)
        delta['prior']='0'*64
        with self.assertRaises(ValueError):
            p.replay(delta)

    def test_missing_suffix_rejected(self):
        delta=load(p.DATA)
        delta['rows']['ledger'].pop(0)
        with self.assertRaises(ValueError):
            p.replay(delta)

