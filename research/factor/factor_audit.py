"""Post-trade attribution. Nothing here supplies inputs to the strategies or their release criteria."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from collections import defaultdict
from decimal import Decimal as D
from math import isclose, sqrt, ceil
from statistics import stdev, fmean
import json
from history import DAY, HOUR, BAR, EVIDENCE, load, digest
import factor_model as m
import factor_score as score
import factor_data as d
import factor_books as b
import factor_liquidity as execution
from residual_model import check

REPORT=EVIDENCE/'factor-attribution.json'
COLUMNS=('price','funding','fees','slippage','net')


def match(a,b):
    check(isclose(float(a),float(b),abs_tol=1e-6,rel_tol=1e-12),'unreconciled statement')


def number(v):
    x=D(str(v))
    check(x.is_finite(),'invalid money')
    return x


def signed(book):
    return dict(**book,net=sum(book.values()))


def aggregate(days):
    out={}
    for leg in ['btc','short']:
        out[leg]={k:sum(row[leg][k] for row in days) for k in COLUMNS}
    out['total']={k:sum(out[leg][k] for leg in ['btc','short']) for k in COLUMNS}
    out['matched']=sum(row['matched'] for row in days)
    out['difference']=out['total']['net']-out['matched']
    out['interaction']=out['short']['net']-out['matched']
    match(out['difference'],out['btc']['net']+out['interaction'])
    return out


def split(trace,row,control):
    """Rebuild costs from executions and mark both sides with the same midnight prices."""
    curve=row['curve']
    other=control['curve']
    check(len(curve)==len(other) and len(curve)>1 and (len(curve)-1)%7==0,'bad sample length')
    start,end=curve[0]['t'],curve[-1]['t']
    match(curve[0]['equity'],10000)
    match(other[0]['equity'],10000)
    check(all(a['t']==z['t']==start+i*DAY for i,(a,z) in enumerate(zip(curve,other))),
          'unequal date ranges')
    balances={s:dict.fromkeys(COLUMNS[:-1],D(0)) for s in ('btc','short')}
    inventory=defaultdict(lambda:D(0))
    previous={leg:signed(book) for leg,book in balances.items()}
    last=start
    days=[]
    votes=[]
    for event in trace:
        t=event['t']
        check(last<=t<=end,'event clock moved')
        last=t
        kind=event['kind']
        if kind=='signal':
            votes.append(event)
        elif kind in ('fill','funding'):
            c=event['coin']
            account=balances['btc' if c=='BTC' else 'short']
            q=number(event['qty'])
            if kind=='fill':
                ref,px=number(event['ref']),number(event['px'])
                inventory[c]+=q
                check(inventory[c]>=0 if c=='BTC' else inventory[c]<=0,'wrong side of exposure')
                account['price']-=ref*q
                account['fees']-=abs(px*q)*D('.00045')*row['stress']
                account['slippage']-=q*(px-ref)
            else:
                check(q==inventory[c] and q,'wrong funding quantity')
                account['funding']-=q*number(event['rate'])*number(event['proxy'])
        elif kind=='mark' and (t==start+DAY*(len(days)+1) and t<end):
            current={leg:dict(book) for leg,book in balances.items()}
            for c,q in inventory.items():
                current['btc' if c=='BTC' else 'short']['price']+=q*number(event['prices'][c])
            previous=settle(days,previous,current,curve,other)
        else:
            check(kind in ('mark','control'),'unknown trade record')
    check(last==end and not any(inventory.values()) and len(days)==len(curve)-2,'missing close')
    settle(days,previous,balances,curve,other)
    check(len(days)==7*len(votes),'wrong decision count')
    weeks=[]
    for i,e in enumerate(votes):
        a=i*7
        check(e['t']==curve[a]['t']+(1+row['delay'])*BAR and e['name']==m.NAME,'wrong signal')
        piece=aggregate(days[a:a+7])
        match(piece['total']['net'],curve[a+7]['equity']-curve[a]['equity'])
        weeks.append(dict(t=curve[a]['t'],id=e['id'],veto=e['veto'],**piece))
    sums=aggregate(days)
    for key,field,factor in [('price','price_pnl',1),('funding','funding',1),
                             ('fees','fees',-1),('slippage','slippage',-1),('net','net',10000)]:
        match(sums['total'][key],row[field]*factor)
        for side in ('btc','short'):
            attr={'price':'gross','slippage':'slip'}.get(key,key)
            match(sums[side][key],sum(r[attr] for c,r in row['assets'].items()
                                     if (c=='BTC')==(side=='btc'))*min(1,factor))
    match(sums['matched'],control['net']*10000)
    return dict(weeks=weeks,totals=sums)


def settle(days,previous,balances,curve,other):
    i=len(days)
    day=dict(matched=other[i+1]['equity']-other[i]['equity'])
    current={}
    for leg,b in balances.items():
        new=current[leg]=signed(b)
        day[leg]={k:float(new[k]-previous[leg][k]) for k in COLUMNS}
    match(sum(day[leg]['net'] for leg in current),curve[i+1]['equity']-curve[i]['equity'])
    days.append(day)
    return current


def screen_check(raw):
    """Compare the separate closing-price and volume sources at the daily screen."""
    screen=load(d.VOLUME)['rows']
    result={}
    for c,rows in raw['candles'].items():
        by_day=defaultdict(list)
        for r in rows:
            if d.RANK_START<=r['t']<d.RANK_END:
                by_day[r['t']//DAY*DAY].append(r)
        dc,dv=[],[]
        for r in screen[c]:
            day=by_day[r['t']]
            if len(day)==6:
                dc.append(abs(float(r['c'])/day[-1]['c']-1))
                dv.append(abs(float(r['v'])-sum(x['v'] for x in day))/max(float(r['v']),1))
        result[c]=dict(days=len(dc),close_max=max(dc,default=None),volume_max=max(dv,default=None),
                       close_differences=sum(x>1e-9 for x in dc),volume_differences=sum(x>1e-9 for x in dv))
    return result


def funding_check(panel,trace,coverage):
    """Change only funding valuation, holding quantities and execution prices fixed."""
    index={(r['t'],c):r for c,series in panel.items() for r in series}
    bad={(x['hour'],x['coin']) for x in coverage['conflicts']}
    held=[]
    totals=dict.fromkeys(['minimum','open','close','maximum'],D(0))
    for e in trace:
        if e['kind']!='funding':
            continue
        t,c=e['t'],e['coin']
        r=index[((t-1)//BAR*BAR,c)]
        check(r['c']==e['proxy'] and r['rates'][(t-r['t'])//HOUR-1]==e['rate'],'wrong proxy')
        amount=-number(e['qty'])*number(e['rate'])
        if (t,c) in bad:
            held.append(dict(t=t,coin=c,quantity=e['qty'],capped=e['usd']))
        lo,hi=sorted(amount*number(r[k]) for k in 'hl')
        totals['minimum']+=lo
        totals['maximum']+=hi
        totals['open']+=amount*number(r['o'])
        totals['close']+=amount*number(r['c'])
    return dict(**{k:float(v) for k,v in totals.items()},conflicts_held=held)


def benchmark_inputs(raw,signals):
    """Inspect the only control that uses the settlement at the cut-off as an input."""
    from breadth_funding import ranking
    from breadth import FUND
    rates={c:{(x['time']+HOUR//2)//HOUR*HOUR:number(x['fundingRate']) for x in series}
           for c,series in raw['rates'].items()}
    timestamps={(c,(x['time']+HOUR//2)//HOUR*HOUR):x['time']
                for c,series in raw['rates'].items() for x in series}
    usable=late=latest=0
    reports=[]
    for signal in signals:
        if not signal['usable']:
            continue
        usable+=1
        t=signal['asof']
        names=signal['base']['eligible']
        stamps=[timestamps[c,t] for c in names]
        latest=max(latest,max(stamps)-t)
        late+=max(stamps)>t
        signed=ranking(t,names,rates,'signed')
        check(signed==signal['policies'][FUND],'funding comparator changed')
        # Removing the final settlement for all contracts leaves a common 167-hour window.
        prior={c:{h:rates[c][h] if h<t else D(0)
                  for h in range(t-7*DAY+HOUR,t+HOUR,HOUR)} for c in names}
        original=ranking(t,names,rates,'reported')
        shorter=ranking(t,names,prior,'signed')
        if original!=signed or shorter!=signed:
            reports.append(dict(t=t,registered=signed,reported=original,without_last=shorter))
    return dict(usable=usable,arrived_after_label=late,latest_ms=latest,details=reports,
                reported_changes=sum(e['reported']!=e['registered'] for e in reports),
                truncated_changes=sum(e['without_last']!=e['registered'] for e in reports))


def downside(row,btc):
    """Descriptive daily risk. Keep dates with no exposure in the distribution."""
    r=row['daily']
    curve=row['curve']
    check(len(curve)==1+len(r) and len(btc)==len(r)>1,'misaligned risk dates')
    groups={'up':[],'down':[],'unchanged':[]}
    for i,x in enumerate(btc):
        move=curve[i+1]['equity']-curve[i]['equity']
        match(r[i]*curve[i]['equity'],move)
        groups['up' if x>0 else 'down' if x<0 else 'unchanged'].append(move)
    n=ceil(len(r)*.05)
    return dict(volatility=stdev(r)*sqrt(365),worst=min(r),tail_days=n,
                tail_mean=fmean(sorted(r)[:n]),by_btc={k:dict(days=len(v),net=sum(v))
                for k,v in groups.items()})


def bind():
    study=json.loads(d.SCORE.read_text())
    r=study['result']
    events=load(d.EVENTS)
    raw,coverage=d.read()
    dev=json.loads(score.DEV.read_text())
    pick=d.selected()
    check(r['phase'] in ('scored','diagnostic') and r['selection']==pick['id'] and
          digest(events)==r['decisions'] and r['source']==digest(raw) and
          r['coverage']==digest(coverage) and r['start']==score.window(coverage) and
          r['phase']==('scored' if coverage['valid'] else 'diagnostic') and
          study['lock']==dev['lock']==score.locked()['id'] and study['development']==digest(dev),
          'stale trial data')
    panel=score.panel(raw,pick['selection'],r['start'])
    calendar,proof=score.calendar(panel)
    check(r['forecast_audit']==proof and list(calendar.values())==events['signals'] and
          r['market']==digest(panel) and r['benchmark']==score.benchmark(panel),'changed forecast')
    tests=score.assess(r['rows'],r['omissions'],pick['selection']['assets'],coverage['valid'])
    check(all(r[k]==v for k,v in tests.items()),'changed verdict')
    detail={}
    for label,tab in r['rows'].items():
        row=tab[m.NAME]
        trace=events['events'][label]
        check(digest(trace)==row['trace'],'changed candidate record')
        votes=[x for x in trace if x['kind']=='signal']
        check(all(e['id']==s['id'] and e['weights']==s['policies'][m.NAME] for e,s in
                  zip(votes,events['signals'],strict=True)),'unmatched forecast')
        split_row=split(trace,row,tab[m.MATCH])
        comparison=funding_check(panel,trace,coverage)
        match(comparison['close'],row['funding'])
        risk={k:downside(tab[k],r['benchmark']) for k in (m.NAME,m.MATCH,m.DOLLAR)}
        detail[label]=dict(**split_row,valuation=comparison,risk=risk)
    report=dict(score=digest(study),screen=screen_check(raw),scenarios=detail,
                timing=benchmark_inputs(raw,events['signals']),
                approved_for_trading=False,paper_hours=0)
    if REPORT.exists():
        check(report==json.loads(REPORT.read_text()),'changed attribution')
    else:
        d.write_once(REPORT,report)
    return report,r,events['signals'],coverage,dev


def receipts(decisions):
    audit=json.loads(b.REPORT.read_text())
    tape=b.checked()
    orders=load(b.ORDERS)
    check(audit['decisions']==decisions and audit['lock']==execution.locked()['id'] and
          audit['tape']==digest(tape) and audit['traces']==digest(orders) and
          len(orders)==audit['audit_paths'] and audit['windows']==len(tape['windows']) and
          not any(audit[k] for k in ('orders_sent','approved_for_trading','paper_hours')),
          'unbound order data')
    for depth in b.DEPTHS:
        subset=[x for x in orders if x['depth']==depth]
        check(execution.summary(subset)==audit['results'][str(depth)],'changed execution totals')
    return audit,tape,orders


if __name__=='__main__':
    a,r,_,_,_=bind()
    print('Reconciled',len(r['benchmark']),'days across',len(a['scenarios']),'scenarios')
    for name,row in a['scenarios'].items():
        print(name,row['totals']['total']['net'],
              'BTC',row['totals']['btc']['net'],'sizing',row['totals']['interaction'])
