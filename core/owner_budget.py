"""Opening-intent budget shared by all supervised sessions for one testnet owner.

The writer holds BEGIN IMMEDIATE on both the order journal and its owner index.
Neither allocation nor audit uses the network. An exit never consumes a slot.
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
import json

from gateway import _decimal, _require
from history import DAY, canonical, digest


def initialize(db):
    """Called only on first creation of the owner's supervised session registry."""
    db.execute("""CREATE TABLE witness.opening_budget(
        seq INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT UNIQUE NOT NULL,
        proof TEXT NOT NULL, checksum TEXT NOT NULL, reconciled_head TEXT)""")


def _item(token, intent):
    ref,ts,cloid,equity,plan=intent
    p=json.loads(plan)
    _require(p['reduce_only'] is False and p['cloid']==cloid and equity==p['equity'],
             'inconsistent opening request')
    return dict(token=token,ref=ref,ts=ts,account_ms=p['account_ms'],cloid=cloid,
                equity=equity,closing_audit=p['closing_audit'])


def _check_item(x):
    _require(type(x['closing_audit']) is bool and type(x['ts']) is type(x['account_ms']) is int
             and min(x['ts'],x['account_ms'])>0
             and -1000<=x['ts']-x['account_ms']<=10000 and _decimal(x['equity'])>0,
             'invalid testnet budget observation')


def _window(previous, item):
    """Drop an opening only once a day has passed on both clocks."""
    _check_item(item)
    if previous:
        _require(previous[-1]['ts']<=item['ts'] and previous[-1]['account_ms']<=item['account_ms'],
                 'testnet budget clock regression')
    active=[x for x in previous if item['ts']-x['ts']<DAY or item['account_ms']-x['account_ms']<DAY]
    _require(len(active)<3,'testnet owner entry frequency cap')
    if active:
        _require(_decimal(item['equity'])>max(_decimal(x['equity']) for x in active)-2,
                 'testnet owner equity loss cap')
    return active


def history(db, schema, *, require_clear=False):
    """Validate the complete sequence, including rejections and unconfirmed attempts."""
    _require(schema in ('main','witness'),'invalid index')
    available=db.execute(f"""SELECT 1 FROM {schema}.sqlite_master
                            WHERE type='table' AND name='opening_budget'""").fetchone()
    _require(available,'missing owner budget history, new entries disabled')
    tip=db.execute(f"SELECT seq FROM {schema}.sqlite_sequence WHERE name='opening_budget'").fetchall()
    rows=db.execute(f"""SELECT b.seq,b.token,b.proof,b.checksum,s.token,b.reconciled_head,s.head
                         FROM {schema}.opening_budget b LEFT JOIN {schema}.sessions s
                         ON s.token=b.token ORDER BY b.seq""").fetchall()
    _require((not rows and not tip) or (len(tip)==1 and tip[0][0]==len(rows)),
             'incomplete owner budget history')
    prior='0'*64
    entries=[]
    records={}
    for number,(seq,token,raw,checksum,binding,cleared,head) in enumerate(rows,1):
        proof=json.loads(raw)
        item=proof['item']
        active=_window(entries[-3:],item)
        expected=dict(sequence=number,item=item,prior=prior,active=active)
        _require(seq==number and token==binding==item['token'] and token not in records
                 and raw==canonical(expected) and checksum==digest(expected),
                 'inconsistent owner budget history')
        if require_clear and item['closing_audit']:
            _require(cleared and cleared==head,'previous supervised accounting requires reconciliation')
        entries.append(item)
        records[token]=proof
        prior=checksum
    return entries,prior,records


def _intents(db):
    return db.execute("""SELECT ref,ts,cloid,equity,plan FROM main.intents
                         WHERE opening=1 ORDER BY rowid""").fetchall()


def reserve(db,token):
    """Store the same evidence in both files before an opening may leave the host."""
    _require(db.in_transaction,'budget requires the intent transaction')
    entries,last,records=history(db,'witness',require_clear=True)
    intents=_intents(db)
    _require(len(intents)==1 and token not in records,'unexpected duplicate opening')
    item=_item(token,intents[0])
    proof=dict(sequence=len(entries)+1,item=item,prior=last,active=_window(entries[-3:],item))
    raw=canonical(proof)
    seq=db.execute('INSERT INTO witness.opening_budget(token,proof,checksum) VALUES(?,?,?)',
                   (token,raw,digest(proof))).lastrowid
    _require(seq==proof['sequence'],'owner opening sequence changed')
    db.execute("INSERT INTO main.events(ts,ref,kind,detail) VALUES(?,?,'owner_budget',?)",
               (item['ts'],item['ref'],raw))


def statement(db,token):
    """Check the bound journal locally. The host check also proves completeness."""
    intents=_intents(db)
    events=db.execute("SELECT ts,ref,detail FROM main.events WHERE kind='owner_budget'").fetchall()
    if not intents:
        _require(not events,'owner budget without intent')
        return None
    _require(len(intents)==len(events)==1,'missing or duplicate owner budget')
    item=_item(token,intents[0])
    stamp,ref,raw=events[0]
    proof=json.loads(raw)
    active=proof['active']
    _require(type(proof['sequence']) is int and proof['sequence']>len(active)
             and stamp==item['ts'] and ref==item['ref'] and proof['item']==item
             and type(active) is list and len(active)<=2,'owner budget evidence changed')
    for x in active:
        _check_item(x)
        _require(x['token']!=token and x['ts']<=stamp and x['account_ms']<=item['account_ms'],
                 'invalid prior testnet entry')
    _require(_window(active,item)==active,'owner budget window changed')
    return proof


def match(db,index,token):
    _,_,records=history(index,'witness' if db is index else 'main')
    _require(statement(db,token)==records.get(token),'host owner budget does not match order journal')


def confirm(db,token,audited_head):
    """A later event changes the session head and automatically invalidates clearance."""
    _require(db.in_transaction,'accounting clearance requires the protected transaction')
    match(db,db,token)
    stored=db.execute('SELECT head,busy FROM witness.sessions WHERE token=?',(token,)).fetchone()
    _require(stored and stored[0]==audited_head and not stored[1],'account changed during closing audit')
    changed=db.execute('UPDATE witness.opening_budget SET reconciled_head=? WHERE token=?',
                       (audited_head,token)).rowcount
    _require(changed==1,'no owner entry available to clear')

