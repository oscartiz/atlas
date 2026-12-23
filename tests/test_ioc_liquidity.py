"""Order book limits at Gateway.submit, using only the local test exchange."""
from decimal import Decimal as D
import unittest

import gateway as gw
from tests import test_gateway


def level(px, sz):
    return dict(px=px, sz=sz, n=1)


def btc_book():
    # At these touches, the inward-rounded 10 bp limits are 49950 and 50050.
    return [[level("49999", "0.00010"), level("49950", "0.00030")],
            [level("50000", "0.00015"), level("50050", "0.00025")]]


class TestIOCLiquidity(unittest.TestCase):
    def setUp(self):
        fixture = test_gateway.TestGateway()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.gateway, self.sdk = fixture.gateway, fixture.sdk
        self.levels = btc_book()
        self.sdk.l2_snapshot = lambda coin: dict(
            coin=coin, time=self.sdk.book_time, levels=self.levels)

    def submit(self, size, *, coin="BTC", reduce=False):
        return self.gateway.submit("candidate", coin, size, reduce_only=reduce,
                                   valid_until_ms=test_gateway.NOW + 20_000)

    def blocked(self, size, *, coin="BTC"):
        with self.assertRaises(gw.GuardError):
            self.submit(size, coin=coin)
        self.assertEqual(self.sdk.orders, [])
        self.assertEqual(self.gateway.pending(), [])

    def test_buy_needs_both_sides_then_accepts_exact_depth_at_limits(self):
        for side, outside in ((0, "49949"), (1, "50051")):
            self.levels = btc_book()
            self.levels[side][-1]["px"] = outside
            self.blocked("0.0004")
        # A rejection before intent creation leaves this exact reference usable.
        self.levels = btc_book()
        self.assertEqual(self.submit("0.0004")["state"], "filled")
        self.assertEqual(D(self.sdk.orders[0]["limitPx"]), D("50050"))

    def test_sell_one_lot_short_on_either_side(self):
        for side, short in ((0, "0.00029"), (1, "0.00024")):
            self.levels = btc_book()
            # n counts orders at the level. sz already includes all of them.
            self.levels[side][-1].update(sz=short, n=2)
            self.blocked("-0.0004")
        self.levels = btc_book()
        self.assertEqual(self.submit("-0.0004")["state"], "filled")
        self.assertEqual(D(self.sdk.orders[0]["limitPx"]), D("49950"))

    def test_eth_precision_and_fractional_prices(self):
        self.sdk.ask='2000.0'
        original = self.sdk.user_state

        def eth_state(account):
            state = original(account)
            for row in state["assetPositions"]:
                row["position"]["coin"] = "ETH"
            return state

        self.sdk.user_state = eth_state
        self.levels = [[level("1999.9", "0.0020"), level("1998.0", "0.0080")],
                       [level("2000.0", "0.0040"), level("2002.0", "0.0060")]]
        for px, sz in (("1997.9", "0.0080"), ("1998.01", "0.0080"),
                       ("1998.0", "0.00801")):
            self.levels[0][-1] = level(px, sz)
            self.blocked("-0.0100", coin="ETH")
        self.levels[0][-1] = level("1998.0", "0.0080")
        self.assertEqual(self.submit("-0.0100", coin="ETH")["state"], "filled")
        self.assertEqual(D(self.sdk.orders[0]["limitPx"]), D("1998.0"))

    def test_bad_levels_rejected_even_when_the_touch_is_deep_enough(self):
        for change in (dict(px="50000"), dict(px="49998"), dict(px="50000.1"),
                       dict(px=50050), dict(px="NaN"), dict(sz="0"), dict(sz="-1"),
                       dict(sz="0.000015"), dict(sz=0.5), dict(n=True), dict(n=0)):
            with self.subTest(change=change):
                self.levels = btc_book()
                self.levels[1][0]["sz"] = "0.0004"
                self.levels[1][-1].update(change)
                self.blocked("0.0004")
        self.levels = btc_book()
        self.levels[0][-1].pop("n")
        self.blocked("0.0004")

    def test_depth_cannot_override_age_spread_or_bid_ordering(self):
        self.sdk.book_time = test_gateway.NOW - 10_001
        self.blocked("0.0004")
        self.sdk.book_time = test_gateway.NOW
        for bid in ("50000", "50001", "49899"):
            self.levels[0] = [level(bid, "0.0004")]
            self.blocked("0.0004")
        self.levels[0] = [level("49999", "0.0001"), level("49980", "0.0001"),
                          level("49990", "0.0002")]
        self.blocked("0.0004")

    def test_thin_book_allows_full_reduce_only_request_and_partial_fill(self):
        self.sdk.position = "0.0004"
        self.sdk.size = "0.00001"
        self.levels = [[level("49999", "0.00001")], [level("50000", "0.00001")]]
        result = self.submit("-0.0004", reduce=True)
        order, = self.sdk.orders
        self.assertTrue(order["reduceOnly"])
        self.assertEqual(D(order["origSz"]), D("0.0004"))
        self.assertEqual(result["state"], "partial")
        self.assertEqual(D(result["position"]), D("0.00039"))
