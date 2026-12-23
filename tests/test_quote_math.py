"""Re-price saved testnet windows with exact fractions and integer lot counts."""
from decimal import Decimal as D
from fractions import Fraction as F
from math import ceil, floor
import unittest

from history import EVIDENCE, load
import ioc_depth as ioc


PRECISION = {"BTC": 5, "ETH": 4}


def inward_limit(book, buy, digits):
    # Start at the 10 bp boundary on the finest decimal grid. Search toward
    # the touch for an integer or a price with at most five significant digits.
    touch = F(book["levels"][int(buy)][0]["px"])
    scale = 10**(6-digits)
    raw = touch * scale * F(1001 if buy else 999, 1000)
    units = floor(raw) if buy else ceil(raw)
    while units % scale and len(str(units).rstrip("0")) > 5:
        units += -1 if buy else 1
    return F(units, scale)


class QuoteMath(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events = load(EVIDENCE / "testnet-windows.json.gz")["sample"]["samples"]

    def observations(self, *stages):
        self.assertEqual([e["index"] for e in self.events], list(range(12)))
        for event in self.events:
            for coin, digits in PRECISION.items():
                rows = [event[stage][coin] for stage in ("sizing", "quote", *stages)]
                self.assertTrue(all("response" in row for row in rows))
                books = [row["response"] for row in rows]
                self.assertTrue(all(b["coin"] == coin for b in books))
                fraction = event["initial"]["state"]["model"]["legs"][coin]["fraction"]
                yield event["index"], coin, digits, D(str(fraction)), books

    def assert_size(self, sizing, fraction, digits):
        ask = D(sizing["levels"][1][0]["px"])
        budget = min(18, 25, 500*abs(F(fraction)))
        lots = floor(budget * F(99, 100) * 10**digits / F(ask))
        qty = F(lots if fraction > 0 else -lots, 10**digits)
        self.assertGreaterEqual(abs(qty)*F(ask), F("10.10"))
        actual = ioc.size(ask, D(500), fraction, digits)
        self.assertEqual(F(actual), qty)
        return actual, qty

    def assert_sweep(self, result, book, qty, limit):
        # Cumulate all price-eligible sizes. The difference between consecutive
        # capped totals is the executed quantity at that price.
        rows = book["levels"][int(qty > 0)]
        eligible = [(F(r["px"]), F(r["sz"])) for r in rows
                    if (F(r["px"]) - limit)*qty <= 0]
        total = value = F(0)
        count = 0
        for px, size in sorted(eligible, reverse=qty < 0):
            consumed = min(total+size, abs(qty)) - min(total, abs(qty))
            value += px * consumed
            count += consumed > 0
            total += size
        self.assertEqual(F(result["limit"]), limit)
        self.assertEqual(F(result["available"]), total)
        self.assertEqual(F(result["covered"]), min(total, abs(qty)))
        self.assertEqual(F(result["notional"]), value)
        self.assertEqual(result["levels"], count)
        self.assertIs(result["full"], total >= abs(qty))

    def test_signed_lots_and_both_sides_at_preflight(self):
        for index, coin, digits, fraction, (sizing, book) in self.observations():
            with self.subTest(window=index, coin=coin):
                actual, qty = self.assert_size(sizing, fraction, digits)
                quote = ioc.quote(book, coin, digits, actual)
                bid, ask = [F(side[0]["px"]) for side in book["levels"]]
                self.assertEqual((F(quote["bid"]), F(quote["ask"])), (bid, ask))
                self.assertIs(quote["within_spread"], ask*1000 <= bid*1002)
                limit = inward_limit(book, qty > 0, digits)
                self.assertEqual(F(quote["price"]), limit)
                self.assert_sweep(quote["requested"], book, qty, limit)
                self.assert_sweep(quote["reverse"], book, -qty, inward_limit(book, qty < 0, digits))

    def test_original_price_and_quantity_against_delayed_depth(self):
        for delay in ("1", "5"):
            for index, coin, digits, fraction, (sizing, book, later) in self.observations(delay):
                with self.subTest(window=index, coin=coin, delay=delay):
                    actual, qty = self.assert_size(sizing, fraction, digits)
                    limit = D(ioc.quote(book, coin, digits, actual)["price"])
                    delayed = ioc.walk(ioc.prices(later, coin, digits), actual, limit)
                    self.assert_sweep(delayed, later, qty, inward_limit(book, qty > 0, digits))
