"""Verify the separate daily downloads, forecast evaluation and attribution ledger offline."""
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
from decimal import Decimal
import json
from math import fsum, isclose
from statistics import fmean

import squeeze_data as d
import squeeze_model as m
import squeeze_score as score
from history import BAR, DAY, EVIDENCE, load, digest
from residual_model import check

DAILY=EVIDENCE/'squeeze-daily.json.gz'
REPORT=EVIDENCE/'squeeze-audit.json'


def near(a,b):
    check(isclose(a,b,rel_tol=1e-11,abs_tol=1e-7), 'numeric reconciliation failed')


def aggregate(rows):
    check(len(rows)==6 and rows[0]['t']%DAY==0 and all(
        row['t']==rows[0]['t']+i*BAR for i,row in enumerate(rows)), 'wrong daily interval')
    return [Decimal(str(rows[0]['o'])),max(Decimal(str(r['h'])) for r in rows),
            min(Decimal(str(r['l'])) for r in rows),Decimal(str(rows[-1]['c'])),
            sum(Decimal(str(r['v'])) for r in rows)]


def reconcile(daily,raw,screen,names):
    check(daily['assets']==names and set(daily['candles'])==set(names)==set(raw['candles'])
          and daily['cuts']==[d.RANK_START,d.TEST,d.END], 'daily markets or dates changed')
    fields='ohlcv'
    grid=list(range(d.RANK_START,d.END,DAY))
    diff=[]
    for c in names:
        candles=daily['candles'][c]
        check([r[0] for r in candles]==grid and len(raw['candles'][c])==6*d.DAYS,
              'incomplete cross-check')
        lookup={r['t']:r for r in screen['rows'][c]}
        check(sorted(lookup)==grid[:28] and len(screen['rows'][c])==28,
              'screen not complete')
        for (t,*values) in candles:
            actual=list(map(Decimal,values))
            check(len(actual)==5 and all(v.is_finite() for v in actual) and
                  0<actual[2]<=min(actual[0],actual[3])<=max(actual[0],actual[3])<=actual[1]
                  and actual[4]>=0, 'bad daily candle')
            if t<d.START:
                compare={k:Decimal(str(lookup[t][k])) for k in 'cv'}
            else:
                j=(t-d.START)//BAR
                part=raw['candles'][c][j:j+6]
                check(part[0]['t']==t,'day boundary mismatch')
                compare=dict(zip(fields,aggregate(part),strict=True))
            for k,v in compare.items():
                x=actual[fields.index(k)]
                if v!=x:
                    diff.append(dict(coin=c,t=t,field=k,daily=str(x),original=str(v)))
    return dict(screen=28*len(names),resampled=d.DAYS*len(names),differences=diff,
                exact=not diff)


def outcomes(raw,signals,observations):
    eligible={(s['asof'],c) for s in signals if len(s['eligible'])>=4 and
              s['asof']+7*DAY+BAR<d.END for c in s['eligible']}
    index={(r['cutoff'],r['coin']):r for r in observations['rows']}
    check(set(index)==eligible and len(index)==len(observations['rows'])==observations['n'],
          'missing or duplicated evaluation')
    features={s['asof']:s for s in signals}
    for (t,c),r in index.items():
        s=features[t]
        j=(t+BAR-d.START)//BAR
        left,right=(raw['candles'][c][i] for i in (j,j+42))
        check(left['t']==t+BAR and r['end']==right['t']==t+BAR+7*DAY and
              r['p']==s['probability'][c] and r['base']==s['base'] and
              r['skipped']==(r['p']>=1/3) and r['up']==int(
                  Decimal(str(right['o']))>=Decimal('1.05')*Decimal(str(left['o']))),
              'wrong probability, decision or outcome')
        near(r['change'],right['o']/left['o']-1)
        near(r['loss'],(r['up']-r['p'])**2)
        near(r['reference'],(r['up']-r['base'])**2)
    for sample,predicate in ((observations,lambda r:True),
            (observations['skipped'],lambda r:r['skipped']),
            (observations['kept'],lambda r:not r['skipped'])):
        group=[r for r in index.values() if predicate(r)]
        check(len(group)==sample['n'],'wrong subgroup size')
        for metric,key in [('loss','loss'),('reference','reference'),('mean','p'),('rate','up')]:
            if group:
                near(sample[metric],fmean(r[key] for r in group))
            else:
                check(sample[metric] is None,'fabricated average')
    return dict(weeks=len({t for t,c in index}),scored=len(index),rallies=sum(r['up'] for r in index.values()),
                skipped_rallies=sum(r['up'] for r in index.values() if r['skipped']))


