"""Post-study coverage and forecast diagnostics. No execution paths and no altered targets."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from collections import Counter
from decimal import Decimal as D
import json
from statistics import fmean

import squeeze_data as d
import squeeze_audit as audit
from history import EVIDENCE, DAY, BAR, load, digest
from residual_model import check

OUT=EVIDENCE/'squeeze-diagnostic.json'
MINIMUM=2_000_000
REQUIRED=4


def stats(rows):
    if not rows:
        return dict(n=0,loss=None,reference=None,rate=None,mean=None,change=None,rallies=0)
    return dict(n=len(rows),loss=fmean((r['p']-r['up'])**2 for r in rows),
                reference=fmean((r['base']-r['up'])**2 for r in rows),
                rate=fmean(r['up'] for r in rows),mean=fmean(r['p'] for r in rows),
                change=fmean(r['change'] for r in rows),rallies=sum(r['up'] for r in rows))


def summarize(rows):
    return dict(**stats(rows),high=stats([x for x in rows if x['p']>=1/3]),
                low=stats([x for x in rows if x['p']<1/3]))


def diagnose(data,signals):
    names=sorted(data)
    dates=list(range(d.TEST,d.END,7*DAY))
    check(len(names)==8 and [s['asof'] for s in signals]==dates,'wrong cohort')
    weeks=[]
    predictions=[]
    for i,signal in enumerate(signals):
        t=signal['asof']
        k=(t-d.START)//BAR
        check(set(signal['probability'])==set(names),'missing forecast')
        volume={}
        for c in names:
            bars=data[c][k-42:k]
            check([r['t'] for r in bars]==list(range(t-7*DAY,t,BAR)),'bad input window')
            volume[c]=float(sum(D(str(r['c']))*D(str(r['v'])) for r in bars)/7)
        eligible=[c for c in names if volume[c]>=MINIMUM]
        fourth=sorted(volume.values())[-REQUIRED]
        check(eligible==signal['eligible'] and len(eligible)<REQUIRED and
              all(not w for w in signal['policies'].values()), 'expected a blocked basket')
        week=dict(t=t,count=len(eligible),volume=volume,fourth=fourth,
                  gap=MINIMUM-fourth,base=signal['base'],p=signal['probability'],
                  train=signal['count'],id=signal['id'],moves={})
        weeks.append(week)
        if i==len(dates)-1:
            continue
        for c in names:
            left,right=data[c][k+1],data[c][k+43]
            check(left['t']==t+BAR and right['t']==t+7*DAY+BAR,'invalid forecast interval')
            start,stop=D(str(left['o'])),D(str(right['o']))
            change=float(stop/start-1)
            week['moves'][c]=change
            p=signal['probability'][c]
            check(0<=p<=1 and 0<=signal['base']<=1,'invalid probability')
            predictions.append(dict(coin=c,cutoff=t,p=p,base=signal['base'],change=change,
                                    up=int(stop>=start*D('1.05')),liquid=c in eligible))
    counts=Counter(str(x['count']) for x in weeks)
    track={c:dict(weeks=sum(w['volume'][c]>=MINIMUM for w in weeks),
                   peak=max(w['volume'][c] for w in weeks)) for c in names}
    closest=max(range(len(weeks)),key=lambda j:weeks[j]['fourth'])
    return dict(weeks=weeks,closest=closest,histogram=dict(counts),contracts=track,
                all=summarize(predictions),liquid=summarize([r for r in predictions if r['liquid']]),
                predictions=predictions)


def diagnostic():
    raw,coverage=d.read()
    record=json.loads(d.SCORE.read_text())
    r=record['result']
    check(json.loads(audit.REPORT.read_text())==audit.report() and coverage['valid'] and
          r['forecasts']['n']==0 and not r['passes_screen'] and
          not r['approved_for_trading'] and all(not x['trades'] and x['net']==0
          for table in r['rows'].values() for x in table.values()), 'not the zero-trade case')
    events=load(d.EVENTS)
    result=diagnose(raw['candles'],events['signals'])
    check(result['all']['n']==408 and len(result['weeks'])==52,'wrong forecast count')
    return dict(original=digest(record),phase='post hoc diagnostic',approved_for_trading=False,
                paper_hours=0,registered_forecasts=0,threshold=MINIMUM,required=REQUIRED,**result)


def run():
    r=diagnostic()
    if OUT.exists():
        check(json.loads(OUT.read_text())==r,'changed diagnostic')
    else:
        d.write_once(OUT,r)
    print('Full panel',r['all']['n'],'liquid calls',r['liquid']['n'],'qualifying baskets',0)


if __name__=='__main__':
    run()
