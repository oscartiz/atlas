"""Independent, strategy-agnostic paper risk and double-entry P&L primitives."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from dataclasses import asdict, dataclass
from math import copysign, floor, isfinite

from history import COINS, DAY

INITIAL = 10_000.0
FEE = .00045
SLIP = .00010  # additional to walking the book


@dataclass(frozen=True)
class Policy:
    max_gross: float = 4600
    max_leverage: float = .50
    max_symbol: float = .25
    max_order: float = 2400
    max_day_loss: float = .02
    max_drawdown: float = .08
    max_spread_bps: float = 5
    max_impact_bps: float = 12
    max_age_ms: int = 30_000
    min_order: float = 12


LIMITS = Policy()


def account():
    return dict(cash=INITIAL, peak=INITIAL, day=None, day_open=INITIAL, halt=None,
                daily_stop=False, fees=0., funding=0., slippage=0., realized=0.,
                pos={c: dict(qty=0., entry=0.) for c in COINS})


def portfolio(a, marks):
    equity, gross = a['cash'], 0.
    for c, p in a['pos'].items():
        if not isfinite(marks[c]) or marks[c] <= 0:
            raise ValueError("invalid mark")
        equity += p['qty'] * (marks[c] - p['entry'])
        gross += abs(p['qty'] * marks[c])
    if not all(map(isfinite, [equity, gross, a['peak'], a['day_open']])):
        raise ValueError("invalid portfolio")
    return dict(equity=equity, gross=gross, leverage=gross/equity if equity>0 else None,
                drawdown=max(0., 1-equity/a['peak']), day_return=equity/a['day_open']-1)


def monitor(a, t, marks):
    m = portfolio(a, marks)
    day = t // DAY
    if a['day'] != day:
        if a['day'] is not None and a['day'] > day:
            raise ValueError('non-monotone clock')
        a.update(day=day, day_open=max(.01, a.get('last_equity', INITIAL)), daily_stop=False)
    a['last_equity'] = m['equity']
    a['peak'] = max(a['peak'], m['equity'])
    if m['drawdown'] >= LIMITS.max_drawdown:
        a['halt'] = a['halt'] or 'drawdown circuit breaker'
    if m['equity'] <= a['day_open'] * (1-LIMITS.max_day_loss):
        a['daily_stop'] = True
    return a['halt'] or ('daily loss limit' if a['daily_stop'] else None)


def settle(a, c, rate, oracle):
    if not isfinite(rate) or abs(rate) > .005001 or not isfinite(oracle) or oracle <= 0:
        raise ValueError('invalid funding')
    usd = -a['pos'][c]['qty'] * oracle * rate
    a['funding'] += usd
    a['cash'] += usd
    return usd


def post_fill(a, c, qty, px, reference, fee_rate=FEE):
    if not all(map(isfinite, (qty, px, reference, fee_rate))) or min(px,reference)<=0 or not qty or fee_rate<0:
        raise ValueError("invalid fill")
    p = a['pos'][c]
    old, entry = p['qty'], p['entry']
    new = old + qty
    if abs(new) < 1e-11:
        new = 0.
    closed = min(abs(old), abs(qty)) if old * qty < 0 else 0.
    realized = copysign(closed, old) * (px - entry)
    if not new:
        entry = 0.
    elif new * old <= 0:
        entry = px
    elif qty * old > 0:
        entry = (abs(old) * entry + abs(qty) * px) / abs(new)
    fee = abs(qty * px) * fee_rate
    slippage = qty * (px - reference)
    p.update(qty=new, entry=entry)
    a['cash'] += realized - fee
    a['realized'] += realized
    a['fees'] += fee
    a['slippage'] += slippage  # already in fill price
    return dict(coin=c, qty=qty, px=px, fee=fee, slippage=slippage, realized=realized)


def clip(a, marks, c, want, decimals, blocked=False):
    """Bound desired USD target by available equity, gross, per-name, and order limits.
    A reversal must first flatten. Always allow reductions, even under a stop.
    """
    m = portfolio(a, marks)
    price = marks[c]
    old_qty = a['pos'][c]['qty']
    usd = old_qty * price
    if not isfinite(want):
        raise ValueError('invalid instruction')
    if blocked or a['halt'] or a['daily_stop'] or usd * want < 0:
        want = 0.
    base = max(0., m['equity'] * .995)
    budget = min(LIMITS.max_gross, LIMITS.max_leverage*base) - max(0., m['gross'] - abs(usd))
    cap = max(0., min(budget, base*LIMITS.max_symbol))
    target = copysign(min(abs(want), cap), want)
    delta = target - usd
    reducing = delta * usd < 0
    if target and abs(usd) <= cap and abs(delta) < max(LIMITS.min_order, .025*base):
        return 0.
    if not reducing and abs(delta) < LIMITS.min_order:
        return 0.
    if not target and abs(delta) <= LIMITS.max_order * .995:
        return -old_qty
    units = min(abs(delta), LIMITS.max_order*.995) / price
    scale = 10**decimals
    units = floor(units * scale) / scale
    if not reducing and units * price < LIMITS.min_order:
        return 0.
    return copysign(units, delta)


def check_book(s, t):
    if not -2000 <= t - s['t'] <= LIMITS.max_age_ms:
        raise ValueError('stale or future book')
    bid, ask = s['bids'][0][0], s['asks'][0][0]
    mid = (bid + ask) / 2
    if not 0 < bid < ask or not isfinite(mid) or abs(mid/s['mark']-1) > .01:
        raise ValueError('unreliable book or mark divergence')
    return mid, 1e4*(ask-bid)/mid


def sweep(s, t, qty):
    """Bounded IOC fills. Unfilled remainder is canceled, never assumed filled."""
    mid, _ = check_book(s, t)
    side = 1 if qty > 0 else -1
    levels = s['asks'] if qty > 0 else s['bids']
    total = cost = 0.
    for px, size in levels:
        if not isfinite(px) or not isfinite(size) or min(px,size)<=0:
            raise ValueError("invalid depth")
        px *= 1+side*SLIP
        if side*(px/mid-1)*10000 > LIMITS.max_impact_bps:
            break
        take = min(abs(qty)-total, size, max(0., LIMITS.max_order-cost)/px)
        total += take
        cost += take * px
        if total >= abs(qty)-1e-12:
            break
    if total <= 0:
        return None
    scale = 10**s['decimals']
    units = floor(total * scale + 1e-8)/scale
    return (side*units, cost/total, mid) if units else None


def verify_fill(a, marks, c, fill, blocked):
    qty, px, _ = fill
    old = a['pos'][c]['qty']
    if abs(qty * px) > LIMITS.max_order + 1e-6:
        raise ValueError('order limit')
    if old * qty < 0 and abs(qty) <= abs(old)+1e-11:
        return
    if blocked or a['halt'] or a['daily_stop'] or old*qty < 0:
        raise ValueError('reduce only')
    m = portfolio(a, marks)
    equity = m['equity'] - abs(qty*px)*FEE + qty*(marks[c]-px)
    gross = m['gross'] + abs(qty * marks[c])
    if (abs((old+qty)*marks[c]) > LIMITS.max_symbol * equity
            or gross > min(LIMITS.max_gross, LIMITS.max_leverage * equity)):
        raise ValueError('post-fill exposure limit')
