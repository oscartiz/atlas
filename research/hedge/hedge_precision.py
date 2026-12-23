"""Exact spot inventory planning for the paired paper cost replay. No API access."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from decimal import Decimal as D, localcontext


def require(ok, message):
    if not ok:
        raise ValueError(message)


def ceil_div(num, den):
    return (num+den-1)//den


def gross_buy(quantity, fee, size_dp, wei_dp):
    """Fund a matched short after an assumed buy fee in the received asset.

    Compute in integer token units. Withholding rounds up to one wei. Quarantine
    any spare balance instead of lending it to the next order or assuming a sale.
    """
    require(type(size_dp) is type(wei_dp) is int and 0<=size_dp<=8 and size_dp<=wei_dp<=18,
            'invalid token precision')
    require(type(quantity) is D and quantity.is_finite() and quantity>0 and
            type(fee) is D and fee.is_finite() and 0<=fee<1, 'invalid quantity or fee')
    num,den=quantity.as_integer_ratio()
    lots,rem=divmod(num*10**size_dp,den)
    require(rem==0,'off-lot amount')
    rate,scale=fee.as_integer_ratio()
    step=10**(wei_dp-size_dp)
    # floor(gross_wei * (1-fee)) >= required_wei iff the unrounded
    # product reaches the same integer. This gives the minimum gross lot count.
    gross=ceil_div(lots*scale,scale-rate)*step
    charge=ceil_div(gross*rate,scale)
    extra=gross-charge-lots*step
    require(0<=extra<step,'unexpected residual')
    with localcontext() as ctx:
        ctx.prec=max(48,len(str(gross))+wei_dp)
        return tuple(D(v).scaleb(-wei_dp) for v in (gross,charge,extra))


def split_sale(held, requested, minimum, maximum):
    """Find the smallest feasible reduction in integer lots, with no tiny last ticket."""
    require(all(type(v) is int for v in (held,requested,minimum,maximum))
            and 0<requested<=held and 1<=minimum<=maximum, 'invalid sale bounds')
    count=ceil_div(requested,maximum)
    total=max(requested,count*minimum)
    if 0<held-total<minimum:
        total=held
        count=ceil_div(held,maximum)
    if total>held or count*minimum>total:
        return ()
    base,extra=divmod(total,count)
    return (base+1,)*extra+(base,)*(count-extra)
