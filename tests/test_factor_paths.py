"""Hedge cash flows, common observation windows and research gates. All inputs are synthetic."""
from unittest import TestCase
from unittest.mock import patch

import factor_model as model
import factor_score as score
from history import BAR, DAY, HOUR
from tests.test_breadth import bars


class HedgeReplay(TestCase):
    def test_closed_week_reconciles_btc_and_short_legs_under_delay_and_cost_stress(self):
        data = bars(days=77, bears=4)
        for c, rows in data.items():
            for row in rows:
                row.update(o=row['c'], l=row['c']-.1, h=row['c']+.1)
                if c == 'BTC':
                    row['rates'] = [.0001]*4
        calendar, verified = score.calendar(data)
        self.assertEqual(verified['active'], 1)
        cutoff = calendar[70]['asof']
        lots = dict.fromkeys(data, 3)
        results = {}
        for label, stress, delay in score.d.CASES:
            result, events = score.replay(data, calendar, lots, model.NAME, stress, delay)
            results[label] = result
            start = cutoff + (1+delay)*BAR
            held_hours = 7*24 - (1+delay)*4
            for c in data:
                entry, close = [e for e in events if e.get('coin') == c and e['kind'] == 'fill']
                self.assertEqual((entry['t'], close['t']), (start, cutoff+7*DAY))
                self.assertEqual(entry['qty'] > 0, c == 'BTC')
                self.assertEqual(close['qty'], -entry['qty'])
                self.assertEqual(close['reason'], 'Terminal liquidation')
                for fill in (entry, close):
                    self.assertAlmostEqual(fill['fee'], abs(fill['qty']*fill['px'])*.00045*stress)
                    self.assertAlmostEqual(fill['slip'], abs(fill['qty']*fill['ref'])*.001*stress)
            funding = [e for e in events if e.get('coin') == 'BTC' and e['kind'] == 'funding']
            self.assertEqual([e['t'] for e in funding], [start+i*HOUR for i in range(1,held_hours+1)])
            self.assertTrue(all(e['usd'] < 0 for e in funding))
            cash = result['cash_ledger']
            self.assertEqual((cash['episodes'], cash['fills'], cash['settlements']), (5,10,5*held_hours))
            self.assertAlmostEqual(cash['net_usd'], sum(e['net'] for e in result['episodes']))
            self.assertAlmostEqual(cash['net_usd'], result['curve'][-1]['equity']-10_000)
            self.assertAlmostEqual(result['expectancy'], cash['net_usd']/5)
        base = results['Base']
        self.assertGreater(results['Later entry']['funding'], base['funding'])
        self.assertEqual(results['Double costs']['funding'], base['funding'])
        self.assertLess(results['Double costs']['net'], base['net'])

    def test_beta_includes_first_daily_move_and_flat_days(self):
        data = bars(days=77)
        prices = [100., 120., 108., 108., 108., 108., 108., 108.]
        for row, price in zip(data['BTC'][70*6-1::6], prices, strict=True):
            row['c'] = price
        changes = score.benchmark(data)
        self.assertEqual(len(changes), 7)
        self.assertAlmostEqual(changes[0], .20)
        self.assertAlmostEqual(changes[1], -.10)
        self.assertEqual(changes[2:], [0.]*5)
        self.assertAlmostEqual(score.beta(changes, [.003-.5*r for r in changes]), -.5)
        self.assertIsNone(score.beta([0.]*7, changes))
        with self.assertRaises(ValueError):
            score.beta(changes, changes[1:])


