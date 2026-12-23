"""Independent Decimal replay of a long-spot, short-perpetual research trace."""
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
USD_TOL = D("0.000001")


def _number(value):
    if isinstance(value, bool):
        raise ValueError("boolean in numeric field")
    x = D(str(value))
    if not x.is_finite():
        raise ValueError("non-finite input")
    return x


def _match(row, key, expected, label, tolerance=USD_TOL):
    error = abs(_number(row[key]) - expected)
    if error > tolerance:
        raise ValueError(f"{label} {key} mismatch by {error}")
    return error


def _prices(row):
    spot, perp = _number(row["spot"]), _number(row["perp"])
    if min(spot, perp) <= 0:
        raise ValueError("nonpositive spot or perpetual price")
    return spot, perp


def verify(trace, summary, lot_decimals, stress=1):
    """Check fills, hourly accrual, every equity mark and aggregate results.

    The pair has one common lot size. Funding at an exact hour belongs to the
    position held into that hour. The last close must leave both legs flat.
    The trace supplies the reference prices and rates. This replay cannot
    prove the authenticity of those inputs or the quality of market liquidity.
    """
    if type(lot_decimals) is not int or not 0 <= lot_decimals <= 18:
        raise ValueError("invalid lot precision")
    try:
        with localcontext() as ctx:
            ctx.prec = 48
            return _replay(trace, summary, D(1).scaleb(-lot_decimals), _number(stress))
    except (KeyError, TypeError, DecimalException, OverflowError) as exc:
        raise ValueError(f"invalid pair accounting input ({type(exc).__name__})") from exc


def _replay(trace, summary, lot, stress):
    if stress < 0 or stress * D(".0004") >= 1:
        raise ValueError("invalid cost multiplier")
    spot_cash = perp_cash = fees = slippage = funding = qty = D(0)
    peak, drawdown, worst_error = INITIAL, D(0), D(0)
    previous, due = -1, None
    fills = settlements = trades = 0

    for i, row in enumerate(trace):
        t, kind = row["t"], row["kind"]
        label = f"event {i} ({kind})"
        if type(t) is not int or t < 0 or t < previous:
            raise ValueError(f"{label} timestamp out of order")
        previous = t
        if kind in ("decision", "risk"):
            continue
        if due is not None and (t > due or (t == due and kind == "fill")):
            raise ValueError(f"{label} missing settlement at {due}")

        if kind == "fill":
            spot, perp = _prices(row)
            raw = _number(row["dq"])
            delta = raw.quantize(lot)
            if not delta or abs(delta - raw) > min(D("1e-9"), lot * D("1e-6")):
                raise ValueError(f"{label} invalid lot size")
            if qty + delta < 0:
                raise ValueError(f"{label} would short spot")

            sign = 1 if delta > 0 else -1
            spot_px = spot * (1 + sign * D(".0004") * stress)
            perp_px = perp * (1 - sign * D(".0002") * stress)
            spot_fee = abs(delta * spot_px) * D(".0007") * stress
            perp_fee = abs(delta * perp_px) * D(".00045") * stress
            slip = delta * ((spot_px - spot) + (perp - perp_px))
            for key, value in (("spot_px", spot_px), ("perp_px", perp_px),
                               ("spot_fee", spot_fee), ("perp_fee", perp_fee), ("slip", slip)):
                _match(row, key, value, label)
                if _number(row[key]) < 0:
                    raise ValueError(f"{label} negative {key}")

            # Cash-flow identity for opposite quantities. Slippage is already
            # in the execution prices above, so it is tracked only for audit.
            spot_cash -= delta * spot_px
            perp_cash += delta * perp_px
            fees += spot_fee + perp_fee
            slippage += slip
            if not qty:
                due = (t // HOUR + 1) * HOUR
            qty += delta
            if not qty:
                trades += 1
                due = None
            fills += 1
        elif kind == "funding":
            if t != due:
                raise ValueError(f"{label} duplicate, unscheduled or flat settlement")
            oracle = _number(row["oracle"])
            if oracle <= 0:
                raise ValueError(f"{label} nonpositive oracle")
            credit = qty * oracle * _number(row["rate"])
            _match(row, "usd", credit, label)
            funding += credit
            settlements += 1
            due += HOUR
        elif kind == "mark":
            spot, perp = _prices(row)
            equity = INITIAL + spot_cash + perp_cash - fees + funding + qty * (spot - perp)
            worst_error = max(worst_error, _match(row, "equity", equity, label))
            peak = max(peak, equity)
            drawdown = max(drawdown, 1 - equity / peak)
        else:
            raise ValueError(f"{label} unknown event")

    if qty:
        raise ValueError("unclosed hedge")
    if type(summary["trades"]) is not int or summary["trades"] != trades:
        raise ValueError("summary episode count mismatch")
    pnl = spot_cash + perp_cash - fees + funding
    _match(summary, "net", pnl / INITIAL, "summary", USD_TOL / INITIAL)
    _match(summary, "fees", fees, "summary")
    _match(summary, "slippage", slippage, "summary")
    _match(summary, "funding", funding, "summary")
    _match(summary, "drawdown", drawdown, "summary", USD_TOL / INITIAL)
    if trades:
        _match(summary, "expectancy", pnl / trades, "summary")
    elif summary["expectancy"] is not None:
        raise ValueError("expectancy must be null without a completed episode")
    if not isfinite(float(pnl)):
        raise ValueError("net cash flow outside representable range")
    return dict(fills=fills, settlements=settlements, trades=trades,
                net_usd=float(pnl), max_mark_error_usd=float(worst_error))
