"""Local testnet risk policy. No user keys or exchange configuration changes."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal as D
import re

from ioc_depth import GuardError, DIGITS, MIN_SEND_MS, entry_deadline

MAX_AGE_MS = 5000
MAX_PRICE_GAP = D('.02')


class MarginError(GuardError):
    """Fixed local descriptions safe to store without exchange error details."""


def require(ok, reason):
    if not ok:
        raise MarginError(reason)


def _positive(value):
    require(type(value) is str and re.fullmatch(r'[0-9]{1,16}(?:\.[0-9]{1,16})?', value),
            'malformed margin amount')
    result = D(value)
    require(result > 0, 'zero margin amount')
    return result


def _leverage(data):
    return (type(data) is dict and data.get('type') == 'cross' and
            type(data.get('value')) is int and data['value'] == 1 and
            data.get('rawUsd') is None)


def active(info, owner, coin, clock):
    """Request this asset once. The response has no server timestamp."""
    start = clock()
    try:
        raw = info.post('/info', dict(type='activeAssetData', user=owner, coin=coin))
    except Exception:
        raise MarginError('asset margin unavailable') from None
    end = clock()
    require(type(raw) is dict and 0 <= end-start <= MAX_AGE_MS-MIN_SEND_MS,
            'missing or delayed asset margin')
    keys = ('user','coin','leverage','markPx','maxTradeSzs','availableToTrade')
    return dict(start=start, received=end, data={k:raw.get(k) for k in keys})


def entry(snapshot, owner, coin, qty, ask, limit, now):
    require(type(snapshot) is dict and type(snapshot.get('data')) is dict and
            type(snapshot.get('start')) is int and type(snapshot.get('received')) is int and
            0 < snapshot['start'] <= snapshot['received'] <= now and
            now-snapshot['start'] <= MAX_AGE_MS-MIN_SEND_MS, 'asset margin expired')
    data = snapshot['data']
    require(type(data.get('user')) is str and data['user'].lower()==owner.lower() and
            data.get('coin') == coin and coin in DIGITS, 'wrong margin owner or asset')
    require(_leverage(data.get('leverage')), 'require 1x cross margin')
    mark = _positive(data.get('markPx'))
    require(abs(limit-mark) <= MAX_PRICE_GAP*mark, 'divergent testnet mark')
    exposure = max(mark, ask, limit)*abs(qty)
    for name, need in [('maxTradeSzs', abs(qty)), ('availableToTrade', exposure)]:
        values = data.get(name)
        require(type(values) is list and len(values)==2 and min(map(_positive,values)) >= need,
                'insufficient testnet capacity')
    return exposure


def window(timing,snapshot,book_ms,approval,now,elapsed):
    """Bound entry by each UTC deadline and the corresponding elapsed time budget."""
    keys=('start','received','margin_ns','quote_ns','reserved_ns')
    require(type(timing) is dict and all(type(timing.get(k)) is int for k in keys),
            'missing entry clock evidence')
    start,received,margin_ns,quote_ns,reserved_ns=(timing[k] for k in keys)
    require(0<start<=snapshot['start']<=snapshot['received']<=received<=now and
            0<approval-start<=30_000 and type(elapsed) is int and
            0<=margin_ns<=quote_ns<=reserved_ns<=elapsed,'entry clock regressed')
    expiry=min(entry_deadline(received,book_ms,approval),snapshot['start']+MAX_AGE_MS)
    budget=min((approval-start)*1_000_000,
               margin_ns+MAX_AGE_MS*1_000_000,
               quote_ns+(expiry-received)*1_000_000)
    require(expiry-now>=MIN_SEND_MS and budget-elapsed>=MIN_SEND_MS*1_000_000,
            'entry quote deadline too close')
    return expiry


def capture(state, coin):
    """Retain only the held contract and gross exposure, even on a policy violation."""
    legs = state['assetPositions']
    if not legs:
        return None
    positions = [x['position'] for x in legs if x['position']['coin']==coin]
    if len(positions)!=1:
        return dict(invalid=True)
    position = positions[0]
    leverage = position.get('leverage')
    # Preserve malformed evidence as missing rather than logging unbounded extra fields.
    if type(leverage) is dict:
        leverage = {k:leverage[k] for k in ('type','value','rawUsd') if k in leverage}
    else:
        leverage = None
    sample = dict(coin=coin, legs=len(legs), size=str(position.get('szi')),
                  leverage=leverage, value=position.get('positionValue'),
                  gross=state['marginSummary'].get('totalNtlPos'))
    for k in ('size','value','gross'):
        if type(sample[k]) is not str:
            sample[k] = None
    if leverage is not None and (type(leverage.get('value')) is not int or
                                 type(leverage.get('type')) is not str or
                                 type(leverage.get('rawUsd')) not in (str,type(None))):
        sample['leverage'] = None
    return sample


def violation(sample, equity):
    if sample is None:
        return None
    if not _leverage(sample.get('leverage')):
        return 'testnet margin policy'
    try:
        value, gross = _positive(sample.get('value')), _positive(sample.get('gross'))
    except GuardError:
        return 'unverified marked exposure'
    if max(value,gross) > min(D(20),equity*D('.05')):
        return 'testnet exposure limit'
    if value != gross or sample.get('legs') != 1:
        return 'inconsistent marked exposure'
    return None


def lot(plan, quantity):
    digits = plan.get('instrument',{}).get('digits')
    require(type(digits) is int and digits == DIGITS.get(plan['coin']) and
            quantity.is_finite() and quantity == quantity.quantize(D(1).scaleb(-digits)),
            'off-lot order or execution')

