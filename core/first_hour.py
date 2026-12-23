"""Rebuild the first realized training label after the intraday observation opened."""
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
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

import book_tape
import flow_feed as feed
import flow_opening as opening
import flow_study as study
import journal
import uptime
from flow_alpha import check
from history import COINS,EVIDENCE,HOUR,STATE,load,save,now,digest,canonical

DATA=EVIDENCE/'first-hour.json.gz'
REPORT=EVIDENCE/'first-hour.json'
EXTRA=('event-0001.json','event-0001.receipt','latest.json')


def target(t,frames,label):
    """Locate reference and execution observations by ordered scans, independent of the simulator."""
    def following(minute):
        edge=t+minute*60_000
        group=[x for x in frames if x['t']>=edge]
        check(len(group)>1 and edge<=group[0]['t']<=edge+180000,'missing scheduled reference')
        ref,row=group[:2]
        quotes={}
        for c in COINS:
            book=row['books'][c]
            bid,ask=book['bids'][0][0],book['asks'][0][0]
            check(0<bid<ask and max(ref['t'],ref['books'][c]['t'])<book['t']<t+HOUR,
                  'late or crossed outcome')
            quotes[c]=dict(bid=bid,ask=ask,exchange=book['t'])
        return dict(reference=ref['t'],receipt=row['t'],quotes=quotes)
    entry,close=following(4),following(49)
    check(t<label['entry']==entry['receipt']<label['matured']==close['receipt']<t+HOUR and
          label['t']==t and set(label['y'])==set(COINS),'wrong outcome dates')
    changes={}
    for c in COINS:
        start,end=[sum(Decimal(str(p['quotes'][c][k])) for k in ('bid','ask')) for p in (entry,close)]
        changes[c]=float((end-start)*10000/start)
        check(abs(changes[c]-label['y'][c])<1e-10,'unreconciled realized outcome')
    return dict(entry=entry,exit=close,basis_points=changes)


def capture():
    prior=load(opening.DATA)
    latest=study.log.read(study.HOME/'latest.json')
    check(latest['events']==2,'first label has not been published or interval has elapsed')
    with closing(feed.open_read(STATE)) as db:
        db.execute('BEGIN')
        head=journal.head(db)
        last=prior['books'][-1][0]
        books=[[t,h,snap] for t,h,snap in book_tape.rows(STATE,db) if t>last]
        ledger=[list(r) for r in db.execute('SELECT * FROM ledger WHERE id>? ORDER BY id',
                                             (prior['rows']['ledger'][-1][0],))]
        curve=[list(r) for r in db.execute('SELECT * FROM curve WHERE t>? ORDER BY t',(last,))]
        state=[list(r) for r in db.execute('SELECT * FROM checkpoint')]
    observer={name:study.log.read(study.HOME/name) for name in EXTRA}
    check(observer['latest.json']==latest,'publication changed during capture')
    return dict(prior=digest(prior),extension=dict(ledger=ledger,curve=curve,checkpoint=state),
                head=head,books=books,observer=observer,t=now())


def verify(delta):
    cfg=study.config()
    opened=load(opening.DATA)
    check(digest(opened)==delta['prior']==json.loads(opening.PROOF.read_text())['archive'] and
          opened['head']==delta['extension']['ledger'][0][6] and
          set(delta['observer'])==set(EXTRA),'different opening or training observer')
    combined=dict(opened,head=delta['head'],books=opened['books']+delta['books'])
    combined['rows']={k:(opened['rows'][k]+v if k!='checkpoint' else v)
                      for k,v in delta['extension'].items()}
    start=cfg['start']
    stamp=delta['t']
    check(start+HOUR<=stamp<start+2*HOUR,'capture must follow the first outcome')
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        opening.restore(root,combined)
        observer=root/'observer'
        observer.mkdir()
        for name in (*opening.ARTIFACTS,'event-0001.json','event-0001.receipt'):
            value=(delta['observer'] if name in EXTRA else opened['observer'])[name]
            (observer/name).write_text(canonical(value))
        read=lambda c,t:feed.read_hour(root,c,t)
        rebuilt=study.observe(observer,cfg,verify=True,clock=lambda:stamp,reader=read)
        record=rebuilt['latest']
        check(rebuilt['events']==2 and rebuilt['training_hours']==1 and
              rebuilt['report']['paired_predictions']==0 and rebuilt['report']['valid_to_date'] and
              record['valid'] and record['t']==start+HOUR and
              record['published']<=delta['observer']['latest.json']['checked']<=stamp and
              record['source']['after'][3]<=record['published']<start+HOUR+cfg['deadline'] and
              not record['forecast']['ready'] and record['forecast']['hours']==1 and
              not any(x['action'] for x in record['forecast']['policies'].values()) and
              not any(x['state']['filled'] for x in record['outcome']['accounts'].values()),
              'invalid opening outcome, credit or order')
        source,frames=read(cfg,start)
        realized=target(start,frames,record['outcome']['label'])
        previous=opened['observer']['latest.json']['latest']
        check(previous['published']<realized['entry']['reference'] and
              source['first']==previous['source']['after'] and
              record['source']==source and realized['exit']['receipt']<record['created'],
              'prediction and observed market clocks differ')
        with closing(feed.open_read(root)) as db:
            account=uptime.assess(db,stamp)
            check(account['head']==delta['head'] and account['last_ok']>=source['after'][3],
                  'trial and outcome evidence differ')
    return dict(archive=digest(delta),study=cfg['id'],observations=len(frames),inputs=source['inputs'],
                opening=previous['id'],opening_published=previous['published'],latest=record['id'],
                record_published=record['published'],head=delta['head'],clock=account,
                forecast=record['forecast']['id'],outcomes=realized,training_hours=1,
                scored_forecasts=0,orders_sent=0,paper_hours=0,approved_for_trading=False)


def run(new=False):
    if new:
        check(not DATA.exists() and not REPORT.exists(),'existing label')
    bundle=capture() if new else load(DATA)
    result=verify(bundle)
    if new:
        save(DATA,bundle)
        with REPORT.open('x') as out:
            out.write(canonical(result))
    else:
        check(canonical(result)==REPORT.read_text(),'changed recorded example')
    print('Training observations',result['observations'],'label',result['outcomes']['basis_points'])
    return result


if __name__=='__main__':
    if sys.argv[1:] not in ([],['capture']):
        raise SystemExit('usage: python3 core/first_hour.py [capture]')
    run(len(sys.argv)>1)

