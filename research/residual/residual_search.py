"""Fixed, finite discovery on previously observed markets. No execution authority."""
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
from math import log,sqrt
from statistics import fmean,stdev
import json
import sys

import basket_data as bd
import funding_transfer as transfer
import residual_model as model
from residual_engine import simulate
from history import BAR,DAY,ROOT,EVIDENCE,digest,now,canonical,load,require_grid,write
from residual_model import check

END=bd.END
DAYS=798
FIRST=70
START=END-DAYS*DAY
TEST=START+FIRST*DAY
RATES=TEST-7*DAY
KNOWN={'BTC':5,**bd.PRECISION}
FRESH={'DOGE':0,'INJ':1,'SUI':1,'kPEPE':0,'CRV':1,'LDO':1,'LINK':1,'STX':1}
STYLES=('Crossover','Multi-horizon trend','Weekly reversal','Relative momentum',
        'Funding rank','Defensive rank','Downtrends only','Reversal and carry')
FAMILY=tuple(k+suffix for k in STYLES for suffix in ('',' + BTC hedge'))
BUDGET=.12
CAP=.003
REFERENCE=('Equal long','Equal short','Simple trend','Funding spread','Dollar hedge 12','BTC 12','Cash')
SOURCE=('residual_model.py','residual_search.py','residual_engine.py','basket_sim.py','basket_model.py',
        'basket_data.py','risk.py','history.py','market.py','basket_check.py','basket_diagnostics.py',
        'residual_check.py','cohort.py','funding_transfer.py')
REG=EVIDENCE/'residual-search-plan.json'
RESULT=EVIDENCE/'residual-selection.json'


def fingerprint(names):
    return {name:sha256((ROOT/name).read_bytes()).hexdigest() for name in names}


def spec():
    return dict(created_after='First 24% gross residual trend replay on development instruments lost 2.659%.',
        code=fingerprint(SOURCE),history=fingerprint(['evidence/'+p for p in
            ('history.json.gz','funding-transfer-data.json.gz','basket-history.json.gz')]),
        seen=KNOWN,reserved=FRESH,begin=START,first=TEST,end=END,
        purpose='Exploratory selection over previously seen data. No claim of temporal independence.',
        families=list(FAMILY),controls=list(REFERENCE),gross=BUDGET,daily_vol_cap=CAP,
        sizing='Weekly inverse 56-day volatility with a 1.5% floor. Optional BTC hedge fitted from 56 returns. Never scale up to target.',
        screens=['20 or more closed positions','net positive under base and double costs and delayed entry',
            'no halt or sampled exposure breaches or impossible bar volume on any of these paths',
            'positive in at least three of four consecutive 26-week partitions at base costs',
            'net positive excluding largest profitable position'],
        selection='Best worst annualized daily Sharpe across base, double costs and a 4h weekly delay. Ties by name. Abstain if all rejected.',
        restrictions='One selection. No fresh history until the candidate is frozen. No approval, no orders.')


def registration():
    plan=json.loads(REG.read_text())
    check(plan['design']==spec() and plan['id']==digest([plan['design'],plan['time']]),'development lock changed')
    return plan


def register():
    check(not REG.exists() and not RESULT.exists(),'search already registered')
    config=spec()
    stamp=now()
    with REG.open('x') as file:
        file.write(canonical(dict(design=config,time=stamp,id=digest([config,stamp]))))
    print('Registered',registration()['id'])


def development():
    earlier=load(transfer.PRICES)['bars']
    transfer.validate(earlier)
    later=bd.read()
    data={'BTC':load()['BTC'][-DAYS*6:]}
    for c in bd.ASSETS:
        data[c]=(earlier[c]+later[c])[-DAYS*6:]
    for c,bars in data.items():
        require_grid(bars,START,END,BAR,c)
        for b in bars:
            if b['t']<RATES:
                b['rates']=[]
            else:
                check(len(b['rates'])==4 and all(abs(r)<=.005 for r in b['rates']),'incomplete funding')
    return data


def rank(values):
    """Centered average ranks from -1 to +1. Ties get equal weights."""
    vs=list(values.values())
    return {k:(sum(v>x for x in vs)-sum(v<x for x in vs))/(len(vs)-1) for k,v in values.items()}


def sign(x):
    return (x>0)-(x<0)


