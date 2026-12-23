"""Synthetic four-hour inputs for the weekly voting and exposure checks."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

import breadth as b
from breadth_check import verify
from history import BAR, DAY, digest


def bars(days=67, bears=3, names='ABCD', volatile=False):
    data = {}
    for i, coin in enumerate(names):
        rows = []
        for j in range(6*days):
            d = j//6
            price = 100 + (-1 if i < bears else 1)*d*.2
            if volatile:
                price *= 1 + (-1)**d*(.025 + .012*i)
            rows.append(dict(t=21_000*DAY+j*BAR, c=price, v=10000., rates=[i*.000001]*4))
        data[coin] = rows
    data['BTC'] = deepcopy(data['A'])
    return data


def reseal(signal):
    signal['id'] = digest({k:v for k,v in signal.items() if k != 'id'})[:20]


class WeeklyBreadth(TestCase):
    def test_correlated_market_scales_all_names_including_the_rising_one(self):
        data = bars(days=74, volatile=True)
        points = b.calendar(data, 60, 74)
        p = points[60]
        self.assertEqual(p['down'], 3)
        self.assertEqual(p['strength'], .5)
        self.assertLess(p['scale'], 1.)
        self.assertAlmostEqual(p['volatility']*p['scale'], .003)
        w = p['policies'][b.NAME]
        self.assertEqual(set(w), set('ABCD'))
        self.assertLess(w['A'], w['D'])
        self.assertLess(w['D'], 0)
        self.assertEqual(p['policies'][b.SELECT]['D'], 0.)
        self.assertAlmostEqual(sum(map(abs,w.values())), .12*p['scale'])
        with patch('breadth.point', side_effect=AssertionError('shared forecast')), \
             patch('breadth.risk', side_effect=AssertionError('shared estimator')):
            check = verify(data, points, 60, 74)
        self.assertEqual((check['weeks'], check['traded_weeks'], check['abstentions']), (2,2,0))
        self.assertLess(check['max_weight_error'], 1e-12)

    def test_tied_vote_and_minimum_volume_are_distinct_abstentions(self):
        data = bars(bears=2)
        for row in data['D']:
            row.update(c=100., v=0.)
        data['D'][359]['v'] = 140_000.
        points = b.calendar(data, 60, 67)
        p = points[60]
        self.assertEqual(p['eligible'], list('ABCD'))
        self.assertEqual(p['inputs']['D']['volatility'], .015)
        self.assertFalse(p['inputs']['D']['down'])
        self.assertFalse(p['policies'][b.NAME])
        self.assertTrue(p['policies'][b.PASSIVE])
        self.assertEqual(verify(data, points, 60, 67)['abstentions'], 1)
        data['D'][359]['v'] -= .01
        points = b.calendar(data, 60, 67)
        self.assertEqual(points[60]['eligible'], list('ABC'))
        self.assertFalse(any(points[60]['policies'].values()))
        self.assertEqual(verify(data, points, 60, 67)['traded_weeks'], 0)

    def test_funding_tie_across_either_rank_cut_prevents_a_spread(self):
        for left, right in [('B','C'), ('D','E')]:
            data = bars(names='ABCDEF', bears=4)
            for target, other in zip(data[left], data[right], strict=True):
                target['rates'] = list(other['rates'])
            amount = data[left][359]['rates'][0]
            data[left][359]['rates'][:2] = [2*amount, 0.]
            points = b.calendar(data, 60, 67)
            self.assertFalse(points[60]['policies'][b.FUND])
            self.assertEqual(verify(data, points, 60, 67)['traded_weeks'], 1)

    def test_ignored_btc_and_execution_bar_cannot_enter_signal(self):
        data = bars()
        points = b.calendar(data, 60, 67)
        for row in data['BTC']:
            row.update(c=1., v=0., rates=[])
        data['A'][360].update(c=1_000_000., v=0., rates=[])
        self.assertEqual(b.calendar(data, 60, 67), points)
        self.assertEqual(verify(data, points, 60, 67)['traded_weeks'], 1)
        data['A'][359]['v'] += 1
        with self.assertRaisesRegex(ValueError, 'Unbound signal'):
            verify(data, points, 60, 67)

    def test_forged_source_cannot_include_future_or_missing_inputs(self):
        for fields in [dict(t=21_060*DAY), dict(rates=[0.]*3), dict(rates=[.006]*4)]:
            data = bars()
            points = b.calendar(data, 60, 67)
            data['A'][359].update(fields)
            with self.assertRaises(ValueError):
                b.calendar(data, 60, 67)
            points[60]['source'] = digest({c:data[c][:360] for c in 'ABCD'})
            reseal(points[60])
            with self.assertRaises(ValueError):
                verify(data, points, 60, 67)

    def test_resealed_candidate_and_every_reference_still_need_correct_targets(self):
        data = bars(volatile=True)
        points = b.calendar(data, 60, 67)
        for name in [b.NAME, *b.REFS]:
            with self.subTest(name=name):
                forged = deepcopy(points)
                weights = forged[60]['policies'][name]
                if weights:
                    weights[next(iter(weights))] *= .5
                else:
                    weights['A'] = -.01
                reseal(forged[60])
                with self.assertRaises(ValueError):
                    verify(data, forged, 60, 67)

    def test_reject_missing_week_wrong_clock_and_untrue_votes(self):
        data = bars(days=74)
        points = b.calendar(data, 60, 74)
        with self.assertRaisesRegex(ValueError, 'schedule'):
            verify(data, {60:points[60]}, 60, 74)
        for fields in (dict(last_label=points[67]['asof']+1), dict(down=4), dict(scale=.5)):
            forged = deepcopy(points)
            forged[67].update(fields)
            reseal(forged[67])
            with self.assertRaises(ValueError):
                verify(data, forged, 60, 74)
        points[60]['id'] = '0'*20
        with self.assertRaisesRegex(ValueError, 'Unbound signal'):
            verify(data, points, 60, 74)
