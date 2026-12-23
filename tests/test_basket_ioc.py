"""Small, synthetic quote sequences for the short basket and its immediate unwind."""
from decimal import Decimal as D
from unittest import TestCase

import basket_ioc as ioc
from history import HOUR


def book(t, decimals):
    return dict(t=t, decimals=decimals, mark=1., oracle=1., oi=200., volume=4e7,
                funding=.00001, bids=[[.9999, 2000.]], asks=[[1.0001, 2000.]])


def window(start=100_000):
    return [dict(started=t-100, received=t+100,
                 books=dict(TRX=book(t, 0), SEI=book(t, 0), UNI=book(t, 1)))
            for t in range(start, start+15_000, 3000)]


def path(result):
    return [(o['frame'], D(o['qty']), D(o['filled'])) for o in result['orders']]


class BasketIOC(TestCase):
    def test_future_price_move_cannot_change_submission_or_get_a_second_entry(self):
        frames = window()
        baseline = ioc.run({'TRX': 100}, frames)['orders'][0]
        frames[1]['books']['TRX'].update(mark=.998, bids=[[.9979, 200.]], asks=[[.9981, 200.]])
        r = ioc.run({'TRX': 100}, frames)
        order, = r['orders']
        for key in ('frame', 'coin', 'qty', 'limit'):
            self.assertEqual(order[key], baseline[key])
        self.assertEqual(D(order['limit']), D('.999'))
        self.assertEqual(path(r), [(0, -100, 0)])
        self.assertEqual((r['entry'], r['flat'], D(r['fees']), D(r['net'])), ('none', True, 0, 0))

    def test_inward_tick_limits_lot_floor_and_sale_minimum(self):
        frames = window()
        for f in frames:
            f['books']['TRX']['asks'][0][0] = 1.0002
        # Midpoint 1.00005. Unrounded limits are 0.99904995 and 1.00105005.
        r = ioc.run({'TRX': 100}, frames)
        self.assertEqual(path(r), [(0, -99, -99), (1, 99, 99)])
        self.assertEqual([D(o['limit']) for o in r['orders']], [D('.99905'), D('1.001')])
        self.assertEqual(ioc.run({'TRX': 12}, window())['orders'], [])

    def test_marginal_price_controls_each_fill_and_only_the_residual_is_retried(self):
        frames = window()
        frames[1]['books']['TRX']['bids'] = [[.9999, 60.], [.999, 25.], [.9989, 100.]]
        frames[2]['books']['TRX']['asks'] = [[1.0001, 15.], [1.001, 25.], [1.0011, 150.]]
        r = ioc.run({'TRX': 100}, frames)
        self.assertEqual((r['entry'], r['flat']), ('partial', True))
        self.assertEqual(path(r), [(0, -100, -85), (1, 85, 40), (2, 45, 45)])
        self.assertEqual([D(o['canceled']) for o in r['orders']], [15, 45, 0])
        self.assertEqual([o['reduce_only'] for o in r['orders']], [False, True, True])
        self.assertEqual([D(o['shortfall']) for o in r['orders']],
                         [D('.031'), D('.0265'), D('.0045')])
        amounts = [D('84.969'), D('40.0265'), D('45.0045')]
        self.assertEqual([D(o['notional']) for o in r['orders']], amounts)
        fees = sum(amounts)*D('.00045')
        self.assertEqual(D(r['fees']), fees)
        self.assertEqual(D(r['net']), amounts[0]-amounts[1]-amounts[2]-fees)

    def test_cover_limit_reprices_only_when_a_new_attempt_is_made(self):
        frames = window()
        for f in frames[2:]:
            f['books']['TRX'].update(mark=1.002, bids=[[1.0019, 200.]], asks=[[1.0021, 200.]])
        r = ioc.run({'TRX': 100}, frames)
        self.assertEqual(path(r), [(0, -100, -100), (1, 100, 0), (2, 100, 100)])
        self.assertEqual([D(o['limit']) for o in r['orders'][1:]], [D('1.001'), D('1.003')])
        self.assertTrue(r['flat'])

    def test_three_partial_covers_cannot_report_flat_or_realized_net(self):
        frames = window()
        for f in frames[2:]:
            f['books']['TRX']['asks'][0][1] = 20.
        r = ioc.run({'TRX': 100}, frames)
        self.assertEqual(path(r), [(0, -100, -100), (1, 100, 20), (2, 80, 20), (3, 60, 20)])
        self.assertEqual((r['entry'], D(r['positions']['TRX'])), ('full', -40))
        self.assertFalse(r['flat'])
        self.assertIsNone(r['net'])

    def test_stress_floors_each_level_and_small_covers_bypass_entry_checks(self):
        frames = window()
        frames[0]['books']['UNI']['bids'][0][1] = 100.
        frames[1]['books']['UNI'].update(bids=[[.9999, 10.9], [.9998, 10.9], [.9997, .9]],
                                         asks=[[1.0006, 500.]])
        r = ioc.run({'UNI': 100}, frames, pct=10)
        # 1 + 1 + 0 units, even though flooring the aggregate gives 2.2.
        self.assertEqual(path(r), [(0, -100, -2), (1, 2, 2)])
        self.assertTrue(r['flat'])

    def test_spread_veto_applies_per_leg_or_to_original_basket(self):
        frames = window()
        frames[0]['books']['SEI'].update(bids=[[.9996, 200.]], asks=[[1.0004, 200.]])
        amounts = {'TRX': 100, 'SEI': 100}
        self.assertEqual(ioc.run(amounts, frames, 'Together')['orders'], [])
        r = ioc.run(amounts, frames, 'Separate')
        self.assertEqual((r['entry'], r['flat']), ('partial', True))
        self.assertEqual([o['coin'] for o in r['orders']], ['TRX', 'TRX'])

    def test_reserve_requires_twice_the_depth_on_both_sides_without_upsizing(self):
        for side in ('bids', 'asks'):
            with self.subTest(side=side):
                frames = window()
                level = frames[0]['books']['TRX'][side][0]
                level[1] = 99.
                self.assertEqual(ioc.run({'TRX': 100}, frames)['orders'], [])
                level[1] = 199.
                self.assertEqual(ioc.run({'TRX': 100}, frames)['entry'], 'full')
                self.assertEqual(ioc.run({'TRX': 100}, frames, 'Reserve')['orders'], [])
                level[1] = 200.
                r = ioc.run({'TRX': 100}, frames, 'Reserve')
                self.assertEqual(path(r), [(0, -100, -100), (1, 100, 100)])

    def test_unusable_initial_books_cannot_authorize_orders(self):
        for change in (dict(t=90_099), dict(t=102_101), dict(mark=1.02),
                       dict(decimals=1), dict(bids=[[1.0002, 200.]]),
                       dict(bids=[[.9999, 101.5]]), dict(asks=[[1.00011, 200.]]),
                       dict(bids=[[.9999, 200.], [.9999, 50.]])):
            with self.subTest(change=change):
                frames = window()
                frames[0]['books']['TRX'].update(change)
                self.assertEqual(ioc.run({'TRX': 100}, frames)['orders'], [])

    def test_uncertain_entry_freezes_only_the_affected_market(self):
        for before, after in ((100_000, 100_100), (101_500, 101_400)):
            with self.subTest(before=before, after=after):
                frames = window()
                frames[0]['books']['TRX']['t'] = before
                frames[1]['books']['TRX']['t'] = after
                r = ioc.run({'TRX': 100, 'SEI': 100}, frames)
                self.assertEqual((r['entry'], r['flat'], r['net']), ('unknown', False, None))
                trx, = [o for o in r['orders'] if o['coin']=='TRX']
                self.assertIsNone(trx['filled'])
                self.assertIsNone(r['positions']['TRX'])
                self.assertEqual(D(r['positions']['SEI']), 0)
                self.assertEqual([D(o['filled']) for o in r['orders'] if o['coin']=='SEI'], [-100, 100])

    def test_fresh_following_book_still_expires_after_fifteen_seconds(self):
        for lag, expected in ((15_000, 'full'), (15_001, 'unknown')):
            with self.subTest(lag=lag):
                frames = window()
                frames[1:] = window(frames[0]['received']+lag)[:4]
                r = ioc.run({'TRX': 100}, frames)
                self.assertEqual(r['entry'], expected)
                self.assertEqual(r['flat'], expected=='full')

    def test_missing_cover_result_withholds_net_and_prohibits_another_buy(self):
        frames = window()
        del frames[2]['books']
        frames[2]['failure'] = 'TimeoutError'
        r = ioc.run({'TRX': 100}, frames)
        sell, cover = r['orders']
        self.assertIsNone(cover['filled'])
        self.assertIsNone(cover['notional'])
        self.assertEqual(D(r['fees']), D(sell['notional'])*D('.00045'))
        self.assertEqual((r['positions']['TRX'], r['flat'], r['net']), (None, False, None))

    def test_invalid_budgets_policies_and_clocks_raise(self):
        for amounts in ({'BTC': 100}, {'TRX': 651}, {'TRX': -1}, {'TRX': float('nan')},
                        {'TRX': float('inf')}, {'TRX': 650, 'SEI': 650, 'UNI': 25}):
            with self.subTest(amounts=amounts), self.assertRaises(ValueError):
                ioc.run(amounts, window())
        for options in (dict(rule='other'), dict(pct=25)):
            with self.subTest(options=options), self.assertRaises(ValueError):
                ioc.run({'TRX': 100}, window(), **options)
        backwards = window()
        backwards[1]['started'] = backwards[0]['received']-1
        for frames in (backwards, window(HOUR-5000)):
            with self.assertRaises(ValueError):
                ioc.run({'TRX': 100}, frames)
