"""Keep every published historical rate while isolating conflicts with the documented cap.

This program is separate from the installed feed. It cannot request account data or orders.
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
from datetime import datetime,UTC
from decimal import Decimal as D
import json
import sys
import time

from history import BAR,HOUR,ROOT,EVIDENCE,now,load,save,write,digest,canonical,require_grid
import market
import mix_inputs as spec
import residual_search as past
from residual_model import check


AMEND = EVIDENCE/'mix-exception-plan.json'
RAW = EVIDENCE/'mix-reported.json.gz'
RECEIPT = EVIDENCE/'mix-reported-coverage.json'
INCIDENT = EVIDENCE/'mix-comp-check.json'
PUBLIC = ROOT.parents[1]/'work'/'mix-public'
CONFLICT = 1743494400000
LIMIT = D('.005')


def amendment():
    return dict(original=spec.registered()['id'], code=past.fingerprint(['mix_quarantine.py']),
        incident=digest(json.loads(INCIDENT.read_text())), conflict=CONFLICT,
        cause='The original collector rejected an hourly COMP rate of -0.0085144476 in training. Daily total from a separate connector agreed. No return path or post-incident funding was examined before this recording.',
        sources='Use the completed pages of the original collection. Request the full unaggregated response for the affected and subsequent pages. Never replace any contract or invent a missing rate.',
        primary='Strict 78-week test fails input validation. Suppress its inference and qualification. Preserve every exceptional published value and timestamp. No changes to the installed live or paper data checks.',
        diagnostic='Compute all original paths at the documented cap in the observed direction. Rerun learning and all candidate cost and timing paths with exceptional observations set to zero and to the opposite cap. Show published-rate sensitivity where verifiable. No claim that any assumed cash flow settled.',
        additional='Separately score exactly the last 52 weeks on the same eight instruments. Discard all expert states, cash and labels from the first 26 weeks. Reinitialize learning on 22 June 2025 and measure from 21 December 2025 through 20 December 2026 exclusive. Consume no funding before 15 June 2025 01 UTC. Do not issue a clean comparison if this span has a cap conflict or a missing record.',
        gates='Same model, costs, eleven controls, full omissions, timing, stress and attribution as registered. Require two of two positive 26-week blocks on the shorter comparison. The new calendar is a data-quality amendment. No original pass, no production promotion and no paper credit.')


def lock():
    check(not any(p.exists() for p in (AMEND,INCIDENT,RAW,RECEIPT,spec.RESULT,spec.LOCK,
                                       spec.HISTORY,PUBLIC,spec.PREVIOUS)),'existing exception study')
    source=load(ROOT.parents[1]/'work'/'mix-rate-inspection.json.gz')
    rows=[x for x in source['rows'] if x['time']//(24*HOUR)==CONFLICT//(24*HOUR)]
    check(len(rows)==24 and sum(D(x['fundingRate']) for x in rows)==D('-.0243132596') and
          any(x['time']==CONFLICT+75 and D(x['fundingRate'])==D('-.0085144476') for x in rows),
          'unexpected funding issue')
    record=dict(observed=source['t'],source='Hyperliquid fundingHistory',coin='COMP',rows=rows,
                daily_check=dict(date='2025-04-01',source='Hyperliquid data daily aggregate',
                                 funding_rate='-0.0243132596',n_events=24))
    with INCIDENT.open('x') as f:
        f.write(canonical(record))
    study=amendment()
    t=now()
    with AMEND.open('x') as f:
        f.write(canonical(dict(t=t,plan=study,id=digest([t,study]))))
    print('Data exception',registered()['id'])


def registered():
    a=json.loads(AMEND.read_text())
    check(a['plan']==amendment() and a['id']==digest([a['t'],a['plan']]) and
          a['t']>=json.loads(INCIDENT.read_text())['observed']>spec.registered()['time'],
          'altered exception rule')
    return a


def decode(rows,c,a,b):
    result=[]
    unusual=[]
    for x in rows:
        t=(market._time(x['time'])+HOUR//2)//HOUR*HOUR
        value=D(x['fundingRate'])
        check(a<t<=b and x['coin']==c and value.is_finite() and abs(value)<=D(1),
              'invalid or unbounded public observation')
        if abs(value)>LIMIT:
            unusual.append(dict(t=t,reported=x))
        result.append(dict(t=t,rate=float(value)))
    require_grid(result,a+HOUR,b+HOUR,HOUR,c)
    return result,unusual


def collect():
    lock=registered()
    check(not any(f.exists() for f in (RAW,RECEIPT,spec.HISTORY,spec.RESULT)), 'data already saved')
    begin=json.loads((spec.PAGES/'begin.json').read_text())
    check(begin['lock']==lock['plan']['original'] and
          spec.registered()['time']<=begin['time']<=lock['t'],'unknown original collection')
    slots=load(spec.PAGES/'meta.gz')
    check([[m['name'],m['szDecimals'],i,bool(m.get('isDelisted'))] for i,m in enumerate(slots[:37])]
          ==json.loads(spec.UNIVERSE.read_text())['slots'],'metadata change')
    PUBLIC.mkdir(exist_ok=True)
    receipt=PUBLIC/'resumed.json'
    if not receipt.exists():
        check(not any(PUBLIC.iterdir()),'unregistered raw pages')
        write(receipt,canonical(dict(lock=lock['id'],t=now())).encode())
    resumed=json.loads(receipt.read_text())
    check(resumed['lock']==lock['id'] and resumed['t']>=lock['t'],'bad resumption')
    budget=spec.PAGES/'requests.json'
    def reserve(weight):
        check(weight==45,'unexpected public request')
        while True:
            t=now()
            rows=[x for x in json.loads(budget.read_text()) if t-x[0]<61000]
            if sum(w for _,w in rows)+weight<=950:
                write(budget,canonical([*rows,(t,weight)]).encode())
                return
            time.sleep(max(.05,(rows[0][0]+61020-t)/1000))
    names=list(spec.LOTS)[1:]
    events={c:{} for c in names}
    alerts=[]
    previous=market._reserve
    market._reserve=reserve
    try:
        for a in range(past.RATES,past.END,480*HOUR):
            b=min(a+480*HOUR,past.END)
            for c in names:
                name=f'{c}-{a}.gz'
                if (spec.PAGES/name).exists():
                    page=load(spec.PAGES/name)
                    check(all(abs(x['rate'])<=.005 for x in page),'unexpected prior exception')
                else:
                    path=PUBLIC/name
                    if not path.exists():
                        save(path,market._info(dict(type='fundingHistory',coin=c,
                             startTime=a+HOUR//2,endTime=b+HOUR//2)))
                    page,flags=decode(load(path),c,a,b)
                    alerts.extend(flags)
                require_grid(page,a+HOUR,b+HOUR,HOUR,c)
                events[c].update({x['t']:x['rate'] for x in page})
            print(datetime.fromtimestamp(b/1000,UTC).date(),sum(len(v) for v in events.values()),
                  'rates,',len(alerts),'outside cap',flush=True)
    finally:
        market._reserve=previous
    day=json.loads(INCIDENT.read_text())
    check(all(events['COMP'][r['time']//HOUR*HOUR]==float(r['fundingRate']) for r in day['rows']),
          'published page changed since anomaly')
    data={'BTC':past.development()['BTC']}
    for c in names:
        data[c]=load(spec.PAGES/(c+'.gz'))
        require_grid(data[c],past.START,past.END,BAR,c)
        for candle in data[c]:
            t=candle['t']
            candle['rates']=[events[c][t+j*HOUR] for j in range(1,5)] if t>=past.RATES else []
    record=dict(original=begin,amendment=lock['id'],resumed=resumed['t'],frozen=now(),
                data=digest(data),exceptions=alerts,
                counts={c:[len(data[c]),sum(len(b['rates']) for b in data[c])] for c in data})
    save(RAW,data)
    write(RECEIPT,canonical(record).encode())
    print('Preserved full history',record['data'])


def read():
    a=registered()
    data=load(RAW)
    record=json.loads(RECEIPT.read_text())
    check(record['amendment']==a['id'] and record['original']['lock']==a['plan']['original'] and
          spec.registered()['time']<=record['original']['time']<=a['t']<=record['resumed']<=record['frozen']
          and record['data']==digest(data) and set(data)==set(spec.LOTS)
          and data['BTC']==past.development()['BTC'],'source identity failure')
    check(record['counts']=={c:[past.DAYS*6,(past.END-past.RATES)//HOUR] for c in data},
          'wrong input totals')
    alerts={(a['reported']['coin'],a['t']):float(a['reported']['fundingRate']) for a in record['exceptions']}
    check(len(alerts)==len(record['exceptions']) and alerts.get(('COMP',CONFLICT))==-.0085144476,
          'missing original funding conflict')
    for alert in record['exceptions']:
        x=alert['reported']
        check((x['time']+HOUR//2)//HOUR*HOUR==alert['t'] and
              LIMIT<abs(D(x['fundingRate']))<=1,'bad exception clock')
    actual={(c,b['t']+i*HOUR):v for c,bars in data.items() for b in bars
            for i,v in enumerate(b['rates'],1) if abs(v)>.005}
    check(alerts==actual,'unaccounted funding exception')
    return {c:data[c] for c in spec.LOTS}


if __name__=='__main__':
    if sys.argv[1:]==['record']:
        lock()
    elif sys.argv[1:]==['collect']:
        collect()
    elif not sys.argv[1:]:
        print('Public records verified',digest(read()))
    else:
        raise SystemExit('use record, collect or no arguments')
