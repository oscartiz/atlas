"""Hand-calculated synthetic baskets only, independent of the simulator."""
from copy import deepcopy
from decimal import Decimal
import unittest

from basket_check import HOUR, verify

LOTS = {"A": 2, "B": 0}


def basket():
    # $100 per leg. A pays ten cents, B receives twenty cents.
    # Across both round trips fees total $0.18 and slippage totals $0.40.
    rows = [
        dict(kind="signal", t=0),
        dict(kind="fill", t=0, coin="A", qty=1, ref=100, px=100.1, fee=.045045, slip=.1),
        dict(kind="fill", t=500, coin="B", qty=-2, ref=50, px=49.95, fee=.044955, slip=.1),
        dict(kind="mark", t=500, prices={"A": 100, "B": 50}, equity=9999.71, gross=200,
             drawdown=.29/10000),
        dict(kind="funding", t=HOUR, coin="A", qty=1, proxy=100, rate=.001, usd=-.10),
        dict(kind="funding", t=HOUR, coin="B", qty=-2, proxy=50, rate=.002, usd=.20),
        dict(kind="mark", t=HOUR, prices={"A": 102, "B": 49}, equity=10003.81, gross=200,
             drawdown=0),
        dict(kind="control", t=HOUR),
        dict(kind="fill", t=HOUR, coin="A", qty=-1, ref=100, px=99.9, fee=.044955, slip=.1),
        dict(kind="fill", t=HOUR, coin="B", qty=2, ref=50, px=50.05, fee=.045045, slip=.1),
        dict(kind="mark", t=HOUR, prices={"A": 100, "B": 50}, equity=9999.52, gross=0,
             drawdown=1-9999.52/10003.81),
    ]
    summary = dict(net=-.000048, fees=.18, slippage=.4, funding=.1, trades=2,
                   drawdown=1-9999.52/10003.81, expectancy=-.24)
    return rows, summary


def scaled(row, t, scale):
    return dict(row, t=t, qty=row["qty"]*scale, fee=row["fee"]*scale, slip=row["slip"]*scale)


