"""Scheduled exits on invented quotes. No connection or account files."""
from decimal import Decimal as D
from unittest import TestCase

import touch_delay as d


def pair(ms, ask='50001', asks='1', bid='1999.9', bids='1', **fields):
    t = d.START + ms
    books = dict(BTC=['49999', '1', ask, asks], ETH=[bid, bids, '2000.1', '1'])
    return dict(dict(t=t, times=[t-50, t-20], session='one', seq=1, metrics=True,
                     books=books), **fields)


class DelayedExits(TestCase):
    def setUp(self):
        self.account = dict(pos=dict(BTC=dict(qty=-.01, entry=49000.),
                                     ETH=dict(qty=.25, entry=2100.)))
        self.ref = pair(100)

    def run_path(self, *future, rule=0):
        return d.execute(d.START, [self.ref, *future], self.ref, self.account,
                         250, d.RULES[rule])

    def test_exchange_deadline_requires_both_clocks_and_first_fresh_pair(self):
        cutoff = self.ref['t'] + 250
        stale = pair(400, times=[cutoff+20, cutoff-1])
        final = pair(1850, times=[cutoff, cutoff+30])
        stop = d.START + d.STEP
        self.assertIs(d.after([self.ref, stale, final], self.ref, 250, stop), final)
        self.assertIsNone(d.after([pair(1851)], self.ref, 250, stop))
        self.assertIsNone(d.after([final], self.ref, 250, final['t']))
        self.assertIsNone(d.after([pair(500, session='two'), final], self.ref, 250, stop))

    def test_buy_and_sell_cost_from_original_midpoints_and_actual_notional(self):
        moved = pair(450, ask='50051', bid='1998.0')
        tight = self.run_path(moved)
        self.assertFalse(tight['first'])
        self.assertEqual([D(o['filled']) for o in tight['orders'][:2]], [0, 0])
        wide = self.run_path(moved, rule=1)
        self.assertTrue(wide['first'])
        self.assertEqual(wide['status'], 'flat')
        self.assertEqual([D(o['limit']) for o in wide['orders']], [50051, 1998])
        self.assertEqual([D(o['filled']) for o in wide['orders']], [D('.01'), D('-.25')])
        fees = (50051 * D('.01') + 1998 * D('.25')) * D('.00045')
        self.assertEqual(D(wide['fees']), fees)
        self.assertEqual(D(wide['cost']), fees + D('.51') + D('.50'))

    def test_retry_only_remaining_lots_refreshes_price_without_adding_exposure(self):
        partial = pair(450, bid='1999.0', bids='.1', ask='50011')
        path = self.run_path(partial, pair(850, bid='1997.1', bids='.03'), rule=1)
        buy, sell, retry = path['orders']
        self.assertEqual((D(buy['filled']), D(sell['filled']), D(sell['expired'])),
                         (D('.01'), D('-.1'), D('.15')))
        self.assertEqual((retry['coin'], retry['reference'], D(retry['requested']),
                          D(retry['limit'])), ('ETH', partial['t'], D('-.15'), D('1997.1')))
        self.assertEqual(D(retry['filled']), D('-.03'))
        self.assertEqual((path['status'], path['cost']), ('residual', None))
        self.assertEqual({k:D(v) for k,v in path['remaining'].items()}, dict(BTC=0, ETH=D('.12')))
        closed = self.run_path(partial, pair(850, bid='1997.1'), rule=1)
        self.assertEqual((closed['first'], closed['status']), (False, 'flat'))
        self.assertEqual(D(closed['cost']) - D(closed['fees']),
                         D('.11') + D('.1') + D('.15') * D('2.9'))

    def test_missing_receipt_never_assumes_flat_or_replaces_unknown_orders(self):
        lost = self.run_path(pair(450, session='next'))
        self.assertEqual((lost['status'], lost['first'], lost['cost']), ('unknown', None, None))
        self.assertEqual(len(lost['orders']), 2)
        self.assertTrue(all(o['filled'] is o['expired'] is o['fee'] is None for o in lost['orders']))
        partial = self.run_path(pair(450, asks='.004'), pair(850, session='next'))
        self.assertEqual((partial['status'], partial['cost']), ('unknown', None))
        self.assertIsNone(partial['remaining']['BTC'])
        self.assertEqual(D(partial['remaining']['ETH']), 0)
        self.assertEqual(D(partial['orders'][-1]['requested']), D('.006'))
        self.assertGreater(D(partial['fees']), 0)

    def test_no_replacement_after_unvalued_or_flat_decision(self):
        step = d.STEP
        pts = [pair(20), pair(100, metrics=None), pair(200), pair(step+100, seq=2),
               pair(step+200), pair(2*step+1000), pair(3*step+100), pair(3*step+700)]
        accounts = {'1':dict(account=self.account), '2':dict(account=dict(
            pos={c:dict(qty=0., entry=0.) for c in ('BTC', 'ETH')}))}
        slots, paths = d.simulate(dict(points=pts, accounts=accounts))
        self.assertEqual(len(slots), 24)
        self.assertEqual([s['reason'] for s in slots[:4]], ['no account', 'flat', 'missing pair', None])
        self.assertEqual([p['decision'] for p in paths], [pts[-2]['t']]*6)
        self.assertEqual([p['status'] for p in paths], ['flat']*2 + ['unknown']*4)

    def test_paired_cost_excludes_unmatched_closures_and_open_cases(self):
        rows = []
        for slot, costs in enumerate([(2,3), (5,4), (9,None), (None,20)]):
            for name,cost in zip(d.RULES,costs):
                rows.append(dict(delay=250, policy=name, slot=slot, first=cost is not None,
                                 cost=cost, status='residual' if cost is None else 'flat'))
        tight, wide, *empty = d.describe(rows)
        for row in tight, wide:
            self.assertEqual((row['paired'], row['mean_wider_delta']), (2, 0))
            self.assertEqual((row['flat'], row['residual'], row['retries']), (3, 1, 1))
        self.assertEqual((tight['median_cost'], wide['worst_cost']), (5, 20))
        self.assertTrue(all(r['mean_wider_delta'] is None and r['median_cost'] is None
                            for r in empty))
