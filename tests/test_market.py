"""Offline tests of the public data boundary. No credentials or network."""
import collections
import io
import json
import unittest
import urllib.error
from unittest.mock import patch

import market

H = market.HOUR
B = market.BAR
T = 100_000 * B


def candle(t):
    return dict(t=t, T=t + B - 1, i="4h", s="BTC", o="4", l="3", h="6", c="5", v="20")


def event(t):
    return dict(time=t, coin="BTC", fundingRate="-0.0001")


def sample():
    meta = [{"universe": [{"name": "BTC", "szDecimals": 5}]},
            [dict(funding="0.00001", openInterest="120", dayNtlVlm="5000",
                  markPx="40.5", oraclePx="41")]]
    book = dict(time=T, coin="BTC",
                levels=[[{"px": "40", "sz": "2"}, {"px": "39", "sz": "1"}],
                        [{"px": "41", "sz": "3"}, {"px": "42", "sz": "8"}]])
    return meta, book


@patch("market.time.time", return_value=(T + H) / 1000)
@patch("market._info")
class HistoryTests(unittest.TestCase):
    def test_closed_only_sorted(self, get, _):
        get.return_value = [candle(T + offset * B) for offset in (0, -1, -2, -3, -1)]
        rows = market.candles("BTC", T - 3*B + 1, T + B)
        self.assertEqual([r["t"] for r in rows], [T - 2*B, T - B])
        self.assertEqual(rows[0]["o"], 4.0)
        self.assertEqual(get.call_args.args[0]["req"]["endTime"], T - 1)
        rows = market.candles("BTC", T - 2*B, T - 1)
        self.assertEqual([r["t"] for r in rows], [T - 2*B])

    def test_outside_retention(self, get, _):
        self.assertEqual(market.candles("BTC", 0, T - 5000*B), [])
        self.assertEqual(market.candles("BTC", T, T + B), [])
        get.assert_not_called()

    def test_invalid_candles(self, get, _):
        for changes in ({"v": -1}, {"h": "3"}, {"l": 5}, {"o": 0}, {"c": "nan"},
                        {"v": False}, {"s": "ETH"}, {"T": T}, {"i": "1h"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                get.return_value = [candle(T - B) | changes]
                market.candles("BTC", T - B, T)

    def test_pagination_hour_rounding_and_exclusive_end(self, get, _):
        first = T - 501*H
        page = [event(first + i*H + 273) for i in range(500)]
        get.side_effect = [page, [page[-1], event(T - H - 3), event(T + 100)]]
        rows = market.funding("BTC", first, T)
        self.assertEqual([r["t"] for r in rows], list(range(first, T, H)))
        self.assertEqual(rows[-1]["rate"], -0.0001)
        self.assertEqual(get.call_args.args[0]["startTime"], page[-1]["time"] + 1)
        self.assertGreater(get.call_args.args[0]["endTime"], T)

    def test_end_overlap_includes_delayed_event(self, get, _):
        get.return_value = [event(T + 9_000)]
        self.assertEqual(market.funding("BTC", T, T + 1), [{"t": T, "rate": -0.0001}])
        self.assertGreater(get.call_args.args[0]["endTime"], T + 9_000)

    def test_missing_hour_is_never_fabricated(self, get, _):
        get.return_value = [event(T - 2*H), event(T)]
        self.assertEqual([r["t"] for r in market.funding("BTC", T - 2*H, T + 1)],
                         [T - 2*H, T])

    def test_bad_funding(self, get, _):
        for changes in ({"fundingRate": "inf"}, {"fundingRate": -0.006},
                        {"fundingRate": "0.0003"}, {"coin": "ETH"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                get.return_value = [event(T), event(T + 1) | changes]
                market.funding("BTC", T, T + 1)

    def test_stalled_page(self, get, _):
        get.return_value = [event(T - H)] * 500
        with self.assertRaisesRegex(ValueError, "stalled"):
            market.funding("BTC", T - H, T)


@patch("market._info")
class SnapshotTests(unittest.TestCase):
    def test_market_shape(self, get):
        get.side_effect = sample()
        snapshot = market.snapshots(["BTC"])["BTC"]
        self.assertEqual(snapshot, dict(t=T, mark=40.5, oracle=41, oi=120,
                                        funding=0.00001, volume=5000, decimals=5,
                                        bids=[[40, 2], [39, 1]], asks=[[41, 3], [42, 8]]))

    def test_integrity_checks(self, get):
        for path, value in [
            ((1, "coin"), "ETH"), ((1, "time"), True),
            ((1, "levels", 0), []), ((1, "levels", 1, 0, "px"), 40),
            ((1, "levels", 0, 1, "px"), 41), ((1, "levels", 0, 0, "sz"), 0),
            ((0, 0, "universe", 0, "szDecimals"), 7),
            ((0, 0, "universe", 0, "isDelisted"), True),
            ((0, 1, 0, "oraclePx"), "nan"), ((0, 1, 0, "openInterest"), -1),
            ((0, 1), []),
        ]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                data = sample()
                target = data
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                get.side_effect = data
                market.snapshots(["BTC"])

    def test_do_not_mix_stale_context_with_fresh_book(self, get):
        get.side_effect = sample()
        with patch("market.time.monotonic", side_effect=[0, 16]), self.assertRaises(TimeoutError):
            market.snapshots(["BTC"])


@patch("market._budget", new_callable=collections.deque)
@patch("market.time.sleep")
class TransportTests(unittest.TestCase):
    def test_weight_limit(self, sleep, budget):
        with patch("market.time.monotonic", side_effect=[0, 20, 61]):
            market._reserve(1090)
            market._reserve(20)
        sleep.assert_called_once_with(40.5)
        self.assertEqual(list(budget), [(61, 20)])

    def test_rate_limit_and_transient_retry(self, sleep, budget):
        answer = io.BytesIO(b'{"ok":true}')
        answer.url = market.INFO
        error = urllib.error.HTTPError(market.INFO, 429, "", {"Retry-After": "9"}, None)
        with patch("market.urllib.request.urlopen",
                   side_effect=[error, TimeoutError(), answer]) as request:
            self.assertEqual(market._info({"type": "l2Book"}), {"ok": True})
        self.assertEqual(sleep.call_args_list[0].args[0], 9)
        self.assertEqual([w for _, w in budget], [2, 2, 2])
        req = request.call_args.args[0]
        self.assertEqual(req.full_url, "https://api.hyperliquid.xyz/info")
        self.assertEqual(json.loads(req.data), {"type": "l2Book"})

    def test_permanent_error_fails_immediately(self, sleep, _):
        error = urllib.error.HTTPError(market.INFO, 422, "", {}, None)
        with patch("market.urllib.request.urlopen", side_effect=error), self.assertRaises(urllib.error.HTTPError):
            market._info({"type": "candleSnapshot"})
        sleep.assert_not_called()

    def test_bounded_retries(self, sleep, _):
        with patch("market.urllib.request.urlopen", side_effect=TimeoutError()), self.assertRaises(TimeoutError):
            market._info({"type": "metaAndAssetCtxs"})
        self.assertEqual(sleep.call_count, 3)
