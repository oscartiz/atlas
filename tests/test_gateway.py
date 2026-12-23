"""Local fakes only. Never import the optional SDK or touch macOS Keychain."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

import gateway as g

ACCOUNT = "0x" + "a" * 40
NOW = 1_800_000_000_000


class FakeExchange:
    base_url = g.TESTNET
    asset_to_sz_decimals = {0: 5, 1: 4}

    def __init__(self, db):
        self.info = self
        self.session = Mock()
        self.db = db
        self.position = "0"
        self.equity = "500"
        self.open = []
        self.book_time = self.account_time = NOW
        self.bid, self.ask = "49999", "50000"
        self.orders = []
        self.status = "filled"
        self.abstraction = "disabled"
        self.fail = None
        self.fills = []
        self.cancelled = []
        self.size = None

    def name_to_asset(self, name):
        return {"BTC": 0, "ETH": 1}[name]

    def query_user_abstraction_state(self, account):
        assert account == ACCOUNT
        return self.abstraction

    def post(self, route, body):
        coin=body['coin']
        assert route=='/info' and body==dict(type='activeAssetData',user=ACCOUNT,coin=coin)
        return dict(user=ACCOUNT,coin=coin,leverage=dict(type='cross',value=1),
                    maxTradeSzs=['1','1'],availableToTrade=[self.equity]*2,markPx=self.ask)

    def user_state(self, account):
        assert account == ACCOUNT
        value=str(abs(g.D(self.position))*g.D(self.ask))
        return {"assetPositions": [] if not g.D(self.position) else [
            {"position": {"coin": "BTC", "szi": self.position,"positionValue":value,
                          "leverage":dict(type='cross',value=1)}}],
            "marginSummary": {"accountValue": self.equity, "totalNtlPos": value,
                              "totalMarginUsed": value, "totalRawUsd": self.equity},
            "time": self.account_time, "withdrawable": self.equity}

    def open_orders(self, account):
        return self.open

    def l2_snapshot(self, coin):
        return {"coin": coin, "time": self.book_time,
                "levels": [[{"px": self.bid, "sz": "1.0", "n": 2}],
                           [{"px": self.ask, "sz": "1.0", "n": 2}]]}

    def set_expires_after(self, expiry):
        self.expiry = expiry

    def order(self, coin, buy, sz, price, kind, *, reduce_only, cloid):
        # Verify that a *separate connection* sees the intent before signed I/O.
        db = sqlite3.connect(self.db)
        try:
            plan, state = db.execute("SELECT plan,state FROM intents WHERE cloid=?",
                                     (cloid,)).fetchone()
            assert state == "pending" and g.D(json.loads(plan)["price"]) == g.D(str(price))
        finally:
            db.close()
        assert kind == {"limit": {"tif": "Ioc"}} and self.expiry == json.loads(plan)["expiry"]
        if not reduce_only:
            assert self.expiry <= self.book_time + 2000
        oid = len(self.orders) + 1
        self.orders.append(dict(coin=coin, side="B" if buy else "A", origSz=str(sz),
                                sz=str(sz), limitPx=str(price), reduceOnly=reduce_only,
                                cloid=cloid, oid=oid, timestamp=self.account_time, tif="Ioc", isTrigger=False))
        if self.status == "filled":
            amount = g.D(self.size or str(sz))
            self.orders[-1]["sz"] = str(g.D(str(sz)) - amount)
            before = self.position
            self.position = str(g.D(self.position) + (amount if buy else -amount))
            self.fills.append(dict(coin=coin, oid=oid, side=self.orders[-1]["side"],
                                   sz=str(amount), px=str(price), fee="0.01",
                                   time=self.account_time, tid=oid*42, feeToken="USDC",
                                   closedPnl="0", startPosition=before))
            result = {"filled": {"oid": oid, "totalSz": str(amount)}}
        elif self.status == "open":
            result = {"resting": {"oid": oid}}
        else:
            result = {"error": "insufficient margin"}
        if self.fail:
            raise self.fail
        return {"status": "ok", "response": {"type": "order", "data": {"statuses": [result]}}}

    def query_order_by_cloid(self, account, cid):
        if self.status == "unknown":
            return {"status": "unknownOid"}
        order = next(o for o in self.orders if o["cloid"] == cid)
        return {"status": "order", "order": {"order": order, "status": self.status,
                                               "statusTimestamp": order["timestamp"]}}

    def user_fills_by_time(self, account, since):
        return self.fills

    def cancel_by_cloid(self, coin, cid):
        self.cancelled.append((coin, cid))
        self.status = "canceled"
        return {"status": "ok"}


class TestGateway(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.db = Path(folder) / "gateway.db"
        self.sdk = FakeExchange(self.db)
        self.connect = self.enterContext(patch.object(g, "_connect", return_value=(self.sdk, str)))
        self.enterContext(patch.object(g, "_ms", return_value=NOW))
        self.gateway = self.enterContext(self.session())

    def session(self, account=ACCOUNT):
        return g.Gateway(account, self.db, consent=g.CONSENT)

    def send(self, ref="unique", size="0.0004", reduce=False, expiry=NOW + 20_000):
        return self.gateway.submit(ref, "BTC", size, reduce_only=reduce, valid_until_ms=expiry)

    def restart(self):
        self.gateway.__exit__()
        self.gateway = self.enterContext(self.session())

    def test_consent_account_and_endpoint(self):
        with self.assertRaises(g.GuardError):
            g.Gateway(ACCOUNT, self.db, consent="yes")
        with self.assertRaises(g.GuardError):
            self.session("not-an-address")
        self.connect.assert_called_once_with(ACCOUNT)
        self.sdk.base_url = "https://example.org"
        with self.assertRaises(g.GuardError):
            self.send()
        self.assertFalse(self.sdk.orders)

    def test_lock_and_owner(self):
        with self.assertRaises(BlockingIOError):
            with self.session():
                self.fail()
        self.gateway.__exit__()
        with self.assertRaisesRegex(g.GuardError, "bound"):
            with self.session("0x" + "b" * 40):
                self.fail()

    def test_fill_and_duplicate_suppression(self):
        settled = self.send()
        self.assertEqual(settled["state"], "filled")
        self.assertEqual(settled["position"], "0.0004")
        self.assertEqual(settled["fills"][0]["fee"], "0.01")
        self.assertEqual(self.sdk.orders[0]["limitPx"], "50050.0")
        self.assertRegex(self.sdk.orders[0]["cloid"], r"^0x[0-9a-f]{32}$")
        self.restart()
        self.assertEqual(self.send(expiry=NOW - 1), settled)
        with self.assertRaisesRegex(g.GuardError, "different"):
            self.send(size="-0.0004")
        with self.assertRaisesRegex(g.GuardError, "flat"):
            self.send("increase")
        self.assertEqual(len(self.sdk.orders), 1)

    def test_stale_and_bad_prices(self):
        for field, value in (("book_time", NOW - 10_001), ("account_time", NOW + 1001),
                             ("bid", "NaN"), ("ask", "49998"), ("bid", "40000"),
                             ("open", [{"oid": 1}]), ("equity", "180")):
            original = getattr(self.sdk, field)
            setattr(self.sdk, field, value)
            with self.subTest(field=field), self.assertRaises(g.GuardError):
                self.send()
            setattr(self.sdk, field, original)
        self.assertFalse(self.sdk.orders)

    def test_bad_order(self):
        for size in ("NaN", "-Infinity", "0", "0.00001", "0.000401", "0.0005", "-0.001"):
            with self.subTest(size=size), self.assertRaises(g.GuardError):
                self.send(size=size)
        for expiry in (NOW, NOW + 30_001):
            with self.assertRaises(g.GuardError):
                self.send(expiry=expiry)
        with self.assertRaises(g.GuardError):
            self.send(reduce=1)
        with self.assertRaises(g.GuardError):
            self.gateway.submit("bad", "DOGE", "1", valid_until_ms=NOW + 5000)
        self.assertFalse(self.sdk.orders)

    def test_explicit_standard_mode_only_for_entry(self):
        for mode in ("unifiedAccount", "portfolioMargin", "default", "dexAbstraction", None, False):
            self.sdk.abstraction = mode
            with self.subTest(mode=mode), self.assertRaisesRegex(g.GuardError, "abstraction"):
                self.send()
        self.assertFalse(self.sdk.orders)
        self.sdk.position = ".0002"
        self.sdk.query_user_abstraction_state = Mock(side_effect=TimeoutError)
        self.assertEqual(self.send(size="-.0002", reduce=True)["state"], "filled")
        self.sdk.query_user_abstraction_state.assert_not_called()

    def test_flat_equity_and_collateral_must_agree(self):
        state = self.sdk.user_state(ACCOUNT)
        self.sdk.user_state = Mock(return_value=state)
        for field in ("totalMarginUsed", "totalNtlPos", "totalRawUsd"):
            with patch.dict(state["marginSummary"], {field: "1"}), self.assertRaisesRegex(
                    g.GuardError, "inconsistent flat"):
                self.send()
        self.assertFalse(self.sdk.orders)

    def test_stop_and_reduce_only(self):
        self.gateway.stop.touch()
        with self.assertRaisesRegex(g.GuardError, "stopped"):
            self.send()
        self.sdk.position = "0.0003"
        for size in ("0.0002", "-0.0004"):
            with self.assertRaisesRegex(g.GuardError, "reduction"):
                self.send(size=size, reduce=True)
        result = self.send(size="-0.0003", reduce=True)
        self.assertEqual(g.D(result["position"]), 0)
        self.assertTrue(self.sdk.orders[-1]["reduceOnly"])

    def test_lost_reply_prevents_resend_even_after_restart(self):
        self.sdk.fail = TimeoutError("sensitive message")
        result = self.send()
        self.assertEqual(result["state"], "uncertain")
        self.assertEqual(result["reason"], "TimeoutError")
        self.sdk.status = "unknown"
        self.restart()
        self.assertEqual(self.gateway.pending(), ["unique"])
        self.assertEqual(self.send()["state"], "uncertain")
        with self.assertRaisesRegex(g.GuardError, "reconcile"):
            self.send("new")
        self.sdk.status = "filled"
        self.assertEqual(self.gateway.reconcile("unique")["state"], "filled")
        self.assertFalse(self.gateway.pending())
        self.assertEqual(len(self.sdk.orders), 1)

    def test_crash_after_dispatch(self):
        self.sdk.fail = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.send()
        self.restart()
        self.assertEqual(self.gateway.pending(), ["unique"])
        self.assertEqual(self.send()["state"], "filled")
        self.assertEqual(len(self.sdk.orders), 1)

    def test_disagreement_stays_pending(self):
        self.sdk.fail = TimeoutError()
        self.send()
        fill = self.sdk.fills.pop()
        self.assertEqual(self.send()["state"], "uncertain")
        self.sdk.fills.append(fill)
        self.sdk.position = "0"
        self.assertEqual(self.send()["state"], "uncertain")
        self.sdk.position = "0.0004"
        self.sdk.orders[0]["side"] = "A"
        self.assertEqual(self.send()["state"], "uncertain")
        self.assertEqual(self.gateway.pending(), ["unique"])

    def test_partial_ioc(self):
        self.sdk.size = "0.0001"
        result = self.send(size="-0.0004")
        self.assertEqual(result["state"], "partial")
        self.assertEqual(result["qty"], "-0.0001")
        self.assertFalse(self.gateway.pending())

    def test_cancel_by_cloid(self):
        self.sdk.status = "open"
        self.assertEqual(self.send()["state"], "open")
        self.gateway.stop.touch()
        self.assertEqual(self.gateway.cancel("unique")["state"], "canceled")
        self.assertEqual(self.sdk.cancelled, [("BTC", self.sdk.orders[0]["cloid"])])
        with self.assertRaises(g.GuardError):
            self.gateway.cancel("unique")

    def test_rejection_is_durable_and_throttled(self):
        self.sdk.status = "rejected"
        for ref in ("first", "first", "second", "third"):
            self.assertEqual(self.send(ref)["state"], "rejected")
        with self.assertRaisesRegex(g.GuardError, "frequency"):
            self.send("fourth")
        self.assertEqual(len(self.sdk.orders), 3)

    def test_loss_cap(self):
        self.send()
        self.send("exit", "-0.0004", True)
        self.sdk.equity = "498"
        with self.assertRaisesRegex(g.GuardError, "loss cap"):
            self.send("new")


class TestConnection(unittest.TestCase):
    """Exercise the credential boundary with simulated inputs and no SDK installed."""

    def setUp(self):
        self.account = Mock()
        self.account.from_key.return_value.address = "0x" + "b" * 40
        self.sdk = Mock()
        self.exchange = self.sdk.return_value
        self.exchange.info.post.return_value = {"role": "agent", "data": {"user": ACCOUNT}}
        self.meta = {"universe": [dict(name="ETH", szDecimals=4), dict(name="BTC", szDecimals=5)]}
        self.public = self.enterContext(patch.object(g.testnet_public, "read",
                                                     return_value={"response": self.meta}))
        self.exchange.info.name_to_asset.side_effect = {"BTC":1,"ETH":0}.__getitem__
        self.exchange.info.asset_to_sz_decimals = {0:4, 1:5}
        self.enterContext(patch.dict("sys.modules", {
            "eth_account": Mock(Account=self.account),
            "hyperliquid.exchange": Mock(Exchange=self.sdk),
            "hyperliquid.utils.constants": Mock(TESTNET_API_URL=g.TESTNET),
            "hyperliquid.utils.types": Mock(Cloid=str),
        }))
        self.keychain = self.enterContext(patch.object(g.subprocess, "run"))
        self.keychain.return_value.stdout = b"simulation-only\n"

    def test_agent_is_verified_and_testnet_pinned(self):
        exchange, _ = g._connect(ACCOUNT)
        self.assertIs(exchange, self.exchange)
        self.keychain.assert_called_once_with(
            ["/usr/bin/security", "find-generic-password", "-s", g.KEYCHAIN_SERVICE,
             "-a", ACCOUNT, "-w"], capture_output=True, timeout=30, check=True)
        self.sdk.assert_called_once_with(self.account.from_key.return_value,
                                         base_url=g.TESTNET, account_address=ACCOUNT, timeout=6,
                                         meta=self.meta, spot_meta={"tokens":[],"universe":[]})
        self.assertEqual(exchange.atlas_instruments["BTC"], {"asset":1,"digits":5})
        self.exchange.info.post.assert_called_once_with(
            "/info", {"type": "userRole", "user": "0x" + "b" * 40})
        self.assertEqual(exchange.session.max_redirects, 0)

    def test_rejects_master_and_wrong_agent(self):
        self.account.from_key.return_value.address = ACCOUNT
        with self.assertRaisesRegex(g.GuardError, "master"):
            g._connect(ACCOUNT)
        self.sdk.assert_not_called()
        self.account.from_key.return_value.address = "0x" + "b" * 40
        self.exchange.info.post.return_value["data"]["user"] = "0x" + "c" * 40
        with self.assertRaisesRegex(g.GuardError, "dedicated"):
            g._connect(ACCOUNT)
        self.exchange.session.close.assert_called_once()

    def test_invalid_metadata_rejected_before_keychain(self):
        self.meta["universe"][0]["szDecimals"] = 5
        with self.assertRaisesRegex(g.GuardError, "contract"):
            g._connect(ACCOUNT)
        self.keychain.assert_not_called()
        self.sdk.assert_not_called()

    def test_conflicting_sdk_mapping_precedes_account_request(self):
        self.exchange.info.name_to_asset.side_effect = lambda coin: 0
        with self.assertRaisesRegex(g.GuardError, "mapping"):
            g._connect(ACCOUNT)
        self.exchange.info.post.assert_not_called()
        self.exchange.session.close.assert_called_once()
