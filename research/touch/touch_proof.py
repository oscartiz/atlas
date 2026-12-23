"""Link an isolated public WebSocket recovery drill to the recorded paper inventory."""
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
from decimal import Decimal as D
import json
import sqlite3
import sys

import journal
import paper_audit
import paper_snapshot
from history import ROOT,STATE,EVIDENCE,save,load,canonical,digest
import touch_analysis as ta
import touch_tape as tape
import touch_feed as f

DATA=EVIDENCE/'touch-drill.json.gz'
PROOF=EVIDENCE/'touch-report.json'
DRILL=ROOT.parents[1]/'work'/'touch-incident'/f.ARCHIVE.name
SCHEMA={k:paper_snapshot.SCHEMA[k] for k in ('ledger','checkpoint','curve')}


def observe():
    f.require(not DATA.exists() and not PROOF.exists(),'existing evidence')
    rows=tape.tail(DRILL,500)
    f.require(rows and rows[0]['seq']==1 and rows[-1]['payload']['events'][-1][1:]==['lost','stop'],
              'drill has not finished')
    with closing(sqlite3.connect((STATE/'paper.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=.1)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        tables={k:[list(r) for r in db.execute(f'SELECT * FROM {k} ORDER BY 1')] for k in SCHEMA}
    return dict(paper=tables,rows=rows)


def close(a,b):
    f.require(abs(D(str(a))-D(str(b)))<D('0.000001'),'different account value')


def link(db,accounts):
    commits={n:(t,h) for n,t,h in db.execute("SELECT id,t,hash FROM ledger WHERE kind='commit'")}
    marks={n:(t,json.loads(p)) for n,t,p in db.execute("SELECT id,t,body FROM ledger WHERE kind='mark'")}
    captured={}
    for base in accounts.values():
        seq=base['seq']
        f.require(commits[seq]==(base['through'],base['head']),'unlinked paper receipt')
        stamp,mark=marks[seq-1]
        f.require(mark['model']==base['model'] and stamp==base['through'] and
                  mark['policy']==f.POLICY and not mark.get('degraded') and not mark.get('unsettled') and
                  mark['stats']['equity']==base['equity'] and
                  {k:v['mark'] for k,v in mark['markets'].items()}==base['marks'],'unbound paper mark')
        captured[stamp]=base['account']
    verified=set()
    def compare(batch,audit):
        if not batch or batch[-1][1]!='mark' or batch[-1][0] not in captured:
            return
        stamp=batch[-1][0]
        actual=captured[stamp]
        expect=audit.accounts[audit.primary]
        for k,x in [('peak',expect.peak),('day_open',expect.open),('last_equity',expect.equity),
                    ('funding',expect.funding),('fees',expect.fees),('slippage',expect.slippage)]:
            close(actual[k],x)
        funding_cash=D(str(actual['cash']))
        for c,pos in actual['pos'].items():
            f.require(abs(D(str(pos['qty']))-expect.pos[c])<D('1e-12'),'wrong paper quantity')
            funding_cash-=expect.pos[c]*D(str(pos['entry']))
        close(funding_cash,expect.cash)
        f.require(actual['day']==expect.day and actual['daily_stop']==expect.daily and
                  bool(actual['halt'])==expect.halted,'different paper risk status')
        verified.add(stamp)
    audit=paper_audit.audit(db,observer=compare)
    f.require(verified==captured.keys() and len(verified)>0,'incomplete paper replay')
    return audit


def proof(data):
    tables=data['paper']
    f.require(tables.keys()==SCHEMA.keys(),'incorrect paper tables')
    rows=data['rows']
    view=ta.inspect(rows)
    s=view['stats']
    with closing(sqlite3.connect(':memory:')) as db:
        with db:
            for name,schema in SCHEMA.items():
                db.execute(f'CREATE TABLE {name}({schema})')
                fields=','.join('?' for _ in schema.split(','))
                db.executemany(f'INSERT INTO {name} VALUES({fields})',tables[name])
        db.execute('PRAGMA query_only=ON')
        j=journal.verify(db)
        f.require(journal.read(db)['started']==f.TRIAL,'different paper trial')
        result=link(db,view['accounts'])
        f.require(j['hash']==result['head'],'different paper replays')
    f.require(s['first']==1 and s['pairs']>0 and not s['connected'] and
              rows[-1]['payload']['events'][-1][1:]==['lost','stop'],'incomplete drill')
    recovery=[]
    for interruption in view['interruptions']:
        reason=interruption['reason']
        if reason not in ('planned','restart'):
            continue
        prior,after=interruption['before'],interruption['next']
        f.require(prior is not None and after is not None and prior<=interruption['t']<after,
                  'inconclusive reconnection')
        before=max((p for p in view['points'] if p['t']<=prior),key=lambda x:x['t'])
        later=next(p for p in view['points'] if p['t']==after)
        f.require(before['session']!=later['session'] and min(later['times'])>interruption['t'] and
                  min(later['times'])>max(before['times']),'old quote survived reconnect')
        recovery.append(dict(reason=reason,last_pair=prior,recorded=interruption['t'],first_pair=after,
                             gap_ms=after-prior,after_event_ms=after-interruption['t']))
    f.require(any(x['reason']=='planned' for x in recovery),'no controlled disconnect')
    summary=dict(data=digest(data),stats=s,links=len(view['accounts']),recovery=recovery,
                 replay=result,view=digest(view),paper_hours=0,orders_sent=0,approved_for_trading=False)
    return summary,view


def run(save_new=False):
    raw=observe() if save_new else load(DATA)
    summary,view=proof(raw)
    if save_new:
        save(DATA,raw)
        with PROOF.open('x') as out:
            out.write(canonical(summary))
    else:
        f.require(summary==json.loads(PROOF.read_text()),'different incident report')
    return summary,view


if __name__=='__main__':
    if sys.argv[1:] not in ([],['capture']):
        raise SystemExit('usage: python3 research/touch/touch_proof.py [capture]')
    result,_=run(len(sys.argv)>1)
    print('Reconciled',result['links'],'paper checkpoints and',result['stats']['pairs'],'pairs')
    print(canonical(result['recovery']))

