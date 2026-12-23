"""Reproducible public quote study. Forbid network, key lookup and any real signature."""
from decimal import Decimal as D
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

import gateway
from history import COINS,load,digest
import ioc_depth
import quote_study as study
from tests.test_gateway import ACCOUNT


class PublicQuotes(unittest.TestCase):
    def setUp(self):
        self.data=load(study.DATA)
        self.source=self.data["sample"]
        self.event=self.source["samples"][2]
        self.specs=study.validate_sample(self.source)
        self.enterContext(patch("http.client.HTTPSConnection",side_effect=AssertionError("network forbidden")))
        boundary=self.enterContext(patch.object(gateway,"subprocess"))
        boundary.run.side_effect=AssertionError("key lookup forbidden")
        self.addCleanup(boundary.run.assert_not_called)

    def test_saved_report_replayed_without_wallet(self):
        p=study.run()
        self.assertEqual(len(p["observations"]),24)
        self.assertFalse(p["approved_for_trading"] or p["credentials_used"])
        for c in COINS:
            self.assertEqual(p["totals"][c]["windows"],12)
            self.assertEqual(p["totals"][c]["reasons"],{"paper veto":4})
            self.assertEqual(p["totals"][c]["passed"],8)
        self.assertEqual(p["totals"]["ETH"]["fixed_limit"]["5"]["passing_checks"]["full"],7)

    def test_later_partial_does_not_reprice_or_resize_entry(self):
        def result():
            return study.score(self.event,"ETH",self.specs["ETH"])
        prior=result()
        self.assertTrue(prior["passed"])
        self.assertEqual(D(prior["qty"]),D("-0.0114"))
        newer=prior.pop("later")
        self.assertTrue(newer["1"]["depth"]["full"])
        self.assertEqual(D(newer["5"]["depth"]["covered"]),D(".0077"))
        self.assertEqual(newer["5"]["depth"]["limit"],prior["depth"]["price"])
        self.event["5"]["ETH"]=dict(failure="TimeoutError",t=self.event["5"]["ETH"]["arrived"])
        current=result()
        self.assertEqual(current.pop("later")["5"],{"failure":"quote unavailable"})
        self.assertEqual(prior,current)

    def test_missing_quote_counts_as_missed_comparison(self):
        self.event["quote"]["ETH"]=dict(failure="TimeoutError",t=self.event["quote"]["ETH"]["arrived"])
        row=study.score(self.event,"ETH",self.specs["ETH"])
        self.assertFalse(row["passed"])
        self.assertEqual(row["reasons"],["quote unavailable"])
        self.assertEqual(study.aggregate([row])["priced"],0)

    def test_quote_deadline_and_stale_paper_view(self):
        original=self.event["final"]["t"]
        self.event["final"]["t"]=original+1500
        row=study.score(self.event,"BTC",self.specs["BTC"])
        self.assertIn("entry quote deadline too close",row["reasons"])
        self.assertFalse(row["passed"])
        self.event["final"]["t"]=original
        self.event["initial"]["state"]["last_ok"]-=90000
        row=study.score(self.event,"BTC",self.specs["BTC"])
        self.assertIn("stale paper state",row["reasons"])
        self.assertFalse(row["passed"])

    def test_changed_paper_veto_even_with_new_sample_digest(self):
        self.event["initial"]["state"]["last_gate"]["ETH"]="Adverse order book"
        self.data["digest"]=digest(self.source)
        with self.assertRaisesRegex(ValueError,"unlinked paper"):
            study.replay(self.data)

    def test_early_followup_rejected(self):
        self.event["1"]["BTC"]["sent"]-=700
        with self.assertRaisesRegex(ValueError,"early follow-up"):
            study.validate_sample(self.source)

    def test_missing_or_reassigned_contract_rejected(self):
        universe=self.source["last"]["response"]["universe"]
        btc=self.specs["BTC"]["asset"]
        eth=self.specs["ETH"]["asset"]
        universe[btc],universe[eth]=universe[eth],universe[btc]
        with self.assertRaisesRegex(ValueError,"specifications"):
            study.validate_sample(self.source)
        universe.append(universe[eth])
        with self.assertRaisesRegex(ValueError,"ambiguous"):
            ioc_depth.instruments(self.source["last"]["response"])

    def test_duplicate_and_wrong_host_rejected(self):
        with self.assertRaisesRegex(ValueError,"duplicate"):
            study.testnet_public._unique([("levels",[]),("levels",[])])
        self.source["host"]="other.invalid"
        with self.assertRaisesRegex(ValueError,"source"):
            study.validate_sample(self.source)

    @unittest.skipUnless(find_spec("hyperliquid"),"optional SDK absent")
    def test_official_sdk_with_full_observed_universe(self):
        """Inspect serialized IOC and cancel requests before transport. No execution is inferred."""
        from hyperliquid.exchange import Exchange
        from hyperliquid.utils.types import Cloid
        from hyperliquid.info import Info
        net=self.enterContext(patch("requests.sessions.Session.request",
                                    side_effect=AssertionError("network forbidden")))
        self.addCleanup(net.assert_not_called)
        signer=self.enterContext(patch("hyperliquid.exchange.sign_l1_action",return_value=None))
        outbound=self.enterContext(patch.object(Exchange,"post",return_value={
            "status":"ok","response":{"type":"order","data":{"statuses":[{"error":"offline stop"}]}}}))
        directory=Path(self.enterContext(TemporaryDirectory()))
        body=self.source["first"]["response"]
        report=json.loads(study.REPORT.read_text())
        for j,row in enumerate(report["observations"]):
            # Exercise the transport for every book, including those vetoed by the paper
            # controller. Only the isolated low-level gateway is under test here.
            event=self.source["samples"][row["index"]]
            c=row["coin"]
            now=row["t"]
            qty=D(row["qty"])
            book=event["quote"][c]["response"]
            api=Exchange(None,base_url=gateway.TESTNET,timeout=6,meta=body,
                         spot_meta=dict(universe=[],tokens=[]))
            api.atlas_instruments=ioc_depth.instruments(body)
            asset=next(i for i,x in enumerate(body["universe"]) if x["name"]==c)
            self.assertEqual(asset,{"BTC":3,"ETH":4}[c])
            def info(route,payload):
                self.assertEqual(route,"/info")
                if payload['type']=='activeAssetData':
                    self.assertEqual(payload,dict(type='activeAssetData',user=ACCOUNT,coin=c))
                    return dict(user=ACCOUNT,coin=c,leverage=dict(type='cross',value=1),
                                markPx=book['levels'][1][0]['px'],maxTradeSzs=['1']*2,
                                availableToTrade=['500']*2)
                return {"openOrders":[], "userAbstraction":"disabled", "l2Book":book,
                        "clearinghouseState":dict(time=now,assetPositions=[],withdrawable="500",
                             marginSummary=dict(totalNtlPos="0",totalMarginUsed="0",
                                                accountValue="500",totalRawUsd="500"))}[payload["type"]]
            with self.subTest(symbol=c,window=row["index"]), \
                    patch.object(Info,"post",side_effect=info), \
                    patch.object(gateway,"_connect",return_value=(api,Cloid)), \
                    patch.object(gateway,"_ms",return_value=now), \
                    patch("hyperliquid.exchange.get_timestamp_ms",return_value=now), \
                    gateway.Gateway(ACCOUNT,directory/f"{j}.sqlite3",consent=gateway.CONSENT) as g:
                result=g.submit("offline",c,str(qty),valid_until_ms=now+20_000,reduce_only=False)
                self.assertEqual(result["state"],"rejected")
                route,request=outbound.call_args.args
                self.assertEqual(route,"/exchange")
                self.assertIsNone(request["signature"])
                self.assertFalse(signer.call_args.args[-1])
                self.assertEqual(request["expiresAfter"],book["time"]+2000)
                wire,=request["action"]["orders"]
                self.assertEqual(wire["a"],asset)
                self.assertEqual(wire["b"],qty>0)
                self.assertEqual(wire["t"],{"limit":{"tif":"Ioc"}})
                self.assertEqual(D(wire["s"]),abs(qty))
                self.assertEqual(D(wire["p"]),D(row["depth"]["price"]))
                api.cancel_by_cloid(c,Cloid(wire["c"]))
                self.assertEqual(outbound.call_args.args[1]["action"]["cancels"],
                                 [dict(asset=asset,cloid=wire["c"])])
        self.assertEqual(outbound.call_count,48)
