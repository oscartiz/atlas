"""Fixed public book windows for a causal, multi-leg IOC execution experiment."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from hashlib import sha256
import json
import sys
import time

from history import EVIDENCE, HOUR, ROOT, canonical, digest, load, now, save
from ioc_depth import require
import market

SOURCE = EVIDENCE/'breadth-execution.json'
PLAN = EVIDENCE/'ioc-design.json'
TAPE = EVIDENCE/'ioc-books.json.gz'
WORK = ROOT.parents[1]/'work'/'ioc-observation'
LOTS = dict(TRX=0, kSHIB=0, UNI=1, SEI=0, RUNE=1, ZRO=1, DOT=1, BANANA=1)
WINDOWS, INTERVAL, FRAMES, PAUSE = 14, 50_000, 5, 2_000
RULES = ('Separate', 'Together', 'Reserve')
DEPTHS = (100, 10)


def sizing():
    rows = json.loads(SOURCE.read_text())['cases']['Base']['capacity']['history']
    require(len(rows)==25 and sum(len(w['amounts']) for w in rows)==84 and
            all(set(w['amounts'])<=LOTS.keys() and max(w['amounts'].values())<=650 and
                min(w['amounts'].values())>=12 and sum(w['amounts'].values())<=1300 for w in rows)
            and all(a['t']<b['t'] for a,b in zip(rows,rows[1:])), 'unexpected basket history')
    return [dict(t=w['t'], amounts=w['amounts']) for w in rows]


def design():
    return dict(version=1, input=sha256(SOURCE.read_bytes()).hexdigest(), sizes=sizing(),
        collection={name:sha256((ROOT/name).read_bytes()).hexdigest() for name in
                    ('ioc_samples.py','market.py','history.py','ioc_depth.py')},
        assets=LOTS, endpoint=market.INFO, frames=FRAMES, windows=WINDOWS, spacing=INTERVAL,
        minimum_pause=PAUSE, rules=list(RULES), depth_percent=list(DEPTHS),
        purpose='Compare adverse fills, stranded inventory and costs of immediately reversing new short legs. No carry, alpha test, order route or paper credit.',
        design='In each window independently price each of the 25 sets of increases. Start each simulation flat with $10000. Round down from requested dollars at frame zero midpoint. Reject requests above $650 per leg or $1300 total. Require $12 minimum at the sell limit, spread at most 5 bp and full visible depth inside 10 bp of midpoint in both directions.',
        policies='Separate attempts eligible legs independently. Together requires all eligible. Reserve additionally requires twice the requested depth on both sides of all legs. Entry orders always retain their original quantities. No retries for an entry.',
        mechanics='Orders based on frame i use the next frame and a 10 bp limit frozen from the prior midpoint, rounded inward to an exchange tick. Walk individual displayed levels at their prices. Cancel the uncovered remainder. Charge 4.5 bp per fill. Separately stress by keeping 10% of each future level rounded down to lot size without changing the initial screen. No impact assumption beyond price walking and capacity stress.',
        exits='Try to buy back every confirmed quantity immediately using a fresh limit each frame and no spread or minimum veto. Up to three cover attempts, only reducing. Retain all open quantities. Unknown outcomes stop orders in that market. Never assume flat on missing evidence.',
        validity='Require valid ticks, lots, marks within 1% of mid and ages between -2 and 10 seconds. Later book times must be strictly after the prior receipt and later than prior book time, within 15 seconds of prior receipt. Use one UTC hour, withhold cost totals on incomplete outcomes. All failed windows remain in the tape.',
        metrics='Full original baskets entered, incomplete positive fills, no fills, unknown, unresolved inventory, first cover failures, later recoveries, entry and exit shortfall, fees and matched short round-trip costs. Equal denominators include abstentions. No formal inference or promotion.')


def publish(path, row):
    with path.open('x') as f:
        f.write(canonical(row))


def registered():
    plan = json.loads(PLAN.read_text())
    require(plan['spec']==design() and type(plan['created']) is int and
            digest([plan['created'],plan['spec']])==plan['id'], 'collection design changed')
    return plan


def register():
    require(not (PLAN.exists() or TAPE.exists() or WORK.exists()), 'sample already exists')
    spec=design()
    t=now()
    publish(PLAN,dict(spec=spec, created=t, id=digest([t,spec])))
    print('Fixed design',registered()['id'])


def collect():
    plan=registered()
    require(not TAPE.exists() and now()%HOUR+WINDOWS*INTERVAL+60_000<HOUR,'wrong window')
    WORK.mkdir()
    start=now()
    publish(WORK/'enrolled.json',dict(id=plan['id'],started=start))
    data=dict(id=plan['id'],started=start,windows=[])
    last=digest([plan['id'],start])
    for i in range(WINDOWS):
        due=start+i*INTERVAL
        time.sleep(max(0,(due-now())/1000))
        frames=[]
        for j in range(FRAMES):
            if j:
                time.sleep(PAUSE/1000)
            frame=dict(started=now(), prior=last, index=[i,j])
            name=WORK/f'{i:02}-{j}'
            publish(name.with_suffix('.intent'),frame)
            try:
                frame['books']=market.snapshots(LOTS)
            except (Exception,) as e:
                frame['failure']=type(e).__name__
            frame['received']=now()
            publish(name.with_suffix('.json'),frame)
            last=digest(frame)
            frames.append(frame)
        data['windows'].append(frames)
        print('Window',i+1,'of',WINDOWS,'recorded',flush=True)
    data.update(finished=now(),head=last)
    save(TAPE,data)


def checked():
    plan=registered()
    raw=load(TAPE)
    prior=raw['started']
    require(raw['id']==plan['id'] and plan['created']<=prior and
            len(raw['windows'])==WINDOWS, 'wrong enrollment')
    link=digest([plan['id'],prior])
    for i,frames in enumerate(raw['windows']):
        require(len(frames)==FRAMES and frames[0]['started']>=raw['started']+i*INTERVAL-5,
                'incomplete or early window')
        for j,f in enumerate(frames):
            require(f['index']==[i,j] and f['prior']==link and
                    type(f['started']) is type(f['received']) is int and
                    prior+(PAUSE-5 if j else 0)<=f['started']<=f['received'],
                    'missing or unordered sample')
            require(('failure' in f)!=('books' in f) and
                    ('failure' in f or f['books'].keys()==LOTS.keys()), 'missing observation')
            link=digest(f)
            prior=f['received']
    require(raw['head']==link and prior<=raw['finished'], 'wrong ending')
    return raw


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif sys.argv[1:]==['collect']:
        collect()
    elif sys.argv[1:]:
        raise SystemExit('Usage: python3 research/ioc/ioc_samples.py [register|collect]')
    if sys.argv[1:]!=['register']:
        data=checked()
        print('Verified',len(data['windows']),'public windows',data['head'])

