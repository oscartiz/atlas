"""Preserve event timestamps independently of scheduled funding hours."""
import unittest
from unittest.mock import patch

from history import HOUR,load
import mix_timing as timing


class Timing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wire=load(timing.PAGES)['events']
        cls.data=timing.q.read()

    def test_all_clocks_have_four_hour_execution_separation_from_cutoff(self):
        r=timing.verify_saved()
        self.assertEqual(r['events'],9*17640)
        self.assertEqual(r['scored_cutoffs'],78)
        self.assertGreater(r['cutoff_events_after_hour'],0)
        self.assertEqual(r['min_before_base_trade_ms']+r['max_cutoff_lag_ms'],4*HOUR)
        self.assertEqual(r['min_before_late_trade_ms']-r['min_before_base_trade_ms'],4*HOUR)
        self.assertEqual(r['paper_hours'],0)
        self.assertFalse(r['approved_for_trading'])

    def test_moved_timestamp_cannot_match_correct_rate(self):
        first=self.wire['BTC'][0]
        with patch.dict(first,{'time':first['time']+HOUR}), self.assertRaisesRegex(ValueError,'clock'):
            timing.verify(self.data,self.wire)

    def test_equal_count_duplicate_hour_rejected(self):
        rows=self.wire['BTC']
        with patch.dict(self.wire,BTC=[rows[0]]+rows[:-1]), self.assertRaisesRegex(ValueError,'clock'):
            timing.verify(self.data,self.wire)

    def test_rate_substitution_or_shuffled_market_fails(self):
        first=self.wire['BTC'][0]
        for change in ({'coin':'ETH'},{'fundingRate':'0.01234567'}):
            with patch.dict(first,change), self.assertRaises(ValueError):
                timing.verify(self.data,self.wire)

