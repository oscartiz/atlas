"""Reproduce the first six live public funding forecasts from the enrolled historical prefix."""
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
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

import carry_proof as base
import carry_forward as cf
from history import EVIDENCE,canonical,digest,save,load,now
from unit_data import check

DATA=EVIDENCE/'carry-first.json.gz'
REPORT=EVIDENCE/'carry-first.json'
FILES=('events/000-forecast.json','events/000-forecast.receipt','latest.json')


def capture():
    check(not DATA.exists() and not REPORT.exists(),'already captured')
    files={name:cf.log.read(cf.HOME/name) for name in FILES}
    return dict(t=now(),files=files)


def verify(record):
    cfg=cf.config()
    enrollment=json.loads(base.ARCHIVE.read_text())
    base.verify(enrollment,cfg)
    rows=record['files']
    slot=next(cf.schedule())
    check(set(rows)==set(FILES) and slot[1]<=record['t']<list(cf.schedule())[1][1],
          'unrelated records or capture time')
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        for name,item in [('enrolled.json',enrollment['enrolled']),('enrolled.receipt',enrollment['receipt']),
                          *[(name,rows[name]) for name in FILES]]:
            path=root/name
            path.parent.mkdir(exist_ok=True)
            path.write_text(canonical(item))
        observer=cf.log.read(root/'latest.json')
        stamp=observer['updated']
        check(rows[FILES[1]]['published']<=stamp<=record['t'],'mistimed report')
        item,issue,head=cf.log.inspect(root/FILES[0],enrollment['initial']['head'],slot,stamp)
        check(not issue,'missed forecast')
        replay=cf.summarize(root,cfg,stamp,[enrollment['initial']['head'],head],
                            [(slot,item,issue)],verify=True)
        check(observer==dict(replay,id=digest(replay)) and observer['phase']=='observing' and
              observer['issued']==observer['events']==1 and not any(observer[k] for k in
              ['trading_enabled','approved_for_trading','days','reviews','samples','issues','failures']),
              'unexpected authority, outcomes or trial timing')
    details={}
    for c,forecast in item['data']['forecasts'].items():
        a,b=forecast['original'],forecast['adjusted']
        check(a['asof']==b['asof']==cf.BEGIN and b['original_id']==a['id'] and
              a['last_label_before']<a['asof'] and b['eligibility_asof']<b['asof'] and
              len(item['data']['bars'][c])==6,'unexpected history prefix')
        new={}
        for name,row in forecast.items():
            opening,reason=cf.pm.decide(cf.pm.MODEL,row,False)
            check(observer['forecasts'][c][name]==opening,'action changed')
            new[name]=dict(model=row['id'],edge_bp=10000*row['edge'],
                           eligible=opening,reason=reason)
        details[c]=dict(**new,estimated_days=b['duration']['expected_days'],samples=a['samples'],
            horizon_end=a['last_label_before'],trailing_day=a['rate1'])
    return dict(study=cfg['id'],archive=digest(record),cutoff=cf.BEGIN,published=rows[FILES[1]]['published'],
                created=item['created'],receipt=head,next=observer['next'],forecasts=details,
                funding_events=144,candles=72,paper_hours=0,scored_days=0,orders_sent=0,
                approved_for_trading=False)


def run(new=False):
    raw=capture() if new else load(DATA)
    result=verify(raw)
    if new:
        save(DATA,raw)
        with REPORT.open('x') as out:
            out.write(canonical(result))
    else:
        check(canonical(result)==REPORT.read_text(),'different first forecasts')
    for c,row in result['forecasts'].items():
        print(c,row['original']['eligible'],row['adjusted']['eligible'])
    return result


if __name__=='__main__':
    if sys.argv[1:] not in ([],['capture']):
        raise SystemExit('usage: python3 research/carry/carry_first.py [capture]')
    run(len(sys.argv)>1)

