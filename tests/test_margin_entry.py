"""Exercise the testnet margin gate at order submission using only a local venue."""
from contextlib import closing
from decimal import Decimal as D
import sqlite3
import unittest
from unittest.mock import Mock, patch

import gateway as gw
from tests import test_gateway, test_rehearsal


class TestMarginEntry(unittest.TestCase):
    def setUp(self):
        self.fixture = test_gateway.TestGateway()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.sdk = self.fixture.sdk
        self.send = self.fixture.send
        self.asset = dict(user="0x" + "A" * 40, coin="BTC",
                          leverage=dict(type="cross", value=1), markPx="50000",
                          maxTradeSzs=["1", "1"], availableToTrade=["500", "500"])
        self.sdk.post = Mock(return_value=self.asset)

    def blocked(self, size="0.0004"):
        with self.assertRaises(gw.GuardError):
            self.send(size=size)
        self.assertFalse(self.sdk.orders)
        self.assertIsNone(self.fixture.gateway.db.execute("SELECT 1 FROM intents").fetchone())

    def test_requires_asset_for_owner_and_integer_one_cross(self):
        for key in self.asset:
            with self.subTest(missing=key):
                self.sdk.post.return_value = {k: v for k, v in self.asset.items() if k != key}
                self.blocked()
        for changes in (dict(user="0x" + "b"*40), dict(user=None), dict(coin="ETH"),
                        dict(leverage=None), dict(leverage={"type": "cross"}),
                        dict(leverage=dict(type="isolated", value=1, rawUsd="0"))):
            with self.subTest(changes=changes):
                self.sdk.post.return_value = dict(self.asset, **changes)
                self.blocked()
        for value in (0, 2, 1.0, True, "1"):
            with self.subTest(value=value):
                self.sdk.post.return_value = dict(self.asset, leverage=dict(type="cross", value=value))
                self.blocked()

    def test_malformed_or_divergent_mark_and_invalid_capacity_vectors(self):
        for mark in ("0", "-1", "NaN", "Infinity", "5e4", 50000, None, "48900", "51200"):
            with self.subTest(mark=mark):
                self.sdk.post.return_value = dict(self.asset, markPx=mark)
                self.blocked()
        for key in ("maxTradeSzs", "availableToTrade"):
            for value in (None, "99", ["99"], ["99"]*3, [99, "99"], ["99", "NaN"],
                          ["Infinity", "99"], ["99", None], ["99", "0"]):
                with self.subTest(field=key, vector=value):
                    self.sdk.post.return_value = dict(self.asset, **{key: value})
                    self.blocked()

    def test_both_capacity_sides_must_cover_buy_limit_and_full_quantity(self):
        # 0.0004 BTC at the $50,050 buy limit requires $20.02 in either direction.
        for i in (0, 1):
            for key, short in (("maxTradeSzs", "0.00039"), ("availableToTrade", "20.019999")):
                with self.subTest(side=i, field=key):
                    prior = self.asset[key][i]
                    self.asset[key][i] = short
                    self.blocked()
                    self.asset[key][i] = prior
        self.asset.update(maxTradeSzs=["0.0004"]*2, availableToTrade=["20.02"]*2)
        self.assertEqual(self.send()["state"], "filled")

    def test_sale_checks_ask_and_mark_even_above_the_limit(self):
        # Sale limit $49,950. The ask sets the floor when mark is lower.
        for mark, short in (("49980", "19.999999"), ("50500", "20.199999")):
            for i in (0, 1):
                with self.subTest(mark=mark, side=i):
                    self.asset.update(markPx=mark, availableToTrade=["500", "500"])
                    self.asset["availableToTrade"][i] = short
                    self.blocked(size="-0.0004")
        self.asset.update(markPx="50500", availableToTrade=["20.20"]*2)
        self.assertEqual(self.send(size="-0.0004")["state"], "filled")

    def test_mark_can_exceed_cap_while_limit_and_ask_do_not(self):
        self.asset["markPx"] = "50001"
        self.blocked(size="-0.0005")
        self.asset["markPx"] = "50000"
        self.assertEqual(self.send(size="-0.0005")["state"], "filled")

    def test_mark_sets_the_effective_equity_limit(self):
        # The $20.02 limit exposure fits 10% of equity. The $20.20 marked value does not.
        self.sdk.equity = "201"
        self.asset["markPx"] = "50500"
        self.blocked()
        self.sdk.equity = "202"
        self.assertEqual(self.send()["state"], "filled")

    def delayed_response(self, delay):
        def reply(*args):
            # Keep the book current even when the margin request took too long.
            gw._ms.return_value = self.sdk.book_time = self.sdk.account_time = test_gateway.NOW + delay
            return self.asset
        self.sdk.post.side_effect = reply

    def test_stale_or_backwards_margin_reply_vetoes_before_reservation(self):
        for delay in (5001, -1):
            with self.subTest(delay=delay):
                gw._ms.return_value = self.sdk.book_time = self.sdk.account_time = test_gateway.NOW
                self.delayed_response(delay)
                self.blocked()

    def test_margin_expires_after_reservation_while_quote_is_still_fresh(self):
        self.delayed_response(4000)
        gateway = self.fixture.gateway
        guard = gateway._dispatch_guard

        def wait(opening):
            guard(opening)
            gw._ms.return_value += 1001

        with patch.object(gateway, "_dispatch_guard", side_effect=wait):
            rejected = self.send()
        self.assertEqual(rejected["state"], "rejected")
        self.fixture.restart()
        self.assertEqual(self.send(), rejected)
        self.assertEqual(self.sdk.post.call_count, 1)
        self.assertFalse(self.sdk.orders)

    def test_reconciliation_and_protective_exit_do_not_need_asset_endpoint(self):
        opened = self.send()
        self.assertEqual(opened["state"], "filled")
        self.sdk.post.assert_called_once_with("/info", dict(
            type="activeAssetData", user=test_gateway.ACCOUNT, coin="BTC"))
        self.sdk.post.reset_mock()
        self.sdk.post.side_effect = TimeoutError
        self.assertEqual(self.send(), opened)
        self.assertEqual(self.send("exit", size="-0.0004", reduce=True)["state"], "filled")
        self.sdk.post.assert_not_called()
        self.assertEqual([o["reduceOnly"] for o in self.sdk.orders], [False, True])


class TestSupervisedMargin(unittest.TestCase):
    def test_five_percent_budget_uses_mark_before_committing_an_entry(self):
        # The $50,050 limit fits $17.70. The second mark values the same size at $17.745.
        for mark in ("50000", "50700"):
            with self.subTest(mark=mark):
                f = test_rehearsal.Rehearsal()
                self.addCleanup(f.doCleanups)
                f.setUp()
                f.sdk.equity = "354"
                asset = f.sdk.post("/info", dict(type="activeAssetData", coin="BTC",
                                                 user=test_gateway.ACCOUNT))
                f.sdk.post = Mock(return_value=dict(asset, markPx=mark))
                if mark == "50000":
                    self.assertEqual(D(f.tick()["qty"]), D("0.00035"))
                else:
                    with self.assertRaises(gw.GuardError):
                        f.tick()
                    self.assertFalse(f.sdk.orders)
                    with closing(sqlite3.connect(f.target)) as db:
                        self.assertIsNone(db.execute("SELECT 1 FROM intents").fetchone())
                f.sdk.post.assert_called_once()