class BasketAudit(unittest.TestCase):
    def test_two_assets_marked_and_closed(self):
        rows, summary = basket()
        before = deepcopy(rows)
        self.assertEqual(verify(rows, summary, LOTS),
                         dict(fills=4, settlements=2, episodes=2, net_usd=-.48,
                              max_mark_error_usd=0.))
        self.assertEqual(rows, before)
        rows[3]["equity"] += .00000005
        self.assertGreater(verify(rows, summary, LOTS)["max_mark_error_usd"], 0.)

    def test_partial_resize_reversal_and_negative_rates(self):
        rows, _ = basket()
        buy, sell = rows[1], rows[8]
        events = [
            scaled(buy, 0, .75),
            dict(rows[4], qty=.75, rate=-.002, usd=.15),
            scaled(buy, HOUR, .25),
            scaled(sell, HOUR+1, .1),
            scaled(sell, HOUR+2, 1.4),
            dict(rows[4], t=2*HOUR, qty=-.5, rate=-.001, usd=-.05),
            scaled(buy, 2*HOUR, .5),
        ]
        outcome = dict(net=-.0000335, fees=.135, slippage=.3, funding=.1, trades=2,
                       drawdown=0, expectancy=-.1675)
        self.assertEqual(verify(events, outcome, LOTS),
                         dict(fills=5, settlements=2, episodes=2, net_usd=-.335,
                              max_mark_error_usd=0.))

    def test_doubled_costs(self):
        rows, _ = basket()
        events = [dict(rows[1], px=100.2, fee=.09018, slip=.2),
                  dict(rows[8], t=100, px=99.8, fee=.08982, slip=.2)]
        outcome = dict(net=-.000058, fees=.18, slippage=.4, funding=0, trades=1,
                       drawdown=0, expectancy=-.58)
        self.assertEqual(verify(events, outcome, LOTS, stress=2)["net_usd"], -.58)
        with self.assertRaises(ValueError):
            verify(events, outcome, LOTS)

    def test_staying_flat_has_no_expectancy(self):
        outcome = dict(net=0, fees=0, slippage=0, funding=0, trades=0,
                       drawdown=0, expectancy=None)
        rows = [dict(kind="mark", t=HOUR, prices={"A": 100, "B": 50},
                     equity=10000, gross=0, drawdown=0)]
        self.assertEqual(verify(rows, outcome, LOTS)["episodes"], 0)
        with self.assertRaises(ValueError):
            verify(rows, dict(outcome, expectancy=0), LOTS)

    def test_every_cash_flow_mark_and_summary_field(self):
        rows, summary = basket()
        for i, key in ((1, "px"), (1, "ref"), (2, "slip"), (2, "fee"), (3, "gross"),
                       (4, "proxy"), (5, "usd"), (6, "equity"), (10, "drawdown")):
            damaged = deepcopy(rows)
            damaged[i][key] += .01
            with self.subTest(i=i, field=key), self.assertRaises(ValueError):
                verify(damaged, summary, LOTS)
        for key in summary:
            with self.subTest(field=key), self.assertRaises(ValueError):
                verify(rows, dict(summary, **{key: summary[key]+1}), LOTS)

    def test_missing_duplicate_or_out_of_sequence_payment(self):
        rows, summary = basket()
        # Reorder one settlement after the other coin's close. The final P&L
        # is unchanged, but this cannot be a coherent settlement sequence.
        invalid = [rows[:4]+rows[5:], rows[:5]+rows[4:], rows[:5]+rows[6:9]+[rows[5]]+rows[9:],
                   rows[:4]+[dict(rows[4], t=HOUR-1)]+rows[5:],
                   rows[:4]+[dict(rows[4], qty=2, rate=.0005)]+rows[5:],
                   [dict(rows[4], t=0)]+rows, rows+[rows[4]],
                   rows[:4]+[dict(rows[4], t=2*HOUR)]+rows[5:]]
        for i, events in enumerate(invalid):
            with self.subTest(i=i), self.assertRaises(ValueError):
                verify(events, summary, LOTS)

    def test_lot_precision_and_unclosed_inventory(self):
        rows, _ = basket()
        fractional = [scaled(rows[2], 0, .25), scaled(rows[9], 100, .25)]
        summary = dict(net=-.00000725, fees=.0225, slippage=.05, funding=0, trades=1,
                       drawdown=0, expectancy=-.0725)
        self.assertEqual(verify(fractional, summary, {"B": 1})["episodes"], 1)
        with self.assertRaisesRegex(ValueError, "lot"):
            verify(fractional, summary, LOTS)
        with self.assertRaisesRegex(ValueError, "unclosed"):
            verify(rows[:8], summary, LOTS)

    def test_malformed_inputs(self):
        rows, summary = basket()
        for bad in (None, True, "NaN", Decimal("Infinity"), "oops", 0, -5):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                verify([dict(rows[1], ref=bad)]+rows[2:], summary, LOTS)
        for i, change in ((0, dict(t=1)), (0, dict(t=-1)), (1, dict(coin="other")),
                          (2, dict(qty=0)), (3, dict(prices={"A": 100})),
                          (4, dict(rate=-.008)), (6, dict(prices={"A": 0, "B": 49}))):
            with self.subTest(i=i, change=change), self.assertRaises(ValueError):
                verify(rows[:i]+[dict(rows[i], **change)]+rows[i+1:], summary, LOTS)
        for trace in (None, [{}], [dict(kind="other", t=0)]):
            with self.assertRaises(ValueError):
                verify(trace, summary, LOTS)
        for precision in (None, {}, {"A": -1}, {"B": True}, {"A": 2.5}):
            with self.assertRaises(ValueError):
                verify(rows, summary, precision)
        for stress in (-1, 1000, float("nan")):
            with self.assertRaises(ValueError):
                verify(rows, summary, LOTS, stress)
