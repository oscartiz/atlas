"""Closed bars and settled funding. The initial evaluation corpus is frozen."""
import gzip
import hashlib
import json
import os
import time
from pathlib import Path

import market

HOUR = 3_600_000
BAR = 4 * HOUR
DAY = 24 * HOUR
COINS = ('BTC', 'ETH')
ROOT = Path(__file__).resolve().parent
EVIDENCE = ROOT / "evidence"
CORPUS = EVIDENCE / "history.json.gz"
LOCAL_STATE = ROOT.parents[1] / "work" / "atlas-state"
APP = Path.home() / 'Library' / 'Application Support' / 'AtlasPaper'
DEPLOYED = APP / 'source.txt'
STATE = APP / 'state' if (ROOT==APP/'app' or
        (DEPLOYED.is_file() and DEPLOYED.read_text()==str(ROOT))) else LOCAL_STATE


def now():
    return time.time_ns() // 1_000_000


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(obj):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f'.{os.getpid()}.tmp')
    tmp.write_bytes(data)
    os.replace(tmp, path)


def load(path=CORPUS):
    return json.loads(gzip.decompress(path.read_bytes()))


def save(path, obj):
    write(path, gzip.compress(canonical(obj).encode(), mtime=0))


def require_grid(rows, start, end, step, what):
    expected = list(range(start, end, step))
    observed = [r['t'] for r in rows]
    if observed != expected:
        missing = sorted(set(expected) - set(observed))
        raise ValueError(f"{what}: {len(observed)} / {len(expected)}, missing {missing[:8]}")


def download(coin, start, end, cache=None):
    """End exclusive for candles. Rates h=1...4 belong to the position held into close."""
    bars = market.candles(coin, start, end)
    require_grid(bars, start, end, BAR, coin + ' candles')
    # Limit a failed download's retry cost and keep independently auditable pages.
    rates = []
    for a in range(start, end, 480*HOUR):
        b = min(a+480*HOUR, end)
        path = cache / f'{coin}-{a}-{b}.gz' if cache else None
        if path and path.exists():
            part = load(path)
        else:
            part = market.funding(coin, a+HOUR, b+HOUR)
            if path:
                save(path, part)
                print(coin, 'through', b, len(part), 'rates', flush=True)
        rates.extend(part)
    require_grid(rates, start+HOUR, end+HOUR, HOUR, coin + ' funding')
    for i, bar in enumerate(bars):
        bar['rates'] = [r['rate'] for r in rates[4*i:4*i+4]]
    return bars


def bootstrap():
    if CORPUS.exists():
        raise FileExistsError("Evaluation corpus already locked")
    end = now() // DAY * DAY
    start = end - 800 * DAY
    cache = STATE / "bootstrap"
    data = {}
    for coin in COINS:
        path = cache / f'{coin}-{start}.bars.gz'
        if not path.exists():
            save(path, download(coin, start, end, cache))
        data[coin] = load(path)
        require_grid(data[coin], start, end, BAR, coin)
    save(CORPUS, data)
    print("Corpus", digest(data))


def extend(data, end):
    for coin in COINS:
        start = data[coin][-1]['t'] + BAR
        if start < end:
            data[coin].extend(download(coin, start, end))
        if data[coin][-1]['t'] + BAR != end:
            raise ValueError('clock moved behind history')
    return data


if __name__ == "__main__":
    bootstrap()
