"""Atomic paper checkpoints. Each is linked to a hash-chained append-only ledger."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
import json
import sqlite3
from contextlib import contextmanager
from history import canonical, digest, COINS, now
from risk import account, INITIAL


def connect(directory):
    directory.mkdir(parents=True,exist_ok=True)
    db = sqlite3.connect(directory/'paper.sqlite3',timeout=10)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA synchronous=FULL')
    db.executescript("""
    CREATE TABLE IF NOT EXISTS ledger(
      id INTEGER PRIMARY KEY,t INTEGER NOT NULL,kind TEXT NOT NULL,coin TEXT NOT NULL,
      message TEXT NOT NULL,body TEXT NOT NULL,prev TEXT NOT NULL,hash TEXT UNIQUE NOT NULL);
    CREATE INDEX IF NOT EXISTS by_kind ON ledger(kind,id);
    CREATE TABLE IF NOT EXISTS checkpoint(id INTEGER PRIMARY KEY CHECK(id=1),state TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS curve(t INTEGER PRIMARY KEY,equity REAL NOT NULL,covered INTEGER NOT NULL);
    """)
    return db


def blank():
    return dict(a=account(),started=None,last_ok=None,covered=0,error=None,failures=0,
                funding_at=None,markets=[],model=None,liquidations=None,liq_checked=0,
                done={},gaps=0,review=None)


def head(db):
    row = db.execute('SELECT hash FROM ledger ORDER BY id DESC LIMIT 1').fetchone()
    return row[0] if row else '0'*64


def read(db):
    row = db.execute('SELECT state FROM checkpoint').fetchone()
    if not row:
        if db.execute('SELECT 1 FROM ledger LIMIT 1').fetchone():
            raise ValueError('missing paper checkpoint')
        return blank()
    state = json.loads(row[0])
    t,kind,c,msg,payload,prev,h = db.execute(
        'SELECT t,kind,coin,message,body,prev,hash FROM ledger ORDER BY id DESC LIMIT 1').fetchone()
    if (kind!='commit' or digest(state)!=json.loads(payload)['state']
            or digest([prev,t,kind,c,msg,payload])!=h):
        raise ValueError('checkpoint integrity failure')
    return state


@contextmanager
def transaction(db,t):
    with db:
        db.execute("BEGIN IMMEDIATE")
        state = read(db)
        prev = head(db)
        def emit(kind,message,coin='',body=None):
            nonlocal prev
            raw = canonical(body)
            h = digest([prev,t,kind,coin,message,raw])
            db.execute('INSERT INTO ledger(t,kind,coin,message,body,prev,hash) VALUES(?,?,?,?,?,?,?)',
                       (t,kind,coin,message,raw,prev,h))
            prev = h
        yield state,emit
        emit('commit','Checkpoint',body=dict(state=digest(state)))
        db.execute('INSERT OR REPLACE INTO checkpoint VALUES(1,?)',(canonical(state),))


def verify(db):
    """Hash, order and independent cash/position/equity replay for every account."""
    from risk import post_fill, settle, portfolio
    previous = '0'*64
    seen = set()
    count = 0
    with db:
        db.execute('BEGIN')
        state = read(db)
        primary = (state.get('model') or {}).get('name','primary')
        expected = {primary:state['a'],**{k:b['a'] for k,b in state.get('shadows',{}).items()}}
        accounts = {name:account() for name in expected}
        previous_t = None
        covered = 0
        curves = iter(db.execute('SELECT t,equity,covered FROM curve ORDER BY t'))
        for t,kind,c,msg,raw,prev,h in db.execute(
                "SELECT t,kind,coin,message,body,prev,hash FROM ledger ORDER BY id"):
            count += 1
            if previous!=prev or digest([prev,t,kind,c,msg,raw])!=h:
                raise ValueError(f'ledger corruption at record {count}')
            previous = h
            if kind=='mark':
                mark = json.loads(raw)
                if next(curves,None)!=(t,mark['stats']['equity'],mark['covered']):
                    raise ValueError('equity or uptime index differs from ledger')
                elapsed = t-previous_t if previous_t is not None else 0
                credited = mark['covered']-covered
                if elapsed<0 or credited not in (0,elapsed) or credited>180000:
                    raise ValueError('unearned observation time')
                previous_t,covered = t,mark['covered']
                marks = {k:v['mark'] for k,v in mark['markets'].items()}
                returns = mark.get('shadow_net') or mark['shadow_equity']
                if primary not in returns or not seen.issubset(returns):
                    raise ValueError('account absent from marked returns')
                for name,net in returns.items():
                    if name not in accounts:
                        raise ValueError('unknown historical account')
                    eq = portfolio(accounts[name],marks)['equity']
                    if abs((eq/INITIAL-1)-net)>1e-12 or (name==primary and abs(eq-mark['stats']['equity'])>1e-8):
                        raise ValueError(f'{name} equity mismatch at {t}')
                seen.update(returns)
            if kind not in ('fill','funding','shadow.fill','shadow.funding'):
                continue
            payload = json.loads(raw)
            if kind.startswith('shadow.'):
                name = payload['name']
                if name==primary or name not in accounts:
                    raise ValueError('unrecognized shadow account')
                payload = payload['data']
            else:
                name = primary
            a = accounts[name]
            if kind.endswith('fill'):
                calc = post_fill(a,c,payload['qty'],payload['px'],payload['reference'])
                if any(calc[k]!=payload[k] for k in calc):
                    raise ValueError('fill mismatch')
            else:
                qty = a['pos'][c]['qty']
                a['pos'][c]['qty'] = payload['qty']
                paid = settle(a,c,payload['rate'],payload['oracle'])
                a['pos'][c]['qty'] = qty
                if paid!=payload['usd']:
                    raise ValueError('funding mismatch')
        if next(curves,None) is not None:
            raise ValueError('unexplained curve entry')
        if state['last_ok']!=previous_t or state['covered']!=covered:
            raise ValueError('uptime does not match latest ledger mark')
        if state['last_ok'] and set(accounts)!=seen:
            raise ValueError('missing account marks')
        for name,actual in accounts.items():
            for key in ('cash','fees','funding','pos','slippage','realized'):
                if expected[name][key]!=actual[key]:
                    raise ValueError(f'{name} {key} reconciliation failed')
    return dict(records=count,hash=previous,cash=accounts[primary]['cash'],
                positions=accounts[primary]['pos'],accounts_verified=len(accounts))


def error(db,exc):
    with transaction(db,now()) as (s,emit):
        s['failures'] += 1
        s['error'] = f"{type(exc).__name__} | {str(exc)[:220]}"
        emit('error',s['error'])


def stop(db,resume=False):
    with transaction(db,now()) as (s,emit):
        a = s['a']
        if resume:
            if a['halt']!='operator halt' or any(x['qty'] for x in a['pos'].values()):
                raise ValueError('only a flat operator halt can be released')
            a['halt'] = None
            emit('control','Manual halt released, next scheduled signal required')
        else:
            a['halt'] = a['halt'] or 'operator halt'
            emit('control','Halt latched. Reduce only on fresh books until flat.')
