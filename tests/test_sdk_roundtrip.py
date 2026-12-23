"""Round-trip the optional official SDK through a strictly local testnet transport."""
from decimal import Decimal as D
from importlib.util import find_spec
from json import dumps, loads
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import gateway as gw
import journal
import paper
import rehearsal
import supervisor
from history import digest
from tests.test_gateway import ACCOUNT, NOW
from tests.test_paper import book, proposal


@unittest.skipUnless(find_spec("hyperliquid"), "optional testnet SDK absent")
class SDKRoundTrip(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "testnet.db"
        self.enterContext(patch('execution_guard.ROOT',self.path.parent/'guards'))
        self.clock = NOW
        self.position = D(0)
        self.orders, self.fills, self.calls = {}, [], []
        self.abstraction = "disabled"
        self.funding, self.ledger, self.history_queries = [], [], []
        self.outcome = "filled"
        self.drop_reply = self.delay_fills = False
        self.enterContext(patch.object(gw, "_ms", side_effect=lambda: self.clock))
        self.enterContext(patch.object(gw, "_connect", side_effect=self.connect))
        self.network = self.enterContext(patch("requests.sessions.Session.request",
                                               side_effect=AssertionError("network forbidden")))
        self.addCleanup(self.network.assert_not_called)
        self.enterContext(patch("requests.sessions.Session.post", side_effect=self.post))
        self.sign = self.enterContext(patch("hyperliquid.exchange.sign_l1_action", return_value=None))
        self.enterContext(patch("hyperliquid.exchange.get_timestamp_ms", side_effect=lambda: self.clock))

    def connect(self, account):
        from hyperliquid.exchange import Exchange
        from hyperliquid.utils.types import Cloid
        self.assertEqual(account, ACCOUNT)
        client = Exchange(None, base_url=gw.TESTNET, timeout=6,
                          meta={"universe": [{"name": "BTC", "szDecimals": 5}]},
                          spot_meta={"tokens": [], "universe": []})
        return client, Cloid

    def session(self):
        return gw.Gateway(ACCOUNT, self.path, consent=gw.CONSENT)

    def post(self, url, *, json, timeout):
        """Intercept before requests can prepare or send an HTTP request."""
        self.assertEqual(timeout, 6)
        payload = loads(dumps(json, allow_nan=False))
        if url == gw.TESTNET + "/info":
            self.calls.append(payload["type"])
            reply = self.info(payload)
        else:
            self.assertEqual(url, gw.TESTNET + "/exchange")
            self.assertIsNone(payload["signature"])
            self.assertIsNone(payload["vaultAddress"])
            self.assertFalse(self.sign.call_args.args[-1])  # SDK's is_mainnet flag
            self.assertLess(self.clock, payload["expiresAfter"])
            self.assertLessEqual(payload["expiresAfter"], self.clock + 5000)
            self.calls.append(payload["action"]["type"])
            reply = self.exchange(payload["action"])
            if self.drop_reply:
                self.drop_reply = False
                raise TimeoutError("reply lost after execution")
        response = Mock(status_code=200)
        response.json.return_value = loads(dumps(reply, allow_nan=False))
        return response

    def info(self, request):
        kind = request["type"]
        if kind == "l2Book":
            self.assertEqual(request, {"type": kind, "coin": "BTC"})
            return dict(coin="BTC", time=self.clock,
                        levels=[[dict(px=px, sz="1.2", n=3)] for px in ("49999", "50000")])
        self.assertEqual(request["user"], ACCOUNT)
        if kind == 'activeAssetData':
            self.assertEqual(request, dict(type=kind,user=ACCOUNT,coin='BTC'))
            return dict(user=ACCOUNT,coin='BTC',leverage=dict(type='cross',value=1),
                        markPx='50000',maxTradeSzs=['0.01','0.01'],availableToTrade=['490']*2)
        if kind in ("userAbstraction", "historicalOrders"):
            self.assertEqual(request, dict(type=kind, user=ACCOUNT))
            return self.abstraction if kind == "userAbstraction" else list(reversed(self.orders.values()))
        if kind == "orderStatus":
            return dict(status="order", order=self.orders[request["oid"]])
        if kind in ("userFillsByTime", "userFunding", "userNonFundingLedgerUpdates"):
            start, end = request["startTime"], request["endTime"]
            if end is not None:
                self.history_queries.append(request)
            if kind == "userFillsByTime":
                self.assertIs(request["aggregateByTime"], False)
                rows = [] if self.delay_fills else self.fills
            else:
                rows = self.ledger if kind == "userNonFundingLedgerUpdates" else self.funding
            return [row for row in rows if start <= row["time"] and (end is None or row["time"] <= end)]
        self.assertEqual(request, dict(type=kind, user=ACCOUNT, dex=""))
        if kind == "openOrders":
            return [o["order"] for o in self.orders.values() if o["status"] == "open"]
        self.assertEqual(kind, "clearinghouseState")
        pos = dict(coin="BTC", szi=str(self.position),positionValue=str(abs(self.position)*50000),
                   leverage=dict(type='cross',value=1))
        cash = 500 + sum(D(f["closedPnl"])-D(f["fee"]) for f in self.fills)
        cash += sum(D(f["delta"]["usdc"]) for f in self.funding if f["time"] <= self.clock)
        return dict(assetPositions=[{"position": pos}] if self.position else [],
                    marginSummary=dict(accountValue=str(cash), totalRawUsd=str(cash-self.position*50000),
                                       totalNtlPos=str(abs(self.position)*50000),
                                       totalMarginUsed=str(abs(self.position)*50000)),
                    withdrawable="490", time=self.clock)

    def exchange(self, action):
        if action["type"] == "cancelByCloid":
            cancel, = action["cancels"]
            self.assertEqual(cancel["asset"], 0)
            target = self.orders[cancel["cloid"]]
            self.assertEqual(target["status"], "open")
            target.update(status="canceled", statusTimestamp=self.clock)
            return dict(status="ok", response=dict(type="cancel", data=dict(statuses=["success"])))
        self.assertEqual(action["type"], "order")
        self.clock += 25  # The fill belongs to a later exchange snapshot than the preflight.
        self.assertEqual(action["grouping"], "na")
        wire, = action["orders"]
        cid = wire["c"]
        self.assertRegex(cid, r"^0x[0-9a-f]{32}$")
        self.assertNotIn(cid, self.orders)
        self.assertEqual(wire["a"], 0)
        self.assertEqual(wire["t"], {"limit": {"tif": "Ioc"}})
        self.assertEqual(wire["p"], "50050" if wire["b"] else "49950")
        self.assertIs(wire["r"], not wire["b"])
        self.assertIsInstance(wire["s"], str)
        oid = len(self.orders)+1
        order = dict(coin="BTC", oid=oid, cloid=cid, timestamp=self.clock,
                     side="B" if wire["b"] else "A", origSz=wire["s"], sz=wire["s"],
                     limitPx=wire["p"], reduceOnly=wire["r"], tif="Ioc", orderType="Limit",
                     isTrigger=False, triggerCondition="N/A", triggerPx="0.0", children=[],
                     isPositionTpsl=False)
        self.orders[cid] = dict(order=order, status=self.outcome, statusTimestamp=self.clock)
        status = {"resting": {"oid": oid}}
        if self.outcome != "open":
            amount = D(wire["s"]) if self.outcome == "filled" else D("0.0002")
            px = D(50000 if wire["b"] else 49999)
            order["sz"] = str(D(wire["s"])-amount)
            fill = dict(coin="BTC", side=order["side"], oid=oid, tid=oid*101, time=self.clock,
                        hash="0x"+f"{oid:064x}", sz=str(amount), px=str(px), crossed=True,
                        startPosition=str(self.position), fee="0.0045", feeToken="USDC",
                        dir="Open Long" if wire["b"] else "Close Long",
                        closedPnl="0" if wire["b"] else str((px-50000)*amount))
            self.fills.append(fill)
            self.position += amount if wire["b"] else -amount
            status = {"filled": dict(oid=oid, totalSz=str(amount), avgPx=str(px))}
        return dict(status="ok", response=dict(type="order", data=dict(statuses=[status])))

    def buy(self, gateway):
        return gateway.submit("buy", "BTC", "0.0004", reduce_only=False,
                              valid_until_ms=self.clock+20_000)

    def test_unsupported_account_modes_prevent_opening_without_signing(self):
        with self.session() as gateway:
            for mode in ("unifiedAccount", "portfolioMargin", "dexAbstraction", "default", None):
                self.abstraction = mode
                with self.subTest(mode=mode), self.assertRaises(gw.GuardError):
                    self.buy(gateway)
            self.assertFalse(gateway.pending())
        self.assertIn("userAbstraction", self.calls)
        self.assertNotIn("order", self.calls)
        self.sign.assert_not_called()

    def test_active_asset_owner_and_leverage_are_checked_before_the_sdk_signer(self):
        info=self.info
        def replace_margin(request):
            reply=info(request)
            if request['type']=='activeAssetData':
                reply.update(changes)
            return reply
        with self.session() as gateway,patch.object(self,'info',side_effect=replace_margin):
            for changes in (dict(user='0x'+'b'*40),dict(leverage=dict(type='cross',value=20)),
                            dict(markPx='52000'),dict(availableToTrade=['500','0.01'])):
                with self.subTest(changes=changes),self.assertRaises(gw.GuardError):
                    self.buy(gateway)
            self.assertFalse(gateway.pending())
        self.assertEqual(self.calls.count('activeAssetData'),4)
        self.assertNotIn('order',self.calls)
        self.sign.assert_not_called()

    def test_active_asset_transport_failure_after_open_cannot_disable_protective_exit(self):
        info=self.info
        def unavailable_after_open(request):
            if request['type']=='activeAssetData' and self.fills:
                raise TimeoutError
            return info(request)
        with patch.object(self,'info',side_effect=unavailable_after_open):
            result=self.supervised_close()
        self.assertEqual(self.calls.count('activeAssetData'),1)
        self.assertTrue(result['flat_confirmed'])
        self.assertEqual(result['accounting']['state'],'reconciled')

    def supervised_close(self, start=NOW+100_000):
        self.clock = start
        db = journal.connect(self.path.parent)
        self.addCleanup(db.close)
        forecast = proposal(start)
        model = forecast["Example"]
        del model["id"]
        model["id"] = digest(model)[:16]
        paper.apply(db, start, forecast, book(start, 50000), {}, None, start)
        permit = rehearsal.Approval(ACCOUNT, start, model["id"], "BTC", "long", start + 20_000)

        def advance(seconds):
            self.clock += int(seconds * 1000)
            if self.clock > start + 180_000:
                raise AssertionError("unbounded recovery")

        # The exchange fills the entry before losing the reply. The supervisor must
        # reconcile, close once and use a separate account history to check cash.
        self.drop_reply = True
        with patch.object(supervisor.time, "sleep", side_effect=advance), \
             patch.object(supervisor.time, "monotonic", side_effect=lambda: (self.clock-start)/1000):
            result = supervisor.supervise(permit, self.path.parent/"paper.sqlite3", self.path,
                                          consent=supervisor.CONSENT, controller_consent=rehearsal.CONSENT,
                                          gateway_consent=gw.CONSENT)
        self.assertEqual([o["order"]["reduceOnly"] for o in self.orders.values()], [False, True])
        self.assertEqual(self.sign.call_count, 2)
        self.assertEqual(self.position, 0)
        self.assertEqual(result["halt"], "unconfirmed order")
        return result

    def test_lost_ack_then_supervised_close_reconciles_account_history(self):
        result = self.supervised_close()
        self.assertTrue(result["flat_confirmed"])
        self.assertEqual(result["accounting"]["state"], "reconciled", result)
        self.assertIn("historicalOrders", self.calls)
        self.assertEqual({q["type"] for q in self.history_queries},
                         {"userFillsByTime", "userFunding", "userNonFundingLedgerUpdates"})
        self.assertEqual(len({(q["startTime"], q["endTime"]) for q in self.history_queries}), 1)
        for query in self.history_queries:
            self.assertLessEqual(query["startTime"], self.fills[0]["time"])
            self.assertGreaterEqual(query["endTime"], self.fills[-1]["time"])
            self.assertLessEqual(query["endTime"], self.clock)

    def test_offsetting_transfers_still_require_review_after_flat(self):
        self.ledger = [dict(time=NOW+101_000+i, hash="0x"+f"{i+100:064x}",
                            delta=dict(type="accountClassTransfer", usdc="1", toPerp=to_perp))
                       for i, to_perp in enumerate((True, False))]
        result = self.supervised_close()
        self.assertIn("userNonFundingLedgerUpdates", self.calls)
        self.assertEqual(result["accounting"]["state"], "review_required", result)

    def test_lost_ack_while_holding_through_hourly_funding_credit(self):
        # At 50,000 the long earns 0.00035 USDC while its fill is still unacknowledged.
        self.funding = [dict(time=NOW+100, hash="0x"+"f"*64,
                             delta=dict(type="funding", coin="BTC", szi="0.00035",
                                        fundingRate="-0.00002", usdc="0.00035", nSamples=None))]
        result = self.supervised_close(start=NOW-2000)
        self.assertLess(self.fills[0]["time"], NOW)
        self.assertGreater(self.fills[1]["time"], NOW+100)
        self.assertIn("userFunding", self.calls)
        self.assertEqual(result["accounting"]["state"], "reconciled", result)

    def test_partial_ioc_and_reduce_only_exit(self):
        self.outcome = "canceled"  # partial fill, IOC remainder canceled
        with self.session() as gateway:
            opened = self.buy(gateway)
            self.assertEqual(opened["state"], "partial")
            self.assertEqual(D(opened["position"]), D("0.0002"))
            self.outcome = "filled"
            self.abstraction = "unifiedAccount"  # A mode change must not prevent reduction.
            self.clock += 1000
            closed = gateway.submit("exit", "BTC", "-0.0002", reduce_only=True,
                                    valid_until_ms=self.clock+20_000)
            self.assertEqual(closed["state"], "filled")
            self.assertEqual(D(closed["position"]), 0)
            self.assertEqual([f["oid"] for f in closed["fills"]], [closed["oid"]])
            self.assertEqual(D(closed["realized"]), D("-0.0002"))
            self.assertEqual(D(closed["net_closed_after_fees"]), D("-0.0047"))
            self.assertFalse(gateway.pending())
        self.assertEqual(self.calls.count("order"), 2)
        self.assertEqual(self.calls.count("userFillsByTime"), 2)

    def test_lost_reply_delayed_fill_and_restart_dispatch_once(self):
        self.drop_reply = True
        with self.session() as gateway:
            self.assertEqual(self.buy(gateway)["state"], "uncertain")
        self.clock += 1000
        self.delay_fills = True
        with self.session() as gateway:
            self.assertEqual(self.buy(gateway)["state"], "uncertain")
            self.assertEqual(gateway.pending(), ["buy"])
        self.clock += 1000
        self.delay_fills = False
        with self.session() as gateway:
            settled = gateway.reconcile("buy")
            self.assertEqual(settled["state"], "filled")
            self.assertEqual(D(settled["position"]), D("0.0004"))
            self.assertEqual(self.buy(gateway), settled)
        self.assertEqual(self.calls.count("order"), 1)
        self.assertEqual(self.calls.count("orderStatus"), 2)
        self.assertEqual(self.sign.call_count, 1)

    def test_cancel_open_order_after_restart(self):
        self.outcome = "open"
        with self.session() as gateway:
            self.assertEqual(self.buy(gateway)["state"], "open")
        self.clock += 1000
        with self.session() as gateway:
            result = gateway.cancel("buy")
            self.assertEqual(result["state"], "canceled")
            self.assertEqual(D(result["position"]), 0)
            self.assertFalse(gateway.pending())
        self.assertEqual(self.calls.count("order"), 1)
        self.assertEqual(self.calls.count("cancelByCloid"), 1)
