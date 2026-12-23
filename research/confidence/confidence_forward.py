"""Prospective signal scoring. Reads paper observations and writes isolated research files."""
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
from functools import lru_cache
import json
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile

import cohort
import confidence as c
from history import DAY, BAR, HOUR, COINS, ROOT, STATE, EVIDENCE, canonical, digest, now, load

SEED_ID = 'd4094d470206d4e56a4d09835e9061e9eeabd05883aba1cc9a884744532b85ce'
RESULT_ID = 'cd3217b3e25d2b1fe4860b14fdc2e714c2d143490a110fe81ddfa1d8d720bf95'
DELAY = 300_000
GRACE = 180_000
FOLDER = 'confidence'


@lru_cache(maxsize=1)
def config():
    seed = json.loads((EVIDENCE/'confidence-seed.json').read_text())
    study = json.loads((EVIDENCE/'confidence-result.json').read_text())
    pid = seed.pop('id')
    trial = cohort.protocol()
    c.check(pid == SEED_ID == digest(seed) == study['seed'] and digest(study)==RESULT_ID
            and seed['core']==digest((ROOT/'confidence.py').read_text())
            and cohort.fingerprint()==trial['code'] and seed['start']==trial['start']
            and seed['days']==trial['horizon']==90, 'confidence evidence changed')
    return dict(seed, id=pid, policy=trial['code'], observer=digest(Path(__file__).read_text()),
                historical=study['groups']['BTC/ETH'])


def _put(path, record, deadline=None):
    """Publish a fully flushed file exactly once, even if another writer races."""
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    sealed = dict(record, id=digest(record))
    with NamedTemporaryFile(dir=path.parent,delete=True) as f:
        f.write(canonical(sealed).encode())
        f.flush()
        os.fsync(f.fileno())
        if deadline is not None:
            c.check(record['created']<=now()<deadline, 'missed publication deadline')
        os.link(f.name,path)
        if deadline is not None:
            # The durable forecast must exist before its reference window opens.
            # An interruption before this receipt leaves an unscorable record.
            published = now()
            _put(path.with_suffix('.receipt'),dict(record=sealed['id'],published=published))
            c.check(record['created']<=published<deadline,'late publication')
    return sealed


def _get(path):
    item = json.loads(path.read_text())
    value = item.pop('id')
    c.check(value==digest(item), 'observer file integrity failure')
    return dict(item,id=value)


def _published(path,deadline,t):
    item = _get(path)
    receipt = _get(path.with_suffix('.receipt'))
    c.check(receipt['record']==item['id'] and item['created']<=receipt['published']<deadline
            and receipt['published']<=t, 'missing or late publication')
    return item


def _binding(db,cfg):
    first = db.execute("SELECT t,hash FROM ledger WHERE kind='start' ORDER BY id").fetchall()
    c.check(len(first)==1 and first[0][0] < cfg['start'], 'wrong paper trial')
    return dict(seed=cfg['id'], observer=cfg['observer'], trial=first[0][1])


def _events(db,kind,a,b):
    query = """SELECT id,t,coin,message,body,prev,hash FROM ledger
               WHERE kind=? AND t>=? AND t<? ORDER BY id"""
    for idx,t,coin,msg,body,prev,h in db.execute(query,(kind,a,b)):
        c.check(h==digest([prev,t,kind,coin,msg,body]), 'damaged source record')
        yield t,json.loads(body),h


def prediction(db,cfg,day,rows,t):
    scheduled = day+BAR
    c.check(scheduled <= t < scheduled+DELAY, 'missed prediction window')
    models = list(_events(db,'model',scheduled,t+1))
    c.check(models, 'awaiting paper model')
    # Only the exact zero-target placeholder from a verified degraded cycle
    # may precede the real forecast. Two valid model versions are ambiguous.
    placeholder = dict(name=c.FAMILY,asof=day,id=f'protect-{day}',legs={
        s:dict(fraction=0.,confidence=0.,regime='Unavailable',reason='Protective exit')
        for s in COINS})
    for stamp,older,_ in models[:-1]:
        marks = list(_events(db,'mark',stamp,stamp+1))
        c.check(older==placeholder and len(marks)==1 and marks[0][1]['degraded'] is True
                and marks[0][1]['policy']==cfg['policy'] and marks[0][1]['model']==older['id'],
                'competing paper forecasts')
    stamp,m,h = models[-1]
    identity = m.pop('id')
    c.check(identity==digest(m)[:16] and m['asof']==day and m['name']==c.FAMILY
            and stamp<=t, 'different or unavailable operating model')
    marks = list(_events(db,'mark',stamp,stamp+1))
    c.check(len(marks)==1 and marks[0][1]['model']==identity and marks[0][1]['policy']==cfg['policy']
            and not marks[0][1]['degraded'], 'unconfirmed paper model')
    fitted = c.fit(cfg['rows']+rows,day)
    return dict(model=identity,model_hash=h,mark_hash=marks[0][2],training=digest(fitted),
                legs=[c.predict(m,s,fitted) for s in COINS])


def _rates(data,coin,first):
    bars = data[coin]
    offset,rem = divmod(first-bars[0]['t'],BAR)
    c.check(not rem and offset>=0, 'rate history starts too late')
    out = []
    for j in range(6):
        c.check(offset+j < len(bars), 'awaiting settled rates')
        row = bars[offset+j]
        c.check(row['t']==first+j*BAR and len(row['rates'])==4, 'funding grid mismatch')
        out.extend(row['rates'])
    return out