class TransferGates(TestCase):
    names = tuple('ABCDEFGH')

    def setUp(self):
        self.bound = self.enterContext(patch.object(score, 'lower_bound', return_value=.00001))
        self.leave = {c:dict(net=.01) for c in self.names}
        self.rows = self.history(728)

    def history(self, days):
        rows = {}
        for label, stress, delay in score.d.CASES:
            table = rows[label] = {}
            for name in model.ALL:
                candidate = name == model.NAME
                daily = [.0002 if candidate else 0.]*days
                table[name] = dict(name=name, stress=stress, delay=delay, daily=daily,
                    curve=[dict(t=score.p.END-(days-i)*DAY, equity=10_000*(1+daily[0])**i)
                           for i in range(days+1)],
                    net=.01, sharpe=1. if candidate else 0., trades=20, expectancy=5.,
                    excluding_best=10., halt=False, breaches=0, volume=dict(unsupported=0),
                    btc_beta=.03 if candidate else -.10)
        return rows

    def verdict(self, valid=True):
        return score.assess(self.rows, self.leave, self.names, valid)

    def test_all_fourteen_comparisons_passing_cannot_grant_trading_authority(self):
        result = self.verdict()
        self.assertTrue(result['passes_screen'])
        self.assertFalse(result['approved_for_trading'])
        self.assertEqual(result['paper_hours'], 0)
        self.assertEqual(set(result['tests']), set(model.REFS))
        self.assertEqual(self.bound.call_count, 14)
        for call in self.bound.call_args_list:
            delta, cfg = call.args
            self.assertEqual(delta, [.0002]*728)
            self.assertEqual(cfg['tests'], 14)

    def test_strict_beta_reduction_is_relative_to_matched_short(self):
        base = self.rows['Base']
        for fitted, short in ((.10,-.10), (-.11,.10), (None,-.10), (.03,None), (.03,.02)):
            with self.subTest(fitted=fitted, short=short):
                base[model.NAME]['btc_beta'] = fitted
                base[model.MATCH]['btc_beta'] = short
                self.assert_only_failure('beta')

    def assert_only_failure(self, gate):
        result = self.verdict()
        self.assertFalse(result['passes_screen'])
        self.assertEqual({k for k,v in result['checks'].items() if not v}, {gate})

    def test_risk_and_performance_vetoes_operate_independently(self):
        base = self.rows['Base'][model.NAME]
        for gate, row, edits in (
                ('expectancy', base, dict(net=0.)),
                ('expectancy', base, dict(expectancy=0.)),
                ('episodes', base, dict(trades=19)),
                ('concentration', base, dict(excluding_best=0.)),
                ('omissions', self.leave['H'], dict(net=0.)),
                ('sharpe', self.rows['Base'][model.DOLLAR], dict(sharpe=1.)),
                ('stress', self.rows['Later entry'][model.NAME], dict(net=0.)),
                ('stress', self.rows['Double costs'][model.NAME], dict(net=-.01)),
                ('risk', self.rows['Later entry'][model.NAME], dict(breaches=1)),
                ('risk', self.rows['Double costs'][model.NAME], dict(halt=True)),
                ('risk', base['volume'], dict(unsupported=1))):
            with self.subTest(gate=gate, edits=edits), patch.dict(row, edits):
                self.assert_only_failure(gate)
        base['curve'][182]['equity'] = base['curve'][546]['equity'] = 10_000.
        self.assert_only_failure('stability')

    def test_one_nonpositive_paired_bound_vetoes_the_model(self):
        self.bound.side_effect = [.00001]*13+[0.]
        self.assert_only_failure('inference')

    def test_missing_controls_omissions_and_shifted_curves_stop_scoring(self):
        table = self.rows['Double costs']
        with patch.dict(table):
            del table[model.LEG]
            with self.assertRaisesRegex(ValueError, 'comparisons'):
                self.verdict()
        with patch.dict(self.leave):
            del self.leave['A']
            with self.assertRaisesRegex(ValueError, 'assessment'):
                self.verdict()
        table[model.MATCH]['curve'][112]['t'] += DAY
        with self.assertRaisesRegex(ValueError, 'misaligned'):
            self.verdict()
        self.bound.assert_not_called()

    def test_invalid_panel_or_short_suffix_never_yields_statistical_evidence(self):
        for days in (728,364):
            with self.subTest(days=days):
                self.rows = self.history(days)
                result = self.verdict(False)
                self.assertFalse(result['passes_screen'])
                self.assertFalse(result['checks']['data'])
                self.assertFalse(result['checks']['inference'])
                self.assertTrue(all(test['lower'] is None for test in result['tests'].values()))
        with self.assertRaisesRegex(ValueError, 'window'):
            self.verdict(True)
        self.bound.assert_not_called()

    def test_suffix_requires_every_bar_and_hour_after_its_boundary(self):
        start = score.p.START
        suffix = start+364*DAY
        self.assertEqual(score.window(dict(complete=True)), start)
        assets = {c:dict(last_missing_bar=0, last_missing_rate=0) for c in self.names}
        panel = dict(complete=False, assets=assets)
        assets['A'].update(last_missing_bar=suffix-BAR, last_missing_rate=suffix)
        self.assertEqual(score.window(panel), suffix)
        for edits in (dict(last_missing_bar=suffix),dict(last_missing_rate=suffix+HOUR)):
            with self.subTest(edits=edits), patch.dict(assets['H'], edits):
                self.assertIsNone(score.window(panel))
