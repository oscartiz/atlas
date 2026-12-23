"""Independent decimal reconstruction of a perpetual basket's cash flows."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal as D, DecimalException, localcontext
from math import isfinite

HOUR = 3_600_000
INITIAL = D(10_000)
USD_TOL = D("1e-6")
RATIO_TOL = USD_TOL / INITIAL


def _number(value):
    if isinstance(value, bool):
        raise ValueError("boolean in numeric field")
    x = D(str(value))
    if not x.is_finite():
        raise ValueError("non-finite input")
    return x


def _price(value):
    x = _number(value)
    if x <= 0:
        raise ValueError("nonpositive price")
    return x


def _match(row, key, expected, label, tolerance=USD_TOL):
    error = abs(_number(row[key]) - expected)
    if error > tolerance:
        raise ValueError(f"{label} {key} mismatch by {error}")
    return error


def _quantity(value, lot, label):
    raw = _number(value)
    qty = raw.quantize(lot)
    if not qty or abs(raw - qty) > min(D("1e-9"), lot * D("1e-6")):
        raise ValueError(f"{label} invalid lot size")
    return qty


def verify(trace, summary, decimals, stress=1):
    """Reconcile signed fills, hourly inventory, valuations and episode P&L.

    Reference prices, funding proxies and rates are inputs. This cannot assess
    their market provenance or whether a particular order could have filled.
    All positions must close before the trace ends.
    """
    if not isinstance(decimals, dict) or not decimals or any(
        not isinstance(c, str) or not c or type(d) is not int or not 0 <= d <= 18
        for c, d in decimals.items()
    ):
        raise ValueError("invalid precision map")
    try:
        with localcontext() as ctx:
            ctx.prec = 48
            lots = {c: D(1).scaleb(-d) for c, d in decimals.items()}
            return _replay(trace, summary, lots, _number(stress))
    except (KeyError, TypeError, DecimalException, OverflowError) as exc:
        raise ValueError(f"invalid basket accounting input ({type(exc).__name__})") from exc


def _replay(trace, summary, lots, stress):
    impact, taker = D(".001") * stress, D(".00045") * stress
    if impact < 0 or impact >= 1:
        raise ValueError("invalid cost multiplier")
    positions = dict.fromkeys(lots, D(0))
    due = {}
    proceeds = fees = slippage = funding = D(0)
    peak, worst, max_error = INITIAL, D(0), D(0)
    previous = -1
    fills = settlements = episodes = 0

    for i, row in enumerate(trace):
        t, kind = row["t"], row["kind"]
        label = f"event {i} ({kind})"
        if type(t) is not int or t < 0 or t < previous:
            raise ValueError(f"{label} invalid timestamp")
        previous = t
        if kind in ("signal", "control"):
            continue
        # Every instrument held into an hour settles before any new order.
        if due:
            deadline = min(due.values())
            if t > deadline or (t == deadline and kind == "fill"):
                raise ValueError(f"{label} missing settlement at {deadline}")

        if kind == "mark":
            prices = row["prices"]
            if not isinstance(prices, dict) or prices.keys() != lots.keys():
                raise ValueError(f"{label} invalid mark universe")
            values = [positions[c] * _price(prices[c]) for c in lots]
            equity = INITIAL + proceeds + sum(values, D(0)) - fees + funding
            peak = max(peak, equity)
            drawdown = 1 - equity / peak
            worst = max(worst, drawdown)
            max_error = max(max_error, _match(row, "equity", equity, label))
            _match(row, "gross", sum(map(abs, values), D(0)), label)
            _match(row, "drawdown", drawdown, label, RATIO_TOL)
            continue

        if kind not in ("fill", "funding") or row["coin"] not in lots:
            raise ValueError(f"{label} invalid event or instrument")
        c = row["coin"]
        qty = _quantity(row["qty"], lots[c], label)
        old = positions[c]
        if kind == "funding":
            if due.get(c) != t or qty != old:
                raise ValueError(f"{label} invalid settlement time or inventory for {c}")
            rate = _number(row["rate"])
            if abs(rate) > D(".005"):
                raise ValueError(f"{label} excessive funding rate")
            payment = -old * _price(row["proxy"]) * rate
            _match(row, "usd", payment, label)
            funding += payment
            due[c] += HOUR
            settlements += 1
            continue

        ref = _price(row["ref"])
        px = ref * (1 + impact if qty > 0 else 1 - impact)
        fee = abs(qty * px) * taker
        slip = qty * (px - ref)
        _match(row, "px", px, label, USD_TOL / max(1, abs(qty)))
        _match(row, "fee", fee, label)
        _match(row, "slip", slip, label)
        if _number(row["px"]) <= 0 or min(_number(row["fee"]), _number(row["slip"])) < 0:
            raise ValueError(f"{label} invalid price or negative execution cost")
        # Trading cash plus current signed inventory reproduces futures P&L.
        # Adverse slippage is already in px and must not be charged again.
        proceeds -= qty * px
        fees += fee
        slippage += slip
        positions[c] = new = old + qty
        if old and old * new <= 0:
            episodes += 1
        if new:
            due.setdefault(c, (t // HOUR + 1) * HOUR)
        else:
            del due[c]
        fills += 1

    if due or any(positions.values()):
        raise ValueError("unclosed inventory")
    if type(summary["trades"]) is not int or summary["trades"] != episodes:
        raise ValueError("summary episode count mismatch")
    pnl = proceeds - fees + funding
    _match(summary, "net", pnl / INITIAL, "summary", RATIO_TOL)
    _match(summary, "fees", fees, "summary")
    _match(summary, "slippage", slippage, "summary")
    _match(summary, "funding", funding, "summary")
    _match(summary, "drawdown", worst, "summary", RATIO_TOL)
    if episodes:
        _match(summary, "expectancy", pnl / episodes, "summary")
    elif summary["expectancy"] is not None:
        raise ValueError("expectancy must be null without a completed episode")
    if not isfinite(float(pnl)):
        raise ValueError("net cash flow outside representable range")
    return dict(fills=fills, settlements=settlements, episodes=episodes,
                net_usd=float(pnl), max_mark_error_usd=float(max_error))
