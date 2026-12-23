"""One-use authorization for the official testnet SDK's outbound HTTP request.

The info client keeps its own session. This module never signs or stores a
signature. The callback is invoked after serialization, before handing off to
the SDK's original HTTP session. Permission is consumed even on a timeout.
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
from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace
import json

from ioc_depth import GuardError, require


def action(plan, cancel):
    """Derive the one permissible serialized action from the durable order."""
    asset, cid = plan['instrument']['asset'], plan['cloid']
    if cancel:
        return dict(type='cancelByCloid', cancels=[dict(asset=asset, cloid=cid)])
    qty = Decimal(plan['qty'])
    order = dict(a=asset, b=qty > 0, p=format(Decimal(plan['price']).normalize(), 'f'),
                 s=format(abs(qty).normalize(), 'f'), r=plan['reduce_only'],
                 t=dict(limit=dict(tif='Ioc')), c=cid)
    return dict(type='order', orders=[order], grouping='na')


def _encode(value):
    # Booleans, strings and integers must stay distinct, even for asset zero.
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(',', ':'))


class Session:
    def __init__(self, original, endpoint):
        self.original = original
        self.endpoint = endpoint
        self._permit = None

    @contextmanager
    def authorize(self, expected, expiry, before_send):
        require(self._permit is None, 'overlapping testnet authorization')
        attempt = SimpleNamespace(used=False, denied=False, stage='request')
        self._permit = (attempt, _encode(expected), expiry, before_send)
        try:
            yield attempt
        finally:
            self._permit = None

    def post(self, url, *, json, timeout):
        require(self._permit is not None, 'unsolicited testnet request')
        attempt, expected, expiry, before_send = self._permit
        require(not attempt.used, 'duplicate testnet request')
        attempt.used = True
        try:
            require(url == self.endpoint and timeout == 6 and type(json) is dict
                    and set(json) == {'action','nonce','signature','vaultAddress','expiresAfter'}
                    and json['vaultAddress'] is None and type(json['nonce']) is int
                    and type(json['expiresAfter']) is int and json['expiresAfter'] == expiry
                    and _encode(json['action']) == expected, 'testnet request changed')
            # Detach from the SDK's mutable action before running controller checks.
            request = dict(json, action=deepcopy(json['action']))
            attempt.stage = 'reservation'
            before_send(request['nonce'], attempt)
        except Exception:
            attempt.denied = True
            raise GuardError('testnet transport veto') from None
        # Any exception from here on is an uncertain outcome, even if it has
        # the same exception type as a local veto.
        return self.original.post(url, json=request, timeout=timeout)

    def close(self):
        self.original.close()

