"""Isolated, deterministic hourly observer exercise. No real marks or paper credit."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from math import sin
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic

import flow_alpha as alpha
import flow_study as study
import flow_score as score
from history import EVIDENCE, HOUR, COINS, canonical, digest
from flow_alpha import MINUTE, check

PROOF=EVIDENCE/'flow-rehearsal.json'


def fixture():
    cfg=dict(trial=90,policy='synthetic-only',start=study.START,created=study.START-2*MINUTE,
             hours=score.LENGTH,deadline=study.DELAY,scoring=study.START+alpha.CALIBRATION*HOUR,
             end=study.START+score.LENGTH*HOUR)
    return dict(cfg,id=digest(cfg))


def fake(cfg,t):
    hour=(t-cfg['start'])//HOUR
    frames=[]
    for i in range(60):
        k=60*hour+i
        when=t+(i+1)*MINUTE-30_000
        books,markets={},{}
        for j,c in enumerate(COINS):
            move=.008*sin(k/88+j)+.002*sin(k/14-j)+.0004*sin(k/1.75)
            bid=round((40000 if not j else 21000)*(1+move))/(10 if j else 1)
            ask=round(bid+(.1 if j else 1),2)
            mid=(bid+ask)/2
            size=4 if not j else 40
            if hour%55==9 and i==50:
                size=.0002
            ratio=sin(k/88+j+1.65)
            oi=100_000+250*sin(k/70+j)
            volume=8e8+3e7*sin(k/240)
            oracle=mid*(1+ratio*.0001)
            levels=round(size*(1+ratio*.5),4),round(size*(1-ratio*.5),4)
            books[c]=dict(t=when-115,decimals=4 if j else 5,mark=mid,oracle=oracle,
                          bids=[[bid,levels[0]]],asks=[[ask,levels[1]]],oi=oi,volume=volume,funding=.00001)
            markets[c]=dict(mid=mid,mark=mid,oracle=oracle,imbalance=ratio*.5,
                            spread_bps=(ask-bid)*10000/mid,block=None,funding=.00001,
                            volume=volume,oi=oi,liquidations=None if hour%13==0 else
                            dict(long=5000,short=5000+1000*ratio))
        frames.append(dict(t=when,books=books,markets=markets,guard=False))
    source=dict(start=t,inputs=digest(frames),count=len(frames),issue=False,
                after=[0,0,0,t+HOUR+30_000])
    return source,frames


def exercise(n,output=None):
    cfg=fixture()
    check(0<n<=score.LENGTH,'invalid rehearsal length')
    started=monotonic()
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        study.log.publish(root/'enrollment.json',dict(study=cfg['id'],created=cfg['start']-MINUTE,
                                                    trial=cfg['trial']))
        ledger=study.Ledger(cfg)
        for j in range(n+1):
            cut=cfg['start']+j*HOUR
            clock=lambda:cut+45_000
            status=lambda:dict(trial=cfg['trial'],policy=cfg['policy'],paused=False,through=cut+30_000)
            study.record(root,ledger,clock,fake,status)
            if j==alpha.CALIBRATION or j in (alpha.CALIBRATION+24*d for d in score.MILESTONES):
                study.report(root,ledger,clock,False)
                ledger=study.records(root,cfg,clock())
            if j%240==0:
                print('Synthetic hours',j,'elapsed',round(monotonic()-started,1),flush=True)
        row=study.report(root,ledger,clock,False)
        receipt=study.observe(root,cfg,clock=clock,reader=fake,status=status,verify=True)
        check(receipt==row and row['report']['valid_to_date'],'failed observer recovery')
        fills=retry=0
        for event in ledger.events:
            if event['outcome']:
                for r in event['outcome']['accounts'].values():
                    fills+=sum(float(o['filled'])!=0 for o in r['orders'])
                    retry+=len(r['orders'])>2
        if output:
            output.write_bytes((root/'reports'/'Flow.html').read_bytes())
        return dict(synthetic=True,observed_hours=n,events=row['events'],hash=row['head'],
                    scored=row['report']['scored'],paired=row['report']['paired_predictions'],
                    simulated_fills=fills,recoveries=retry,
                    checkpoints=sorted(p.name for p in root.glob('review-*.json')),
                    report=digest(row['report']),paper_hours=0,approved_for_trading=False)


if __name__=='__main__':
    args=sys.argv[1:]
    if args not in ([],['full']):
        raise SystemExit('usage: python3 research/flow/flow_rehearsal.py [full]')
    result=exercise(score.LENGTH if args else 120)
    if args and PROOF.exists():
        check(PROOF.read_text()==canonical(result),'rehearsal result changed')
    print(canonical(result))