def attribution(table,changes):
    results={}
    for name in (m.NAME,m.MATCH,m.SHORT):
        row=table[name]
        net=fsum(r['net'] for r in row['episodes'])
        near(net,row['net']*10000)
        near(net,row['cash_ledger']['net_usd'])
        near(net,row['curve'][-1]['equity']-10000)
        near(net,fsum(a['net'] for a in row['assets'].values()))
        check(row['trades']==len(row['episodes']),'episode count')
        if row['trades']:
            near(net/row['trades'],row['expectancy'])
        results[name]=net
    near(results[m.NAME]-results[m.MATCH],changes['selection']['net'])
    near(results[m.MATCH]-results[m.SHORT],changes['sizing']['net'])
    for k,v in changes['total'].items():
        near(changes['selection'][k]+changes['sizing'][k],v)
    return results


def report():
    raw,coverage=d.read()
    lock=score.locked()
    record=json.loads(d.SCORE.read_text())
    r=record['result']
    events=load(d.EVENTS)
    daily=load(DAILY)
    sel=d.selected()['selection']
    check(record['lock']==lock['id']==daily['lock'] and
          lock['t']<=raw['started']<=raw['frozen'] and lock['t']<=daily['t']<=daily['ended'] and
          r['source']==digest(raw) and r['coverage']==digest(coverage) and
          not r['approved_for_trading'] and r['paper_hours']==0,'mismatched archive')
    common=dict(lock=lock['id'],daily=digest(daily),score=digest(record),
                complete=coverage['complete'],approved_for_trading=False)
    if not coverage['complete']:
        check(not events and r['phase']=='incomplete' and not r['passes_screen'],'incomplete study')
        return common
    candles=reconcile(daily,raw,load(d.VOLUME),sel['assets'])
    signals=events['signals']
    check(digest(events)==r['decisions'] and [s['asof'] for s in signals]==list(
          range(d.TEST,d.END,7*DAY)) and len({s['train'] for s in signals})==52,'signal sequence')
    forecasts=outcomes(raw,signals,r['forecasts'])
    disputed={(row['coin'],row['hour']) for row in coverage['conflicts']}
    trace={}
    for label,_,_ in d.CASES:
        rows=events['events'][label]
        check(digest(rows)==r['rows'][label][m.NAME]['trace'],'event integrity')
        counts=Counter(x['kind'] for x in rows)
        check(counts['signal']==52,'weekly decisions')
        trace[label]=dict(counts=dict(counts),disputed_settlements=sum(
            (e['coin'],e['t']) in disputed for e in rows if e['kind']=='funding'),
            net=attribution(r['rows'][label],r['attribution'][label]))
    check(len(r['checks'])==11 and r['passes_screen']==all(r['checks'].values()) and
          r['checks']['data']==coverage['valid'] and all(
          (test['lower'] is not None)==coverage['valid'] for test in r['tests'].values()),
          'wrong inference rule')
    return dict(**common,candles=candles,forecasts=forecasts,trace=trace)


def run():
    summary=report()
    if REPORT.exists():
        check(json.loads(REPORT.read_text())==summary,'changed cross-check')
    else:
        d.write_once(REPORT,summary)
    print('Daily discrepancies',len(summary.get('candles',{}).get('differences',[])),
          'forecast audit',summary.get('forecasts'))


if __name__=='__main__':
    run()
