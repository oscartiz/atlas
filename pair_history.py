"""Public HYPE spot and perpetual data. Only coverage is shown during collection."""
from history import EVIDENCE, ROOT, HOUR, DAY, BAR, save, load, digest, require_grid
import market

ORIGIN = 1735689600000  # 2025-01-01 00 UTC
CUTOFF = 1751328000000  # 2025-07-01 00 UTC
END = 1797724800000     # 2026-12-20 00 UTC
WARM = (CUTOFF-ORIGIN)//DAY
PERP = 'HYPE'
SPOT = '@107'
DECIMALS = 2
DATA = EVIDENCE/'pair-history.json.gz'


def collect():
    if DATA.exists():
        raise ValueError('pair data already locked')
    cache = ROOT.parents[1]/'work'/'pair-sources'
    settled = {}
    for t in range(ORIGIN,END,480*HOUR):
        stop = min(END,t+480*HOUR)
        path = cache / f'{t}-{stop}.gz'
        if not path.exists():
            save(path,market.funding(PERP,t+HOUR,stop+HOUR))
        for e in load(path):
            h = e['t']
            if h in settled or h%HOUR or not t<h<=stop:
                raise ValueError('duplicate or misaligned settlement')
            settled[h] = e['rate']
    print('Settlement count',len(settled),'unpublished',
          sorted(set(range(ORIGIN+HOUR,END+HOUR,HOUR))-set(settled))[:50],flush=True)
    data = {}
    for asset in (PERP,SPOT):
        data[asset] = market.candles(asset,ORIGIN,END)
        require_grid(data[asset],ORIGIN,END,BAR,asset)
    rows = [dict(t=row['t'],spot=data[SPOT][i],perp=row,
        rates=[settled.get(row['t']+k*HOUR) for k in (1,2,3,4)])
        for i,row in enumerate(data[PERP])]
    save(DATA,rows)
    print('Closed paired bars',len(rows),'sha256',digest(rows))


def check(rows):
    require_grid(rows,ORIGIN,END,BAR,'paired')
    for r in rows:
        if r['t']!=r['spot']['t'] or r['t']!=r['perp']['t'] or len(r['rates'])!=4:
            raise ValueError('misaligned pair')
        for leg in ('spot','perp'):
            b = r[leg]
            if not 0<b['l']<=min(b['c'],b['o'])<=max(b['c'],b['o'])<=b['h'] or b['v']<0:
                raise ValueError('invalid leg')
        for rate in r['rates']:
            if rate is not None and not -.005<=rate<=.005:
                raise ValueError('bad rate')


if __name__=='__main__':
    collect()
