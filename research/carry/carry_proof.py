"""Offline checks for the registered protocol, preflight and initial observer state."""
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
import sys

import carry_forward as cf
from history import DAY,EVIDENCE,digest,now
from unit_data import check

ARCHIVE=EVIDENCE/'carry-enrollment.json'
FEED=EVIDENCE/'carry-feed-check.json'
DRILL=EVIDENCE/'carry-rehearsal.json'


def verify(bundle,plan):
    row,receipt,first=(bundle[k] for k in ('enrolled','receipt','initial'))
    for item in (row,receipt,first):
        check(item['id']==digest({k:v for k,v in item.items() if k!='id'}),'Bad enrollment record')
    check(row['slot']=='enrolled' and row['prev']==plan['id'] and receipt['record']==row['id']
          and row['data']==dict(study=plan['id'],trading=False)
          and plan['created']<=row['created']<=receipt['published']<=first['updated']<cf.BEGIN,
          'Enrollment identity or timing error')
    check(first['head']==digest([row['id'],receipt['id']]) and first['study']==plan['id'] and
          first['phase']=='scheduled' and first['trading_enabled'] is False and
          first['approved_for_trading'] is False and not first['reviews'] and not first['issues']
          and first['events']==first['days']==first['issued']==first['samples']==first['failures']==0
          and first['next']==list(next(cf.schedule())) and first['start']==cf.BEGIN
          and first['end']==cf.BEGIN+cf.DAYS*DAY and first['horizon']==cf.DAYS
          and first['usable']==dict.fromkeys(cf.COINS,0) and not first['forecasts'],
          'Unexpected initial research credit or authority')
    feed=json.loads(FEED.read_text())
    check(digest(feed)==bundle['feed'] and feed['contributes_to_study'] is False and
          feed['start']==cf.u.END-DAY and feed['end']==cf.u.END and
          cf.u.END<=feed['recorded']<plan['created'] and set(feed['rows'])==set(cf.COINS),
          'Unbound or mistimed preflight')
    for c,rows in cf.history_seed().items():
        h=digest(rows[-6:])
        check(feed['rows'][c]==dict(spot=6,perp=6,rates=24,source=h,observed=h,same=True),
              'Public feed differs from the last archived UTC day')
    drill=json.loads(DRILL.read_text())
    check(digest(drill)==bundle['rehearsal'] and drill['synthetic'] is True and drill['network'] is False
          and drill['credited_hours']==0 and drill['approved_for_trading'] is False
          and drill['daily_forecasts']==drill['book_rounds']==cf.DAYS
          and drill['events']==len(list(cf.schedule())) and drill['markets']==len(cf.COINS)
          and [r['days'] for r in drill['reviews']]==list(cf.REVIEWS)
          and all(r['passed'] is False for r in drill['reviews']),'Bad synthetic rehearsal')
    return dict(study=plan['id'],enrollment=first['head'],initial_forecasts=0,credited_hours=0,
                matched_candles=12*len(cf.COINS),matched_rates=24*len(cf.COINS),
                synthetic_events=drill['events'],approved_for_trading=False)


def capture(plan):
    import carry_service
    carry_service.verify_installation()
    check(now()<cf.BEGIN and not ARCHIVE.exists(),'First capture only')
    bundle=dict(enrolled=cf.log.read(cf.HOME/'enrolled.json'),
                receipt=cf.log.read(cf.HOME/'enrolled.receipt'),
                initial=cf.log.read(cf.HOME/'latest.json'),
                feed=digest(json.loads(FEED.read_text())),
                rehearsal=digest(json.loads(DRILL.read_text())))
    verify(bundle,plan)
    cf.log.publish(ARCHIVE,bundle)


if __name__=='__main__':
    plan=cf.config()
    if sys.argv[1:]==['--capture']:
        capture(plan)
    elif sys.argv[1:]:
        raise SystemExit('usage: python3 research/carry/carry_proof.py')
    print(json.dumps(verify(cf.log.read(ARCHIVE),plan),indent=2))
