"""Synthetic BTC and ETH observations. No venue or paper ledger needed."""
from copy import deepcopy
from decimal import Decimal as D, localcontext
import json
from unittest import TestCase

import risk
from touch_exit import evaluate


class TouchExit(TestCase):
    def setUp(self):
        self.account = risk.account()
        self.account['pos'] = {
            'BTC': dict(entry=51000., qty=-.01),
            'ETH': dict(entry=1900., qty=.25),
        }
        self.books = {
            'BTC': ['49999.0', '0.00001', '50001.0', '0.01'],
            'ETH': ['1999.9', '0.25', '2000.1', '0.0001'],
        }

    def test_short_buys_at_ask_long_sells_at_bid_and_pays_fees_on_execution(self):
        self.account.update(cash=9997.5, funding=-2.5, peak=10200., day_open=10010.)
        before = deepcopy((self.account, self.books))
        result = evaluate(self.account, self.books)
        comparison = risk.portfolio(self.account, dict(BTC=50000., ETH=2000.))
        for key in ('equity', 'gross', 'drawdown', 'day_return'):
            self.assertAlmostEqual(result[key], comparison[key], places=11)
        btc, eth = D('50006.0001'), D('1999.70001')
        closed = (D('9997.5') + (51000 - btc) / 100 + (eth - 1900) / 4
                  - (btc / 100 + eth / 4) * D('.00045'))
        self.assertEqual(result['exit_equity'], float(closed))
        self.assertEqual(result['cost'], float(D('10032.5') - closed))
        self.assertEqual((result['thin'], result['alerts']), ([], []))
        self.assertEqual((self.account, self.books), before)
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)

    def test_partial_capacity_never_marks_portfolio_closed(self):
        self.books['ETH'][1] = '0.2499'
        for expected in (['ETH'], ['BTC', 'ETH']):
            x = evaluate(self.account, self.books)
            self.assertEqual(x['thin'], expected)
            self.assertEqual((x['exit_equity'], x['cost']), (None, None))
            self.assertEqual((x['equity'], x['gross']), (10035, 1000))
            self.books['BTC'][3] = '0.00999'
        for p in self.account['pos'].values():
            p['qty'] *= -1
        self.assertEqual(evaluate(self.account, self.books)['thin'], ['BTC', 'ETH'])

    def test_exact_limits_and_persistent_flags(self):
        a = risk.account()
        a.update(cash=9200., peak=10000., day_open=9200.)
        a['pos'] = {'BTC': dict(qty=.046, entry=50000.), 'ETH': dict(qty=-1.15, entry=2000.)}
        self.assertEqual(evaluate(a, self.books)['alerts'], ['Drawdown'])
        a['pos']['BTC']['qty'] += .00001
        a.update(halt='operator halt', daily_stop=True)
        x = evaluate(a, self.books)
        self.assertEqual(x['alerts'], ['Paper halt', 'Paper daily stop', 'Drawdown',
                                       'Gross exposure', 'Leverage', 'BTC exposure'])
        self.assertEqual(x['drawdown'], .08)
        self.assertIsNone(x['exit_equity'])
        a = risk.account()
        a.update(cash=9800.)
        self.assertEqual(evaluate(a, self.books)['alerts'], ['Daily loss'])
        a.update(cash=9800.01, daily_stop=True)
        self.assertEqual(evaluate(a, self.books)['alerts'], ['Paper daily stop'])

    def test_flat_and_insolvent_accounts_report_without_inventing_a_recovery(self):
        a = risk.account()
        a['cash'] = 10001.
        out = evaluate(a, self.books)
        self.assertEqual((out['gross'], out['cost'], out['drawdown']), (0, 0, 0))
        self.assertEqual(out['exit_equity'], 10001.)
        self.account.update(cash=-35.)
        out = evaluate(self.account, self.books)
        self.assertEqual(out['equity'], 0.)
        self.assertIn('Nonpositive equity', out['alerts'])
        self.assertLess(out['exit_equity'], 0.)

    def test_float_residue_and_precision_independence(self):
        normal = evaluate(self.account, self.books)
        self.account['pos']['ETH']['qty'] += 1e-15
        self.account['pos']['BTC']['qty'] -= 1e-15
        with localcontext() as ctx:
            ctx.prec = 5
            self.assertEqual(evaluate(self.account, self.books), normal)
        for bad in (1e-15, -.010001, -.01000000001, True, '0.01', float('nan')):
            with self.subTest(quantity=bad), self.assertRaises(ValueError):
                self.account['pos']['BTC']['qty'] = bad
                evaluate(self.account, self.books)

    def test_reject_malformed_position_account_and_stops(self):
        for fields in (dict(cash=False), dict(cash=float('inf')), dict(day_open=0.),
                       dict(peak=-1), dict(pos={}), dict(halt=False), dict(daily_stop='false'),
                       dict(day_open=5e-324), dict(cash=10**400)):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                evaluate(dict(self.account, **fields), self.books)
        for p in (dict(entry=0, qty=.01), dict(entry=2, qty=0.), dict(qty=-.01), None):
            with self.subTest(position=p), self.assertRaises(ValueError):
                evaluate(dict(self.account, pos=dict(self.account['pos'], BTC=p)), self.books)

    def test_reject_missing_legs_and_invalid_quotes_even_when_flat(self):
        for raw in (None, {}, dict(self.books, USD=[]), {'BTC': self.books['BTC']}):
            with self.assertRaises(ValueError):
                evaluate(risk.account(), raw)
        for bad in ('NaN', 'Infinity', '1e12', '-1', '0', '', '2 ', True, 1, None):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                evaluate(risk.account(), dict(self.books, BTC=['1', '1', '2', bad]))
        for row in (['1', '1', '1', '1'], ['2', '1', '1', '1'], ['1', '2'], None):
            with self.assertRaises(ValueError):
                evaluate(risk.account(), dict(self.books, ETH=row))
