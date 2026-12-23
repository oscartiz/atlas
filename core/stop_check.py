"""Read-only emergency verification while workers append stopped observations.

The expensive passes use isolated databases. Only a contiguous, identical series
of stopped, flat observations may extend a verified checkpoint. No credentials,
worker control or persistent verification cache.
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
from contextlib import closing
from decimal import localcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import json

import continuity as c
from continuity import require
from history import canonical,digest
import journal
import pair_forward as hedge
import pair_recovery as phases
import paper_audit
import safety

MAX_ROWS=4096


def identity(path):
    s=path.stat()
    return s.st_dev,s.st_ino


def flat(row):
    return bool(row['latched'] and row['post_stop_observation'] and
                not (row['error'] or row['open_legs'] or row['unsettled'] or row['pending_instructions']))


def models(db):
    """Most recent model for each primary and shadow account at the verified head."""
    latest={}
    for kind,raw in db.execute("""SELECT kind,body FROM ledger
                              WHERE kind IN ('model','shadow.model') ORDER BY id"""):
        event=json.loads(raw)
        m=event if kind=='model' else event['data']
        latest[m['name']]=m
    return latest


def version(db):
    """Compare data_version only on the same open connection, outside a transaction."""
    require(not db.in_transaction,'Busy verification connection')
    return db.execute('PRAGMA main.data_version').fetchone()[0]


def capture(kind,row,resources):
    """Capture the active tip, then immediately snapshot the recovery ledger.

    Neither worker waits on a replay. A change between the two snapshots
    invalidates this attempt. Changes after both snapshots go through follow().
    """
    paths=c.paths(kind)
    files=tuple(map(identity,paths))
    marker=c.stopped(kind)
    tmp=resources.enter_context(TemporaryDirectory())
    watched=[resources.enter_context(closing(c.existing(p))) for p in paths]
    versions=list(map(version,watched))
    path=Path(tmp)/'active.sqlite3'
    c._snapshot(paths[0],path)
    restored=c.drill(paths[1],kind)
    with closing(c.existing(path)) as db:
        active=c.verify_db(db,kind)
        require(active['hash']==restored['hash']==row['head'] and
                active['id']==restored['id']==row['record'] and
                active['started']==restored['started'] and
                active['accounts']==restored['accounts']==row['accounts'],
                'Restored ledger differs from observation')
        state=journal.read(db) if kind=='primary' else hedge.last(db)[0]
        last=models(db) if kind=='primary' and flat(row) else None
    for db in watched:
        db.execute('ATTACH DATABASE ? AS verified',(path.as_uri()+'?mode=ro',))
    return dict(files=files,tip=active,state=state,models=last,marker=marker,
                watched=watched,versions=versions)


def compare_prefix(db,kind,base):
    """Recheck *all* earlier rows when a writer has committed since capture.

    Short, indexed reads release the database between batches. A new write
    during the comparison invalidates it until another stable pass completes.
    """
    table=c.LOCATIONS[kind][2]
    fields=('t','kind','coin','message','body','prev','hash') if kind=='primary' else ('payload','state','hash')
    changed=' OR '.join('r.'+f+' IS NOT m.'+f for f in fields)
    query=(f'SELECT 1 FROM verified.{table} r LEFT JOIN main.{table} m ON r.id=m.id '
           f'WHERE r.id BETWEEN ? AND ? AND ({changed}) LIMIT 1')
    end=base['tip']['id']
    require(db.execute(f'SELECT count(*) FROM main.{table} WHERE id<=?',(end,)).fetchone()==(end,),
            'Changed record count in verified history')
    for first in range(1,end+1,1024):
        require(db.execute(query,(first,min(end,first+1023))).fetchone() is None,
                'Previously verified history changed')
    if kind=='primary':
        last=base['state']['last_ok']
        require(db.execute('SELECT count(*) FROM main.curve WHERE t<=?',(last,)).fetchone()==
                db.execute('SELECT count(*) FROM verified.curve').fetchone() and
                db.execute('''SELECT 1 FROM verified.curve r LEFT JOIN main.curve m ON r.t=m.t
                          WHERE m.equity IS NOT r.equity OR m.covered IS NOT r.covered LIMIT 1''').fetchone() is None,
                'Previously verified equity index changed')


def recheck(bases):
    for _ in range(3):
        for kind,base in bases.items():
            for i,db in enumerate(base['watched']):
                current=version(db)
                if current!=base['versions'][i]:
                    compare_prefix(db,kind,base)
                    base['versions'][i]=current
        if all(unchanged(base) for base in bases.values()):
            return
    raise ValueError('Ledger changed repeatedly during prefix check. Retry.')


def unchanged(base):
    return list(map(version,base['watched']))==base['versions']


def same_rows(src,mirror,sql,after):
    """One bounded batch. Never issue an unbounded scan under the final read locks."""
    def query(db):
        return db.execute(sql+' LIMIT ?', (after, MAX_ROWS+1)).fetchall()
    rows=query(src)
    require(len(rows)<=MAX_ROWS,'Too many concurrent records. Retry.')
    require(rows==query(mirror),'Concurrent records differ in the recovery copy')
    return rows


def financial(state):
    fields=('cash','pos','realized','fees','funding','slippage')
    return {name:{f:book['a'][f] for f in fields} for name,book in safety.accounts(state).items()}


def flat_audit(state,last):
    """Continue the independent decimal replay from verified flat balances."""
    audit=paper_audit.Audit(state)
    audit.hour=state['funding_at']
    audit.last=state['last_ok']
    audit.operator=audit.stopped_mark=True
    for name,book in safety.accounts(state).items():
        source=book['a']
        a=audit.accounts[name]=paper_audit.Account()
        a.model=last[name]
        a.day=source['day']
        a.daily=source['daily_stop']
        a.halted=bool(source['halt'])
        for field in ('cash','peak','funding','fees','slippage'):
            setattr(a,field,paper_audit.dec(source[field]))
        a.open=paper_audit.dec(source['day_open'])
        a.equity=a.cash
    return audit


def primary_tail(base,rows,curves,current):
    s=base['state']
    names=set(safety.accounts(s))
    audit=flat_audit(s,base['models'])
    allowed={'model','shadow.model','decision','shadow.decision','review','discovery','warning',
             'liquidations','mark','commit','gap'}
    idx,prev=base['tip']['id'],base['tip']['hash']
    curve=iter(curves)
    observations=0
    batch=[]
    for num,t,kind,coin,msg,raw,parent,h in rows:
        require(num==idx+1 and prev==parent and digest([prev,t,kind,coin,msg,raw])==h,
                'Invalid appended primary record')
        prev,idx=h,num
        require(kind in allowed,'Stop interrupted by '+kind)
        event=json.loads(raw)
        if kind=='commit':
            require(batch and all(x[0]==t for x in batch) and batch[-1][1]=='mark',
                    'Missing stopped observation')
            audit.cycle(batch)
            require(audit.stopped_mark and not audit.due,'Unconfirmed stopped observation')
            observations+=1
            batch=[]
            continue
        if kind=='mark':
            require(event['covered']==s['covered'] and set(event['shadow_net'])==names and
                    event['stats']['gross']==0 and not event['degraded'] and not event['unsettled'] and
                    audit.primary in event['halted'],'Invalid stopped mark')
            require(next(curve,None)==(t,event['stats']['equity'],s['covered']),
                    'Changed stopped equity index')
        if kind in ('decision','shadow.decision'):
            d=event if kind=='decision' else event['data']
            require(d['qty']==d['want']==d['allowed_target']==0 and d['guard'],'Instruction during stop')
        batch.append((t,kind,coin,msg,event))
    require(observations and not batch and next(curve,None) is None,'Partial primary observation')
    require(safety.flat(current) and safety.cleared(current) and not current['obligations'] and
            current['covered']==s['covered'] and current['started']==s['started'] and
            current['a']['halt']==s['a']['halt'] and financial(current)==financial(s),
            'Primary account changed during stop')
    require(audit.finish(current,prev)['pending']==0,'Unsettled primary account')
    return observations


def hedge_tail(base,rows):
    state=base['state']
    idx,prev=base['tip']['id'],base['tip']['hash']
    require(state['operator'] and not state.get('stage') and len(rows)%2==0,
            'Incomplete hedge after stop')
    for i,(num,raw,encoded,h) in enumerate(rows):
        require(num==idx+1 and digest([prev,raw,encoded])==h,'Invalid appended hedge record')
        event=json.loads(raw)
        require(event.get('phase')==('prepare','complete')[i%2],'Interrupted hedge after stop')
        event.pop('result')
        result=phases.process(state,event)
        require(canonical(result)==raw and canonical(state)==encoded,'Changed hedge transition')
        require(state['stop']=='Operator halt' and not state['obligations'] and
                not any(result['result']['fills'].values()) and
                not any(b['long'] or b['short'] or b.get('exit_due') for b in state['books'].values()),
                'Hedge did not remain flat')
        idx,prev=num,h
    return len(rows)//2


def follow(kind,base,prior,src,mirror,tip,current):
    """Validate the complete append since capture within a pair of read transactions."""
    old=base['tip']
    require(old['started']==tip['started'] and tip['id']>=old['id'],'History rolled back')
    for db in (src,mirror):
        table=c.LOCATIONS[kind][2]
        require(db.execute('SELECT hash FROM '+table+' WHERE id=?',(old['id'],)).fetchone()==
                (old['hash'],),'Verified checkpoint replaced')
    if old['id']==tip['id']:
        require(old['hash']==tip['hash'],'Verified head changed')
        return 0
    require(base['marker'] and c.stopped(kind) and flat(prior) and flat(current),
            'History advanced outside a verified flat stop. Retry.')
    require(tip['id']-old['id']<=MAX_ROWS,'Too many concurrent records. Retry.')
    if kind=='primary':
        rows=same_rows(src,mirror,'SELECT id,t,kind,coin,message,body,prev,hash FROM ledger WHERE id>? ORDER BY id',old['id'])
        curves=same_rows(src,mirror,'SELECT t,equity,covered FROM curve WHERE t>? ORDER BY t',prior['observed_ms'])
        state=journal.read(src)
        require(state==journal.read(mirror),'Concurrent checkpoints differ')
        with localcontext() as ctx:
            ctx.prec=40
            count=primary_tail(base,rows,curves,state)
    else:
        rows=same_rows(src,mirror,'SELECT id,payload,state,hash FROM history WHERE id>? ORDER BY id',old['id'])
        count=hedge_tail(base,rows)
    require(rows and rows[-1][-1]==tip['hash'] and rows[-1][0]==tip['id'] and
            current['head']==tip['hash'] and current['observed_ms']>prior['observed_ms'],
            'Incomplete coverage of concurrent observations')
    return count
