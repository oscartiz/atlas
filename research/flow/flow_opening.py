"""Reproduce the common UTC boundary and the intraday study's first timestamped input."""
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
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import book_tape as tape
import decision_snapshot as base
import flow_display
import flow_feed
import flow_study as study
from flow_alpha import check
from history import EVIDENCE, HOUR, ROOT, canonical, digest, load, save
import journal
import matched_review as matched
import matched_evidence as accounting
import uptime

DATA=EVIDENCE/'flow-opening.json.gz'
PROOF=EVIDENCE/'flow-opening.json'
PAGE=ROOT/'reports'/'Flow.html'
ENROLLMENT=EVIDENCE/'flow-enrollment.json'
ARTIFACTS=('enrollment.json','event-0000.json','event-0000.receipt','latest.json')


def baseline(db,protocol):
    """Use only events strictly before the cohort cutoff. Reconstruct open collateral and marks."""
    t=protocol['start']
    evidence,summary=accounting.reconstruct(db,protocol,t)
    holdings={name:dict.fromkeys(protocol['markets'],D(0)) for name in evidence}
    cash={name:D(10000) for name in evidence}
    for kind,c,body in db.execute("""SELECT kind,coin,body FROM ledger WHERE t<?
              AND kind IN ('fill','shadow.fill','funding','shadow.funding') ORDER BY id""",(t,)):
        row=json.loads(body)
        name=protocol['primary']
        if kind.startswith('shadow.'):
            name,row,kind=row['name'],row['data'],kind[7:]
        qty,amount=accounting.cashflow(kind,row)
        cash[name]+=amount
        holdings[name][c]+=qty
    prices=json.loads(db.execute("SELECT body FROM ledger WHERE kind='mark' AND t=?",
                                 (summary['baseline'],)).fetchone()[0])['markets']
    marks={c:D(str(prices[c]['mark'])) for c in protocol['markets']}
    rows=[]
    for name,p in holdings.items():
        eq=cash[name]+sum(q*marks[c] for c,q in p.items())
        check(abs(eq-D(str(evidence[name]['equity'][0])))<=D('0.000001'),'wrong starting equity')
        gross=sum(abs(q*marks[c]) for c,q in p.items())
        rows.append(dict(name=name,equity=float(eq),gross=float(gross),
                         positions={c:float(q) for c,q in p.items()}))
    return dict(asof=summary['baseline'],marks={k:float(v) for k,v in marks.items()},
                accounts=rows,holds=summary['holds'])


def restore(root,delta):
    """Restore SQL rows using known schemas. Never run SQL from an artifact."""
    previous=load(base.DATA)
    check(delta['prior']==previous['rows']['ledger'][-1][-1] and
          delta['rows']['ledger'][0][0]==previous['rows']['ledger'][-1][0]+1 and
          set(delta['rows'])=={'ledger','curve','checkpoint'},'wrong prior ledger or table list')
    with closing(sqlite3.connect(root/'paper.sqlite3')) as db:
        a=base.anchor
        a.base.apply(db,'primary',load(a.sample.DATA),True)
        for part in (a.base.DATA,a.previous.DATA,a.DATA,base.DATA):
            a.base.apply(db,'primary',load(part)['rows'],False)
        check(journal.head(db)==delta['prior'],'prior ledger differs')
        a.base.apply(db,'primary',delta['rows'],False)
        db.execute('PRAGMA query_only=ON')
        verified=journal.verify(db)
        check(verified['hash']==delta['head'],'different paper snapshot')
        folder=root/tape.FOLDER
        folder.mkdir()
        start=journal.read(db)['started']
        with tape._pair(folder,'rwc') as archive:
            for i,(t,h,snap) in enumerate(previous['books']+delta['books']):
                mark=tape._mark(db.execute(tape.MARK+' AND t=?',(t,)).fetchone())
                check((t,h)==mark[1:3],'mark and quote differ')
                tape._validate(snap,mark)
                check(tape._save(archive,db,start,mark,canonical(snap),i==0),'duplicate quote')
    bars=load()
    extra=load(base.BARS)
    for c in bars:
        bars[c].extend(extra[c])
    check(delta['rolling']==digest(bars),'different history at cutoff')
    save(root/'rolling.gz',bars)


