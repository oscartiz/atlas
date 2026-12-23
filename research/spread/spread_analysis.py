"""Reconcile market contributions for each week of the sealed funding study."""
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
from math import fsum

from history import EVIDENCE,canonical,digest,load
from residual_model import check
import spread_data as d
import spread_engine as e

PATH=EVIDENCE/'spread-breakdown.json'


def same(actual,expected,reason):
    check(abs(actual-expected)<1e-6,reason)


def weeks(events,points,result):
    """Mark changes accrue to existing inventory. Group only at a recorded signal."""
    names=list(d.LOTS)[1:]
    quantities={c:0. for c in names}
    prior={}
    equity=10000.
    out=[]
    current=None
    fields=('price','funding','fees','slippage','net')

    def close(t,eq):
        current.update(until=t,closing=eq)
        rows=current['markets']
        for item in rows.values():
            item['net']=item['price']+item['funding']-item['fees']-item['slippage']
        for k in fields:
            current[k]=fsum(x[k] for x in rows.values())
        same(current['net'],eq-current['opening'],'decision cash flows disagree')
        out.append(current)

    for x in events:
        t,kind=x['t'],x['kind']
        if current and 'held' not in current and t>current['t']:
            current['held']={c:qty*prior[c] for c,qty in quantities.items()}
        if kind=='signal':
            if current:
                close(t,equity)
            p=points[len(out)]
            check(x['name']==e.NAME and x['id']==p['id'] and x['weights']==p['policies'][e.NAME]
                  and t==p['asof']+(1+result['delay'])*e.INTERVAL,'wrong weekly forecast')
            markets={c:dict(price=0.,funding=0.,fees=0.,slippage=0.,fills=0) for c in names}
            current=dict(t=t,opening=equity,markets=markets,signal=p['id'],veto=x['veto'])
        elif kind=='mark':
            if current:
                for c,qty in quantities.items():
                    current['markets'][c]['price']+=qty*(x['prices'][c]-prior[c])
            equity=x['equity']
            prior=x['prices']
        elif kind=='funding':
            c=x['coin']
            same(x['qty'],quantities[c],'unexpected funded quantity')
            current['markets'][c]['funding']+=x['usd']
        elif kind=='fill':
            c=x['coin']
            m=current['markets'][c]
            same(x['ref'],prior[c],'wrong valuation before trade')
            quantities[c]+=x['qty']
            m['fees']+=x['fee']
            m['slippage']+=x['slip']
            m['fills']+=1
        else:
            check(kind=='control','unrecognized event')
    check(current and len(out)+1==len(points) and all(abs(q)<1e-8 for q in quantities.values()),
          'missing observations or terminal inventory')
    close(events[-1]['t'],equity)
    for k in fields:
        target=result['net']*10000 if k=='net' else result['price_pnl' if k=='price' else k]
        same(fsum(row[k] for row in out),target,'unexplained '+k)
    for c in names:
        same(fsum(row['markets'][c]['net'] for row in out),result['assets'].get(c,{}).get('net',0),
             'episode and weekly attribution differ')
    return out


def read():
    _,meta=d.read()
    row=json.loads(d.REPORT.read_text())
    result=row['result']
    events=load(d.EVENTS)
    check(row['id']==digest([row['time'],result]) and row['time']>=meta['frozen']
          and result['lock']==meta['lock'] and result['history']==meta['source']
          and result['coverage']==digest(meta) and result['trace']==digest(events)
          and not result['approved_for_trading'] and not result['credited_paper_hours'],
          'unexpected primary evidence')
    return row,events


def breakdown(row,events):
    r=row['result']
    output={}
    if 'paths' in r:
        base=r['paths'][e.NAME]
        for k,trace in events['traces'].items():
            check(digest(trace)==base[k]['trace'],'changed scenario')
            weekly=weeks(trace,events['signals'],base[k])
            active=[v for v in weekly if any(abs(q)>1e-9 for q in v['held'].values())]
            output[k]=dict(weeks=weekly,active=len(active),wins=sum(v['net']>0 for v in active),
                           price_wins=sum(v['price']>0 for v in active),
                           funding_wins=sum(v['funding']>0 for v in active),
                           vetoes=sum(v['veto'] for v in weekly))
    return dict(record=row['id'],scenarios=output,approved_for_trading=False)


def run():
    record,events=read()
    output=breakdown(record,events)
    if PATH.exists():
        check(json.loads(PATH.read_text())==output,'attribution changed')
    else:
        with PATH.open('x') as f:
            f.write(canonical(output))
    for name,v in output['scenarios'].items():
        print(name,{k:r for k,r in v.items() if k!='weeks'})
    return output


if __name__=='__main__':
    run()
