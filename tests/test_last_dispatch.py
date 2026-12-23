"""Real SDK serialization with a stub signer and local HTTP responses only."""
from importlib.util import find_spec
import unittest
from unittest.mock import patch

import gateway as gw
from tests import test_sdk_roundtrip


@unittest.skipUnless(find_spec("hyperliquid"), "requires the optional testnet SDK serializer")
class LastDispatch(unittest.TestCase):
    def setUp(self):
        self.f = test_sdk_roundtrip.SDKRoundTrip()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        from requests.sessions import Session
        # Count handoffs even if the fake exchange rejects a malformed payload.
        self.http = Session.post
        self.stop = self.f.path.parent / "STOP_TESTNET"

    def writes(self):
        return [call for call in self.http.call_args_list if call.args[0] == gw.TESTNET + "/exchange"]

    def assert_local_rejection(self):
        f = self.f
        with f.session() as gateway:
            result = f.buy(gateway)
            self.assertEqual(self.writes(), [])
            self.assertEqual(result["state"], "rejected")
            self.assertFalse(gateway.pending())
        # Reopening with the original reference cannot replace the rejected intent.
        with f.session() as gateway:
            self.assertEqual(f.buy(gateway), result)
        self.assertEqual(self.writes(), [])
        f.sign.assert_called_once()

    def test_stop_appears_while_signing(self):
        self.f.sign.side_effect = lambda *args: self.stop.touch()
        self.assert_local_rejection()
        self.assertTrue(self.stop.exists())

    def test_signing_leaves_only_499_ms_of_quote_life(self):
        def delay(*args):
            self.f.clock += 1501
        self.f.sign.side_effect = delay
        self.assert_local_rejection()

    def test_elapsed_deadline_even_when_wall_clock_stalls(self):
        with patch.object(gw.time, "monotonic_ns", return_value=9_000_000_000) as elapsed:
            def delay(*args):
                elapsed.return_value += 1_501_000_000
            self.f.sign.side_effect = delay
            self.assert_local_rejection()

    def mutate_after_signing(self, change):
        from hyperliquid.exchange import Exchange
        post = Exchange._post_action

        def changed(client, action, signature, nonce):
            change(action)
            return post(client, action, signature, nonce)

        with patch.object(Exchange, "_post_action", changed):
            self.assert_local_rejection()

    def test_wire_size_must_match_reserved_intent(self):
        self.mutate_after_signing(lambda action: action["orders"][0].update(s="0.0003"))

    def test_wire_asset_must_match_reserved_intent(self):
        self.mutate_after_signing(lambda action: action["orders"][0].update(a=1))

    def test_wire_action_must_still_be_an_order(self):
        self.mutate_after_signing(lambda action: action.update(type="cancelByCloid"))

    def test_stop_still_allows_a_protective_reduction(self):
        f = self.f
        with f.session() as gateway:
            self.assertEqual(f.buy(gateway)["state"], "filled")
            self.stop.touch()
            f.clock += 1000
            closed = gateway.submit("exit", "BTC", "-0.0004", reduce_only=True,
                                    valid_until_ms=f.clock + 20_000)
        self.assertEqual(closed["state"], "filled")
        self.assertEqual(f.position, 0)
        self.assertEqual(len(self.writes()), 2)

    def test_stop_still_allows_cancel_of_known_open_order(self):
        f = self.f
        f.outcome = "open"
        with f.session() as gateway:
            self.assertEqual(f.buy(gateway)["state"], "open")
        self.stop.touch()
        f.clock += 1000
        with f.session() as gateway:
            self.assertEqual(gateway.cancel("buy")["state"], "canceled")
        order, cancel = [call.kwargs["json"]["action"] for call in self.writes()]
        self.assertEqual(cancel["type"], "cancelByCloid")
        self.assertEqual(cancel["cancels"][0]["cloid"], order["orders"][0]["c"])

    def test_lost_reply_after_http_is_uncertain_until_reconciliation(self):
        f = self.f
        f.drop_reply = True
        with f.session() as gateway:
            self.assertEqual(f.buy(gateway)["state"], "uncertain")
            self.assertEqual(gateway.pending(), ["buy"])
        f.clock += 1000
        with f.session() as gateway:
            self.assertEqual(f.buy(gateway)["state"], "filled")
            self.assertFalse(gateway.pending())
        self.assertEqual(len(self.writes()), 1)
        f.sign.assert_called_once()
