"""Tie archived depth to intents, cancellation targets and the prices of actual partials."""
from contextlib import closing
from decimal import Decimal as D
import json
import sqlite3
import unittest
from unittest.mock import patch

import execution_audit
import gateway
from tests import test_rehearsal
from tests.test_gateway import NOW


class DepthRecovery(unittest.TestCase):
    def setUp(self):
        self.f = test_rehearsal.Rehearsal()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()

    def corrupt_plan_and_event(self, update):
        with closing(sqlite3.connect(self.f.target)) as db, db:
            ref, data = db.execute("SELECT ref,plan FROM intents WHERE opening=1").fetchone()
            plan = json.loads(data)
            update(plan)
            db.execute("UPDATE intents SET plan=? WHERE ref=?", (json.dumps(plan),ref))
            db.execute("UPDATE events SET detail=? WHERE ref=? AND kind='intent'", (json.dumps(plan),ref))

    def test_entry_capacity_removed_from_both_copies(self):
        self.f.tick()
        self.corrupt_plan_and_event(lambda p:p["book"]["levels"][0][0].update(sz="0.00001"))
        with self.assertRaisesRegex(gateway.GuardError,"insufficient exit depth"):
            execution_audit.replay(self.f.target)

    def test_invented_preflight_price_savings(self):
        self.f.tick()
        self.corrupt_plan_and_event(lambda p:p["depth"]["requested"].update(notional="1"))
        with self.assertRaisesRegex(gateway.GuardError,"recorded quote"):
            execution_audit.replay(self.f.target)

    def test_quote_too_old_to_leave_send_budget(self):
        f=self.f
        f.sdk.book_time=NOW-1501
        with self.assertRaisesRegex(gateway.GuardError, "deadline"):
            f.tick()
        self.assertFalse(f.sdk.orders)
        with closing(sqlite3.connect(f.target)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM intents").fetchone(),(0,))

    def test_quote_expiry_is_measured_from_book_and_exit_keeps_full_window(self):
        f=self.f
        f.sdk.book_time=NOW-1500
        # Both clocks must stand still to give the exact 500 ms boundary.
        with patch.object(gateway.time,"monotonic_ns",return_value=0):
            self.assertEqual(f.tick()["state"],"filled")
        self.assertEqual(f.sdk.expiry,NOW+500)
        self.assertEqual(f.tick(flatten=True)["state"],"filled")
        self.assertEqual(f.sdk.expiry,NOW+5000)
        self.assertEqual(execution_audit.replay(f.target)["fills"],2)

    def test_future_timestamp_does_not_buy_extra_time(self):
        f=self.f
        f.sdk.book_time=NOW+900
        self.assertEqual(f.tick()["state"],"filled")
        self.assertEqual(f.sdk.expiry,NOW+2000)

    def test_short_approval_wins_over_quote_deadline(self):
        from dataclasses import replace
        self.f.tick(permit=replace(self.f.permit,valid_until_ms=NOW+710))
        self.assertEqual(self.f.sdk.expiry,NOW+710)

    def test_slow_commit_invalidates_entry_without_resending(self):
        f=self.f
        original=test_rehearsal.r._Session._dispatch_guard
        def stall(session,opening):
            original(session,opening)
            f.clock.return_value=NOW+1501
        with patch.object(test_rehearsal.r._Session,"_dispatch_guard",stall):
            self.assertEqual(f.tick()["state"],"rejected")
        self.assertFalse(f.sdk.orders)
        self.assertEqual(f.tick()["state"],"flat")
        self.assertFalse(f.sdk.orders)

    def test_audit_does_not_accept_revised_expiry_or_sizing_quote(self):
        self.f.tick()
        self.corrupt_plan_and_event(lambda p:p.update(expiry=NOW+2001))
        with self.assertRaisesRegex(gateway.GuardError,"deadline"):
            execution_audit.replay(self.f.target)
        self.corrupt_plan_and_event(lambda p:p.update(expiry=NOW+2000))
        self.corrupt_plan_and_event(lambda p:p["sizing_book"].update(time=NOW+1))
        with self.assertRaisesRegex(gateway.GuardError,"sizing timestamp"):
            execution_audit.replay(self.f.target)

    def test_reject_book_time_regression(self):
        f=self.f
        good=f.sdk.l2_snapshot("BTC")
        with patch.object(f.sdk,"l2_snapshot",side_effect=[good,dict(good,time=NOW-1)]):
            with self.assertRaisesRegex(gateway.GuardError,"regressed"):
                f.tick()
        self.assertFalse(f.sdk.orders)

    def test_no_automatic_dispatch_if_instrument_changes_in_flight(self):
        sdk = self.f.sdk
        with patch.object(sdk,"name_to_asset",side_effect=[0,0,2]), \
                patch.object(sdk,"asset_to_sz_decimals",{0:5,2:5}):
            result=self.f.tick()
        self.assertEqual(result["state"],"rejected")
        self.assertIn("instrument",result["reason"])
        self.assertFalse(sdk.orders)

    def test_no_retargeting_between_polls(self):
        self.f.tick()
        with patch.object(self.f.sdk,"name_to_asset",return_value=2), \
                patch.object(self.f.sdk,"asset_to_sz_decimals",{2:5}):
            with self.assertRaisesRegex(gateway.GuardError,"instrument"):
                self.f.tick(flatten=True)
        self.assertEqual(len(self.f.sdk.orders),1)
        self.assertEqual(self.f.tick()["state"],"filled")
        self.assertTrue(self.f.sdk.orders[1]["reduceOnly"])

    def test_fill_vs_original_ladder_for_partial_buy_and_sell(self):
        f=self.f
        f.sdk.size="0.0002"
        self.assertEqual(f.tick()["state"],"partial")
        f.sdk.size=None
        f.tick(flatten=True)
        report=execution_audit.replay(f.target,check_guard=True)
        self.assertEqual(report["instrument"],dict(asset=0,digits=5))
        buy,sell=report["orders"]
        self.assertEqual(D(buy["additional_cost_vs_displayed"]),D("0.0002")*D(50))
        self.assertEqual(D(sell["additional_cost_vs_displayed"]),D("0.0002")*D(49))

    def test_exit_more_than_displayed_has_no_estimated_blended_price(self):
        f=self.f
        f.tick()
        original=f.sdk.l2_snapshot
        def thin(coin):
            book=original(coin)
            book["levels"][0][0]["sz"]="0.00001"
            return book
        with patch.object(f.sdk,"l2_snapshot",side_effect=thin):
            f.tick(flatten=True)
        report=execution_audit.replay(f.target)
        last=report["orders"][-1]
        self.assertFalse(last["full_request_displayed"])
        self.assertIsNone(last["additional_cost_vs_displayed"])
