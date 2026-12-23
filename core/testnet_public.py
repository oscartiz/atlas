"""Unauthenticated default-perp metadata and books. No other requests, keys or redirects."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import closing
import http.client
import json
import time

import ioc_depth


HOST = "api.hyperliquid-testnet.xyz"
URL = "https://" + HOST
MAX_BYTES = 4_000_000


def _now():
    return time.time_ns() // 1_000_000


def _unique(pairs):
    row = dict(pairs)
    ioc_depth.require(len(row) == len(pairs), "duplicate response field")
    return row


def read(coin=None):
    ioc_depth.require(coin is None or coin in ioc_depth.DIGITS, "unsupported public book")
    body = {"type":"meta"} if coin is None else {"type":"l2Book", "coin":coin}
    sent = _now()
    with closing(http.client.HTTPSConnection(HOST, timeout=6)) as conn:
        conn.request("POST", "/info", json.dumps(body), {"Content-Type":"application/json"})
        with conn.getresponse() as response:
            ioc_depth.require(response.status == 200, f"public testnet HTTP {response.status}")
            payload = response.read(MAX_BYTES+1)
            ioc_depth.require(len(payload) <= MAX_BYTES, "oversized testnet response")
    arrived = _now()
    data = json.loads(payload, object_pairs_hook=_unique)
    ioc_depth.require(0 <= arrived-sent <= 10000, "delayed public testnet response")
    if coin is None:
        ioc_depth.instruments(data)
    else:
        ioc_depth.prices(data,coin,ioc_depth.DIGITS[coin])
    return dict(sent=sent, arrived=arrived, response=data)
