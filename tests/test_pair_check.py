"""Hand-calculated synthetic pairs only. No simulator or external inputs."""
from copy import deepcopy
from decimal import Decimal
import unittest

from pair_check import HOUR, verify


def pair():
    # Mid prices of both legs stay at 100 at execution. Round-trip costs
    # are 23 cents in fees and 12 cents of adverse execution per unit.
    rows = [
        dict(kind="decision", t=0),
        dict(kind="fill", t=0, dq=1, spot=100, perp=100, spot_px=100.04, perp_px=99.98,
             spot_fee=.070028, perp_fee=.044991, slip=.06),
        dict(kind="mark", t=0, spot=100, perp=100, equity=9999.824981),
        dict(kind="funding", t=HOUR, oracle=100, rate=.001, usd=.10),
        dict(kind="mark", t=HOUR, spot=101, perp=100, equity=10000.924981),
        dict(kind="risk", t=HOUR),
        dict(kind="funding", t=2*HOUR, oracle=100, rate=-.0005, usd=-.05),
        dict(kind="fill", t=2*HOUR, dq=-1, spot=100, perp=100, spot_px=99.96, perp_px=100.02,
             spot_fee=.069972, perp_fee=.045009, slip=.06),
        dict(kind="mark", t=2*HOUR, spot=100, perp=100, equity=9999.70),
    ]
    summary = dict(net=-.00003, fees=.23, slippage=.12, funding=.05, trades=1,
                   drawdown=1-9999.70/10000.924981, expectancy=-.30)
    return rows, summary


def scaled(fill, qty):
    result = fill.copy()
    for key in ("dq", "spot_fee", "perp_fee", "slip"):
        result[key] *= qty
    return result


class PairAudit(unittest.TestCase):
    def test_round_trip_and_peak_to_trough(self):
        rows, summary = pair()
        before = deepcopy(rows)
        self.assertEqual(verify(rows, summary, 2), dict(fills=2, settlements=2, trades=1,
                                                      net_usd=-.30, max_mark_error_usd=0.))
        self.assertEqual(rows, before)

    def test_cost_multiplier(self):
        rows, summary = pair()
        opening = dict(rows[1], spot_px=100.08, perp_px=99.96, spot_fee=.140112,
                       perp_fee=.089964, slip=.12)
        closing = dict(rows[7], t=1000, spot_px=99.92, perp_px=100.04, spot_fee=.139888,
                       perp_fee=.090036, slip=.12)
        outcome = dict(summary, net=-.00007, fees=.46, slippage=.24, funding=0,
                       drawdown=0, expectancy=-.70)
        self.assertEqual(verify([opening, closing], outcome, 2, stress=2)["net_usd"], -.70)
        with self.assertRaises(ValueError):
            verify([opening, closing], outcome, 2)

    def test_partial_open_resize_and_close(self):
        rows, summary = pair()
        series = [scaled(rows[1], .6), rows[3].copy(), scaled(dict(rows[1], t=HOUR), .4),
                  scaled(dict(rows[7], t=HOUR+1), .25), rows[6].copy(), scaled(rows[7], .75)]
        series[1].update(usd=.06)
        series[4].update(usd=-.0375)
        summary.update(funding=.0225, net=-.00003275, expectancy=-.3275, drawdown=0)
        result = verify(series, summary, 2)
        self.assertEqual(result["fills"], 4)
        self.assertEqual(result["trades"], 1)

    def test_two_flat_to_flat_episodes(self):
        rows, summary = pair()
        a, b = rows[1], dict(rows[7], t=10)
        events = [a, b, dict(a, t=20), dict(b, t=30)]
        summary.update(net=-.00007, fees=.46, slippage=.24, funding=0,
                       drawdown=0, expectancy=-.35, trades=2)
        self.assertEqual(verify(events, summary, 2)["trades"], 2)

    def test_empty_account(self):
        s = dict(net=0, fees=0, slippage=0, funding=0, trades=0, drawdown=0, expectancy=None)
        self.assertEqual(verify([], s, 0)["net_usd"], 0.)
        with self.assertRaises(ValueError):
            verify([], dict(s, expectancy=0.), 0)

    def test_error_tolerance_and_individual_fields(self):
        rows, summary = pair()
        rows[2]["equity"] += .00000005
        self.assertGreater(verify(rows, summary, 2)["max_mark_error_usd"], 0.)
        for i, key in ((1, "spot_px"), (1, "perp_px"), (1, "spot_fee"), (1, "perp_fee"),
                       (1, "slip"), (2, "equity"), (3, "usd"), (4, "spot"),
                       (4, "perp"), (6, "oracle"), (6, "rate"), (7, "dq")):
            damaged = deepcopy(rows)
            damaged[i][key] += .1
            with self.subTest(i=i, field=key), self.assertRaises(ValueError):
                verify(damaged, summary, 2)

    def test_summary_is_checked_independently(self):
        rows, summary = pair()
        for key in summary:
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(rows, dict(summary, **{key: summary[key]+1}), 2)

    def test_timestamp_and_payment_sequence(self):
        rows, summary = pair()
        invalid = [rows[:3]+rows[4:], rows[:6]+rows[7:], rows[:4]+rows[3:],
                   rows[:6]+[rows[7], rows[6]], rows[:2]+[dict(rows[3], t=1)]+rows[2:],
                   [dict(rows[3], t=0)]+rows, rows+[rows[6]],
                   [dict(rows[0], t=1)]+rows[1:]]
        for i, events in enumerate(invalid):
            with self.subTest(index=i), self.assertRaises(ValueError):
                verify(events, summary, 2)

    def test_inventory_and_precision(self):
        rows, summary = pair()
        for qty in (0, -.01, .001, .99999):
            with self.subTest(qty=qty), self.assertRaises(ValueError):
                verify([dict(rows[1], dq=qty)], summary, 2)
        for bad in (rows[:7], [rows[1], dict(rows[7], t=1, dq=-1.01)]):
            with self.assertRaises(ValueError):
                verify(bad, summary, 2)

    def test_bad_inputs_raise_value_error(self):
        rows, summary = pair()
        for bad in (None, True, "NaN", Decimal("Infinity"), "oops", -5):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                verify([dict(rows[1], spot=bad)], summary, 2)
        for data in ([{}], [dict(t=0, kind="unknown")], None):
            with self.assertRaises(ValueError):
                verify(data, summary, 2)
        for precision in (True, -1, None, 1.2):
            with self.assertRaises(ValueError):
                verify(rows, summary, precision)
