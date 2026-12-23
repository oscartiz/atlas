"""Read-only public Hyperliquid perpetuals data. All ranges are [start, end) in UTC ms.

The caller checks completeness, alignment across assets and snapshot freshness.
No forward filling, synthetic rates, user data or order routes.
"""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import collections
import http.client
import json
import math
import random
import threading
import time
import urllib.error
import urllib.request

INFO = "https://api.hyperliquid.xyz/info"
HOUR = 3_600_000
BAR = 4 * HOUR
_budget = collections.deque()
_lock = threading.Lock()


def _reserve(weight):
    """Leave headroom under 1,200 REST weight per minute. Shared within this process."""
    while True:
        with _lock:
            now = time.monotonic()
            while _budget and now - _budget[0][0] >= 60.5:
                _budget.popleft()
            if sum(w for _, w in _budget) + weight <= 1100:
                _budget.append((now, weight))
                return
            delay = _budget[0][0] + 60.5 - now
        time.sleep(max(delay, 0.01))


def _info(payload):
    # History weights include the maximum page size at one unit per 60/20 rows.
    kind = payload["type"]
    weight = {"l2Book": 2, "metaAndAssetCtxs": 20, "fundingHistory": 45,
              "candleSnapshot": 104}[kind]
    req = urllib.request.Request(INFO, json.dumps(payload).encode(),
                                 {"Content-Type": "application/json"})
    for attempt in range(4):
        _reserve(weight)
        delay = 2**attempt + random.random()
        try:
            with urllib.request.urlopen(req, timeout=12) as response:
                if response.url != INFO:
                    raise ValueError("unexpected /info redirect")
                return json.load(response)
        except urllib.error.HTTPError as exc:
            exc.close()
            if attempt == 3 or exc.code not in (408, 429, 500, 502, 503, 504):
                raise
            if exc.code == 429:
                retry = exc.headers.get("Retry-After", "")
                delay = max(delay, int(retry) if retry.isdigit() else 61)
                if delay > 120:
                    raise
        except (OSError, http.client.HTTPException, json.JSONDecodeError):
            if attempt == 3:
                raise
        time.sleep(delay)


def _number(value, *, positive=False):
    if type(value) not in (str, float, int):
        raise ValueError("expected a numeric field")
    x = float(value)
    if not math.isfinite(x) or (positive and x <= 0):
        raise ValueError("invalid market value")
    return x


def _rate(value):
    x = _number(value)
    if abs(x) > 0.005:
        raise ValueError("funding exceeds hourly cap")
    return x


def _time(ms):
    if type(ms) is not int or ms < 0:
        raise ValueError("expected nonnegative integer epoch ms")
    return ms


def _array(data):
    if not isinstance(data, list):
        raise ValueError("expected array from /info")
    return data


def _record(rows, row):
    if rows.setdefault(row["t"], row) != row:
        raise ValueError(f"conflicting observations at {row['t']}")


def candles(coin: str, start: int, end: int, *, interval="4h") -> list[dict]:
    """Fully enclosed closed 1h or 4h bars from the exchange's rolling 5,000-bar history."""
    period = {"4h": BAR, "1h": HOUR}[interval]
    current = int(time.time() * 1000) // period * period
    stop = min(_time(end) // period * period, current)
    cursor = max((_time(start) + period - 1) // period * period, current - 4999 * period)
    rows = {}
    while cursor < stop:
        page = _array(_info({"type": "candleSnapshot", "req": {
            "coin": coin, "interval": interval, "startTime": cursor, "endTime": stop - 1}}))
        for raw in page:
            t = _time(raw["t"])
            if (raw["s"] != coin or raw["i"] != interval or t % period
                    or _time(raw["T"]) != t + period - 1):
                raise ValueError(f"invalid {coin} candle identity or interval")
            if not start <= t < stop:
                continue
            row = {k: _number(raw[k], positive=k != "v") for k in "ohlcv"}
            if (row["v"] < 0 or row["l"] > min(row["o"], row["c"])
                    or row["h"] < max(row["o"], row["c"])):
                raise ValueError(f"invalid {coin} candle at {t}")
            _record(rows, dict(row, t=t))
        if len(page) < 500:
            break
        last = max(r["t"] for r in page)
        if last < cursor:
            raise ValueError("candle pagination stalled")
        cursor = last + period
    return [rows[t] for t in sorted(rows)]


def funding(coin: str, start: int, end: int) -> list[dict]:
    """Published hourly rates normalized to scheduled hour, positive means longs pay."""
    if _time(start) >= _time(end):
        return []
    # Boundaries on the wire are inclusive, timestamps often lag the hour.
    cursor = max(0, start - HOUR // 2)
    stop = min(end - 1 + HOUR // 2, int(time.time() * 1000))
    rows = {}
    while cursor <= stop:
        page = _array(_info({"type": "fundingHistory", "coin": coin,
                            "startTime": cursor, "endTime": stop}))
        for raw in page:
            if raw["coin"] != coin:
                raise ValueError("unexpected funding instrument")
            t = (_time(raw["time"]) + HOUR // 2) // HOUR * HOUR
            if start <= t < end:
                _record(rows, {"t": t, "rate": _rate(raw["fundingRate"])})
        if len(page) < 500:
            break
        last = max(r["time"] for r in page)
        if last < cursor:
            raise ValueError("funding pagination stalled")
        cursor = last + 1
    return [rows[t] for t in sorted(rows)]


def _side(levels, *, bids):
    side = [[_number(level[k], positive=True) for k in ("px", "sz")]
            for level in _array(levels)]
    sign = -1 if bids else 1
    if not side or any(sign * (b[0] - a[0]) <= 0 for a, b in zip(side, side[1:])):
        raise ValueError("empty or unordered order book")
    return side


def snapshots(coins) -> dict[str, dict]:
    """Public asset contexts paired with exchange-timestamped L2 snapshots."""
    started = time.monotonic()
    meta, contexts = _array(_info({"type": "metaAndAssetCtxs"}))
    pairs = list(zip(_array(meta["universe"]), _array(contexts), strict=True))
    result = {}
    for coin in dict.fromkeys(coins):
        matches = [(m, c) for m, c in pairs if m["name"] == coin and not m.get("isDelisted")]
        if len(matches) != 1:
            raise ValueError(f"missing or ambiguous perpetual {coin}")
        asset, ctx = matches[0]
        decimals = asset["szDecimals"]
        oi = _number(ctx["openInterest"])
        volume = _number(ctx["dayNtlVlm"])
        if type(decimals) is not int or not 0 <= decimals <= 6 or min(oi, volume) < 0:
            raise ValueError(f"invalid {coin} context")
        book = _info({"type": "l2Book", "coin": coin})
        buy, sell = _array(book["levels"])
        bids, asks = _side(buy, bids=True), _side(sell, bids=False)
        if book["coin"] != coin or bids[0][0] >= asks[0][0]:
            raise ValueError(f"mismatched or crossed {coin} book")
        result[coin] = dict(t=_time(book["time"]), mark=_number(ctx["markPx"], positive=True),
                            oracle=_number(ctx["oraclePx"], positive=True), oi=oi,
                            funding=_rate(ctx["funding"]), volume=volume, decimals=decimals,
                            bids=bids, asks=asks)
    # Contexts lack an exchange timestamp. A fresh book alone cannot expose
    # stale context data after throttling or a long retry.
    if time.monotonic() - started > 15:
        raise TimeoutError("market collection took over 15s, retry all contexts and books")
    return result