def allocate(sample,asof):
    fitted=model.predict(sample,asof)
    names=fitted['eligible']
    book={p:{} for p in (*FAMILY,*REFERENCE)}
    inputs={}
    if fitted['valid']:
        changes={}
        for c in ['BTC',*names]:
            rows=sample[c]
            px=[b['c'] for b in rows[5::6]]
            changes[c]=[log(p/q) for p,q in zip(px[-56:],px[-57:-1])]
            if c=='BTC':
                continue
            inputs[c]=dict(trend=sign(fmean(px[-20:])-fmean(px)),
                           vote=fmean(sign(px[-1]-px[-j-1]) for j in (7,28,56)),
                           week=log(px[-1]/px[-8]),month=log(px[-1]/px[-29]),
                           carry=-sum(sum(b['rates']) for b in rows[-42:]),
                           sigma=max(.015,stdev(changes[c])),beta=fitted['estimates'][c]['beta'])
        def ranked(field,direction=1):
            return rank({c:direction*inputs[c][field] for c in names})
        carry=ranked('carry')
        reversal=ranked('week',-1)
        styles={'Crossover':{c:v['trend'] for c,v in inputs.items()},
                'Multi-horizon trend':{c:v['vote'] for c,v in inputs.items()},
                'Weekly reversal':reversal,'Relative momentum':ranked('month'),
                'Funding rank':carry,'Defensive rank':ranked('sigma',-1),
                'Downtrends only':{c:min(v['trend'],0) for c,v in inputs.items()},
                'Reversal and carry':{c:(carry[c]+reversal[c])/2 for c in names}}
        unit=BUDGET/len(names)
        book['Equal long']={c:unit for c in names}
        book['Equal short']={c:-unit for c in names}
        book['Simple trend']={c:unit*inputs[c]['trend'] for c in names}
        book['BTC 12']={'BTC':BUDGET}
        book['Dollar hedge 12']={'BTC':BUDGET/2,**{c:-unit/2 for c in names}}
        ordered=sorted(names,key=lambda c:carry[c])
        if carry[ordered[1]]<carry[ordered[2]] and carry[ordered[-3]]<carry[ordered[-2]]:
            book['Funding spread']={c:BUDGET/4*direction for direction,side in
                                    ((-1,ordered[:2]),(1,ordered[-2:])) for c in side}
        for style,style_scores in styles.items():
            for hedge in (False,True):
                label=style+(' + BTC hedge' if hedge else '')
                raw={c:style_scores[c]/inputs[c]['sigma'] for c in names}
                if hedge:
                    raw['BTC']=-sum(raw[c]*inputs[c]['beta'] for c in names)
                # The full-strength vector sets a fixed budget. Keep unused
                # exposure in cash when the signal is weak or near a rank tie.
                norm=sum(1/inputs[c]['sigma'] for c in names)+abs(raw.get('BTC',0.))
                initial={c:w*BUDGET/norm for c,w in raw.items()}
                vol=stdev(sum(w*changes[c][j] for c,w in initial.items()) for j in range(56))
                scale=min(1.,CAP/vol) if vol else 1.
                book[label]={c:w*scale for c,w in initial.items()}
    check(all(sum(map(abs,w.values()))<=BUDGET+1e-12 for w in book.values()),'unsafe target')
    out=dict(asof=asof,last_label=asof,policies=book,inputs=inputs,source=digest(sample))
    out['id']=digest(out)[:20]
    return out


def forecast(data,first=FIRST,end=DAYS):
    check(first>=60 and end>first and all(len(b)>=6*end for b in data.values()),'invalid study period')
    return {d:allocate({c:b[(d-60)*6:d*6] for c,b in data.items()},data['BTC'][0]['t']+d*DAY)
            for d in range(first,end,7)}


def profile(data,points,name):
    from basket_diagnostics import attribution
    table=[]
    for stress,delay in ((1,0),(2,0),(1,1)):
        row,trace=simulate(data,points,name,KNOWN,FIRST,stress,delay)
        episodes,_=attribution(trace,row)
        curve=row['curve']
        periods=[curve[j+182]['equity']/curve[j]['equity']-1 for j in range(0,728,182)]
        table.append(dict(**{k:row[k] for k in ('net','trades','sharpe','drawdown','halt','breaches',
                    'fees','slippage','funding','price_pnl','volume','stress','delay')},
                    halves=periods,excluding_best=row['net']*10000-max([0.]+[x['net'] for x in episodes])))
    return table


def select(rows):
    check(set(rows)==set(FAMILY),'incomplete family')
    tests={}
    scores={}
    for name,paths in rows.items():
        base=paths[0]
        check([(p['stress'],p['delay']) for p in paths]==[(1,0),(2,0),(1,1)],'missing stress')
        tests[name]=dict(count=base['trades']>=20,net=all(p['net']>0 for p in paths),
           risk=all(not (p['halt'] or p['breaches'] or p['volume']['unsupported']) for p in paths),
           periods=sum(x>0 for x in base['halves'])>=3,concentration=base['excluding_best']>0)
        if all(tests[name].values()):
            scores[name]=min(p['sharpe'] for p in paths)
    winner=min(scores,key=lambda k:(-scores[k],k)) if scores else None
    return dict(winner=winner,checks=tests,scores=scores)


def run():
    p=registration()
    data=development()
    points=forecast(data)
    rows={name:profile(data,points,name) for name in FAMILY}
    controls={name:profile(data,points,name) for name in REFERENCE}
    initial=model.forecasts(data,FIRST,DAYS)
    original={name:profile(data,initial,name) for name in (model.NAME,*model.REFS)}
    result=dict(lock=p['id'],original=original,trials=rows,controls=controls,
                source=digest(data),predictions=digest(list(points.values())),
                approved_for_trading=False,**select(rows))
    if RESULT.exists():
        prior=json.loads(RESULT.read_text())
        check(prior['output']==result and prior['id']==digest([prior['time'],result])
              and prior['time']>=p['time'],'selection changed')
    else:
        stamp=now()
        with RESULT.open('x') as f:
            f.write(canonical(dict(output=result,time=stamp,id=digest([stamp,result]))))
    for key,series in {**rows,**controls}.items():
        print('%-38s'%key,'net / double / delay',*[round(x['net']*100,3) for x in series],
              'Sharpe',round(series[0]['sharpe'],2),'drawdown',round(series[0]['drawdown']*100,2),
              'eligible',key in result['scores'])
    print('Selection',result['winner'])
    return result


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif sys.argv[1:]==[]:
        run()
    else:
        raise SystemExit('usage: python3 research/residual/residual_search.py [register]')
