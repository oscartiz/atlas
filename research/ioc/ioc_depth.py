"""Price and displayed depth checks for BTC/ETH testnet IOC orders. No network or wallet."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR, ROUND_DOWN
import re


DIGITS = {"BTC": 5, "ETH": 4}
PRICE_BAND = D("0.001")
SPREAD = D("1.002")
ENTRY_BOOK_MS = 2000
MIN_SEND_MS = 500


def entry_deadline(now, book_ms, valid_until):
    """Apply both clocks. A future-dated quote cannot extend its own lifetime."""
    return min(now + ENTRY_BOOK_MS, book_ms + ENTRY_BOOK_MS, valid_until)


class GuardError(ValueError):
    """A request failed a gateway precondition."""


def require(ok, message):
    if not ok:
        raise GuardError(message)


def instruments(meta):
    """The wire id is an index into this exact, unfiltered default perp universe."""
    universe = meta.get("universe") if type(meta) is dict else None
    require(type(universe) is list and 0 < len(universe) <= 10000, "invalid perp universe")
    selected = {}
    names = set()
    for i, item in enumerate(universe):
        require(type(item) is dict, "invalid contract")
        coin, digits = item.get("name"), item.get("szDecimals")
        require(type(coin) is str and coin and coin not in names and
                type(digits) is int and 0 <= digits <= 6, "ambiguous contract metadata")
        names.add(coin)
        if coin in DIGITS:
            require(digits == DIGITS[coin] and item.get("isDelisted",False) is False,
                    "unsupported testnet contract")
            selected[coin] = {"asset": i, "digits": digits}
    require(selected.keys() == DIGITS.keys(), "missing BTC or ETH contract")
    return selected


def _number(raw):
    require(type(raw) is str and re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,10})?", raw),
            "invalid book decimal")
    price = D(raw)
    require(price > 0, "nonpositive book level")
    return price


def _tick(px, digits):
    # Any integer is legal. Otherwise apply both decimal-place and significant-figure limits.
    return D(1).scaleb(min(0, max(px.adjusted()-4, digits-6)))


def prices(book, coin, digits):
    require(coin in DIGITS and type(digits) is int and digits == DIGITS[coin],
            "unsupported testnet precision")
    require(type(book) is dict and book.get("coin") == coin
            and type(book.get("time")) is int and book["time"] > 0, "wrong book")
    levels = book.get("levels")
    require(type(levels) is list and len(levels)==2, "missing book side")
    out = []
    for side, rows in enumerate(levels):
        require(type(rows) is list and 0 < len(rows) <= 20, "invalid book depth")
        parsed = []
        for item in rows:
            require(type(item) is dict and type(item.get("n")) is int and item["n"] > 0,
                    "invalid order count")
            px, sz = _number(item.get("px")), _number(item.get("sz"))
            require(px % _tick(px, digits) == 0 and sz % D(1).scaleb(-digits) == 0,
                    "invalid price tick or book lot")
            if parsed:
                last = parsed[-1][0]
                require(px > last if side else px < last, "duplicate or unordered price level")
            parsed.append((px, sz))
        out.append(parsed)
    require(out[0][0][0] < out[1][0][0], "invalid or crossed spread")
    return out


def size(ask, equity, fraction, digits):
    budget = min(D(18), equity*D(".05"), equity*abs(fraction))
    lots = (budget*D(".99")/ask).quantize(D(1).scaleb(-digits), rounding=ROUND_DOWN)
    require(lots*ask >= D("10.10"), "insufficient testnet budget")
    return lots.copy_sign(fraction)


def bound(touch, buy, digits):
    worst = touch * (1+PRICE_BAND if buy else 1-PRICE_BAND)
    limit = worst.quantize(_tick(worst, digits), rounding=ROUND_FLOOR if buy else ROUND_CEILING)
    require(limit >= touch if buy else limit <= touch, "unmarketable price")
    return limit


def walk(levels, qty, limit):
    """Sweep just the displayed quantity inside the submitted price, allowing partial coverage."""
    left = abs(qty)
    value = available = D(0)
    used = 0
    for px, sz in levels[int(qty > 0)]:
        if (px-limit)*qty > 0:
            break
        available += sz
        if left:
            take = min(sz, left)
            value += take*px
            left -= take
            used += 1
    return dict(limit=str(limit), available=str(available), covered=str(abs(qty)-left),
                notional=str(value), levels=used, full=left==0)


def quote(book, coin, digits, qty):
    levels = prices(book, coin, digits)
    require(isinstance(qty, D) and qty.is_finite() and 0 < abs(qty) <= 1 and
            qty == qty.quantize(D(1).scaleb(-digits)), "invalid quantity or lot size")
    bid, ask = (s[0][0] for s in levels)
    legs = [walk(levels,q,bound(ask if q>0 else bid,q>0,digits)) for q in (qty,-qty)]
    return dict(bid=str(bid), ask=str(ask), book_ms=book["time"], price=legs[0]["limit"],
                within_spread=ask<=bid*SPREAD, requested=legs[0], reverse=legs[1])


def vetted(book, coin, digits, qty, opening):
    estimate = quote(book, coin, digits, qty)
    require(estimate["within_spread"], "invalid or wide spread")
    if opening:
        require(estimate["requested"]["full"], "insufficient entry depth")
        require(estimate["reverse"]["full"], "insufficient exit depth")
    return estimate
