"""Estimate the cost of closing the paper account at a validated pair of quotes.

The caller owns quote freshness, account provenance and the UTC boundary.
This calculation neither updates the paper peak nor makes trading decisions.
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
from decimal import Context, Decimal as D, localcontext
from math import isfinite
import re


LOTS = {'BTC': D('0.00001'), 'ETH': D('0.0001')}
SLIP = D('0.0001')
FEE = D('0.00045')
QUOTE = re.compile(r'[0-9]{1,20}(?:\.[0-9]{1,12})?')


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def amount(x):
    require(type(x) in (int, float), 'expected numeric account field')
    v = D(str(x))
    require(v.is_finite(), 'nonfinite account field')
    return v


def quote(row):
    require(type(row) is list and len(row) == 4 and
            all(type(x) is str and QUOTE.fullmatch(x) for x in row), 'invalid quote fields')
    bid, bids, ask, asks = map(D, row)
    require(0 < bid < ask and min(bids, asks) > 0, 'invalid market or displayed size')
    return bid, bids, ask, asks


def position(p, lot):
    require(type(p) is dict, 'invalid position')
    raw, entry = amount(p.get('qty')), amount(p.get('entry'))
    require((entry > 0 if raw else entry == 0), 'inconsistent position entry')
    q = raw.quantize(lot)
    # Paper quantities are sums of signed float fills. Never erase a nonzero residual.
    require(abs(raw - q) <= D('1e-12') and bool(q) == bool(raw), 'invalid position lot')
    return q, entry


def finite(x):
    value = float(x)
    require(isfinite(value), 'estimate outside the supported range')
    return value


def evaluate(account, books):
    """Return midpoint risk and a simultaneous top-of-book exit estimate in USD.

    Midpoint alerts use the paper account's recorded peak and day opening balance.
    A single insufficient best level withholds the entire exit estimate. Funding
    already in cash is retained. No additional settlement is assumed.
    """
    require(type(account) is dict and type(account.get('pos')) is dict and
            type(books) is dict and books.keys() == account['pos'].keys() == LOTS.keys(),
            'expected the BTC and ETH paper portfolio')
    require(type(account.get('daily_stop')) is bool and 'halt' in account and
            (account['halt'] is None or
             type(account['halt']) is str and account['halt'].strip()), 'invalid stop state')
    try:
        with localcontext(Context(prec=80)):
            return _evaluate(account, books)
    except ArithmeticError as exc:
        raise ValueError('account arithmetic failed') from exc


def _evaluate(account, books):
    peak, opening = amount(account.get('peak')), amount(account.get('day_open'))
    require(min(peak, opening) > 0, 'invalid account reference')
    equity = amount(account.get('cash'))
    cost = D(0)
    exposure, thin, alerts = {}, [], []
    for coin, lot in LOTS.items():
        q, entry = position(account['pos'][coin], lot)
        bid, bids, ask, asks = quote(books[coin])
        mid = (bid + ask) / 2
        equity += q * (mid - entry)
        exposure[coin] = abs(q) * mid
        if not q:
            continue
        price, size = (bid * (1 - SLIP), bids) if q > 0 else (ask * (1 + SLIP), asks)
        if size < abs(q):
            thin.append(coin)
        cost += q * (mid - price) + abs(q) * price * FEE

    gross = sum(exposure.values())
    if account['halt']:
        alerts.append('Paper halt')
    if account['daily_stop']:
        alerts.append('Paper daily stop')
    if equity <= 0:
        alerts.append('Nonpositive equity')
    if equity <= opening * D('0.98'):
        alerts.append('Daily loss')
    if equity <= peak * D('0.92'):
        alerts.append('Drawdown')
    if gross > 4600:
        alerts.append('Gross exposure')
    if gross > max(0, equity) * D('0.50'):
        alerts.append('Leverage')
    for coin, value in exposure.items():
        if value > max(0, equity) * D('0.25'):
            alerts.append(coin + ' exposure')
    return dict(equity=finite(equity), gross=finite(gross),
                drawdown=finite(max(0, 1 - equity / peak)), day_return=finite(equity / opening - 1),
                exit_equity=None if thin else finite(equity - cost),
                cost=None if thin else finite(cost), thin=thin, alerts=alerts)