def outcome(db,cfg,issued,data,t):
    """Price both sides and each hourly payment at predetermined logged observations."""
    day = issued['day']
    first = day+BAR
    start, end = first+DELAY, first+DELAY+DAY
    c.check(end+GRACE <= t < first+2*DAY, 'outside scoring window')
    targets = [start]+[first+j*HOUR for j in range(1,25)]+[end]
    points = []
    for stamp,market,h in _events(db,'mark',start,end+GRACE):
        if len(points)==len(targets):
            break
        target = targets[len(points)]
        if stamp < target:
            continue
        c.check(stamp < target+GRACE and market['policy']==cfg['policy']
                and not market['degraded'] and not market['unsettled'], 'missing or unreliable reference')
        if target==start:
            c.check(market['model']==issued['data']['model'], 'model changed before observation')
        points.append((stamp,market,h))
    c.check(len(points)==26, 'incomplete reference path')
    a,b = points[0],points[-1]
    covered = b[1]['covered']-a[1]['covered']
    c.check(.99*(b[0]-a[0]) <= covered <= b[0]-a[0], 'insufficient forecast coverage')
    rows = []
    for p in issued['data']['legs']:
        s = p['coin']
        entry,exit = (point[1]['markets'][s]['mid'] for point in (a,b))
        payments = list(zip(_rates(data,s,first),
                            (x[1]['markets'][s]['oracle'] for x in points[1:-1]),strict=True))
        measured = c.label(p['side'],entry,exit,payments)
        rows.append(dict(p,day=day,entry=entry,exit=exit,settlements=payments,**measured))
    return dict(forecast=issued['id'],covered=covered,refs=[[x[0],x[2]] for x in points],rows=rows)


def _time(day,stage):
    first = day+BAR
    if stage=='forecast':
        return first,first+DELAY
    return first+DAY+DELAY+GRACE,first+2*DAY


def _inspect(db,directory,t,cfg,*,record=False,verify=False):
    root = Path(directory)/FOLDER
    path = root/'enrolled.json'
    binding = _binding(db,cfg)
    if not path.exists() and record:
        c.check(t < cfg['start'], 'enrollment after start')
        _put(path,dict(**binding,created=t),cfg['start'])
        t = now()
    enrolled = _published(path,cfg['start'],t)
    c.check({k:enrolled[k] for k in binding}==binding and enrolled['created']<cfg['start']
            and enrolled['created']<=t, 'observer binding mismatch')
    forecasts,rows,issues = {},[],[]
    rolling = None
    schedule = sorted((_time(day,stage),day,stage)
                      for day in range(cfg['start'],cfg['start']+cfg['days']*DAY,DAY)
                      for stage in ('forecast','outcome'))
    files = {f.name:f for f in root.glob('*.json') if f!=path}
    previous = enrolled['id']
    for (a,b),day,stage in schedule:
        name = f'{day}-{stage}.json'
        source = files.pop(name,None)
        if t<a:
            c.check(source is None,'future observation present')
            continue
        if source is None and t>=b:
            issues.append(dict(day=day,stage=stage))
            continue
        if source is None and not record:
            continue
        if stage=='outcome' and day not in forecasts:
            c.check(source is None, 'outcome without forecast')
            continue
        item = _published(source,b,t) if source else None
        stamp = item['created'] if item else t
        c.check(a<=stamp<b and stamp<=t, 'observer timestamp outside window')
        if item is None or verify:
            if stage=='forecast':
                data = prediction(db,cfg,day,rows,stamp)
            else:
                if rolling is None:
                    rolling = load(Path(directory)/'rolling.gz')
                data = outcome(db,cfg,forecasts[day],rolling,stamp)
            if item is None:
                stamp = now()
                c.check(a<=t<=stamp<b, 'missed commit deadline')
                item = _put(root/name,dict(created=stamp,day=day,stage=stage,prev=previous,data=data),b)
            else:
                c.check(digest(data)==digest(item['data']), 'independent observer replay mismatch')
        c.check(item['day']==day and item['stage']==stage and item['prev']==previous,
                'forecast history changed')
        previous = item['id']
        if stage=='forecast':
            forecasts[day] = item
        else:
            c.check(item['data']['forecast']==forecasts[day]['id'], 'wrong forecast reference')
            rows.extend(item['data']['rows'])
    c.check(not files,'unexpected observation files')
    history = cfg['historical']
    latest = forecasts[max(forecasts)] if forecasts else None
    phase = ('invalid' if issues else 'scheduled' if t<cfg['start']+BAR else
             'complete' if len(rows)==2*cfg['days'] else 'observing')
    return dict(phase=phase, issues=issues, start=cfg['start']+BAR, horizon=cfg['days'],
                issued=len(forecasts), days=len(rows)//2, latest=latest, head=previous,
                observed=c.summary(rows), historical={k:history[k] for k in
                    ('bands','active','kept','improvement_95')},trading_enabled=False)


def advance(db,directory):
    """One independent background poll. Caller supplies a read-only paper connection."""
    return _inspect(db,directory,now(),config(),record=True)


def display(db,directory,t):
    try:
        return _inspect(db,directory,t,config())
    except Exception:
        return dict(phase='unavailable',trading_enabled=False)


def audit(directory=STATE):
    import journal
    with closing(sqlite3.connect((Path(directory)/'paper.sqlite3').as_uri()+'?mode=ro',
                                 uri=True,timeout=3)) as db:
        paper = journal.verify(db)
        with db:
            db.execute('BEGIN')
            c.check(journal.head(db)==paper['hash'], 'paper advanced during audit, retry')
            result = _inspect(db,directory,now(),config(),verify=True)
    return dict(result, paper_head=paper['hash'])


if __name__=='__main__':
    report = audit()
    print(json.dumps(report,indent=2))
    if report['phase']=='invalid':
        raise SystemExit(1)