def daily(db,delta):
    """Independently check the exact closed prefix of the primary daily backup."""
    doc=delta['daily']
    record=doc['uptime']
    with closing(sqlite3.connect(':memory:')) as tmp:
        db.backup(tmp)
        with tmp:
            tmp.execute('DELETE FROM ledger WHERE id>?',(record['tip'],))
            tmp.execute('DELETE FROM curve WHERE t>?',(record['last_ok'],))
            tmp.execute('UPDATE checkpoint SET state=? WHERE id=1',(delta['daily_state'],))
        tmp.execute('PRAGMA query_only=ON')
        verified=journal.verify(tmp)
        audit,clock=uptime.replay(tmp,doc['t'],verified)
        check(doc['ok'] and doc['head']==verified['hash'] and audit==doc['audit'] and clock==record and
              doc['checksum']==digest({k:v for k,v in doc.items() if k!='checksum'}),
              'daily audit does not replay')
    return dict(t=doc['t'],head=record['head'],last_ok=record['last_ok'],
                credited_ms=record['credited_ms'],eligible=record['eligible'])


def replay(delta):
    cfg=study.config()
    spec=matched.registration()
    start=cfg['start']
    check(start==spec['start'] and start<delta['t']<start+HOUR and
          cfg['policy']==spec['code'] and cfg['incumbent']==spec['primary'] and
          cfg['trial']==matched.TRIAL,'unrelated study or calendar')
    check(set(delta['observer'])==set(ARTIFACTS) and
          delta['observer']['enrollment.json']==study.log.read(ENROLLMENT),'invalid enrollment')
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        restore(root,delta)
        for name in (matched.RAW,matched.RESULT,uptime.DAILY):
            (root/name).write_text(canonical(delta['daily'] if name==uptime.DAILY else delta[name]))
        with closing(flow_feed.open_read(root)) as db:
            history,review=matched.replay(db,root,spec,start)
            raw,audit,link=matched.read(db,root,spec,start,context=None)
            check((raw,audit)==review[start] and audit['verified'] and
                  raw['days']==0 and raw['phase']=='observing' and not raw['rows']
                  and not history['book_gaps'] and history['last_book']==history['through'],
                  'unverified day zero')
            balances=baseline(db,spec)
            proof=uptime.assess(db,delta['t'])
            backup=daily(db,delta)
            check(start<=backup['last_ok']<=proof['last_ok'] and
                  backup['credited_ms']<=proof['credited_ms'],'wrong daily receipt')
        folder=root/'observer'
        folder.mkdir()
        for name in ARTIFACTS:
            (folder/name).write_text(canonical(delta['observer'][name]))
        view=study.observe(folder,cfg,verify=True,clock=lambda:delta['t'],
                           reader=lambda c,t:flow_feed.read_hour(root,c,t))
        row=view['latest']
        source=row['source']
        check(view['events']==1 and row['valid'] and row['index']==0 and
              row['outcome'] is None and row['t']==start and
              not row['forecast']['ready'] and row['forecast']['hours']==0 and
              all(not a['action'] for a in row['forecast']['policies'].values()),
              'unexpected forecast, training label or order')
        check(source['last'][3]==balances['asof']==audit['baseline'] and
              source['last'][2:3]+source['last'][4:5]==audit['anchor'] and
              source['after'][2:5]==audit['crossing'] and
              source['last'][3]<start<=source['after'][3]<=row['published']<start+cfg['deadline'],
              'different midnight evidence')
        checked=delta['observer']['latest.json']['checked']
        check(row['published']<=checked<=delta['t'],'report timestamp outside capture')
        document=flow_display.render(cfg,dict(view,checked=checked),[row])
        result=dict(study=cfg['id'],cohort=spec['id'],matched_review=link,archive=digest(delta),
                    boundary=start,baseline=balances,crossing=audit['crossing'],record=row['id'],
                    publication=row['published'],input_books=source['count'],digest=source['inputs'],
                    head=history['head'],marks=history['marks'],fills=history['fills'],
                    tape_books=history['book_count'],backup=backup,uptime=proof,
                    days=0,training_labels=0,scored_forecasts=0,approved_for_trading=False)
        return result,document


def run():
    result,page=replay(load(DATA))
    check(canonical(result)==PROOF.read_text() and page==PAGE.read_text(),'opening report differs')
    print('Verified',len(result['baseline']['accounts']),'opening balances,',
          result['input_books'],'input observations and first pre-deadline record.')
    return result


if __name__=='__main__':
    run()

