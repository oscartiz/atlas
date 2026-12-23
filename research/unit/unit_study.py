"""Fixed-capital, cross-instrument transfer test. A test has no deployment authority."""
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
import importlib.util
import json
from math import sqrt, isfinite
from random import Random
from statistics import stdev, fmean
import sys

from history import ROOT,EVIDENCE,BAR,DAY,load,save,canonical,digest,write,now
import pair_check
import pair_model as pm
import pair_study
import unit_data as data
from unit_data import SLOTS,KNOWN,NEW,WARM,DAYS,TEST,check

LOCK=EVIDENCE/'unit-lock.json'
RESULT=EVIDENCE/'unit-results.json'
TRACE=EVIDENCE/'unit-events.json.gz'
PROBE=EVIDENCE/'unit-wld-coverage.json'
CAPITAL=10000.
CONTROLS=(pm.ALWAYS,pm.TRAIL,pm.CASH)


def code():
    files=('unit_study.py','unit_audit.py','pair_study.py')
    return digest({p:(ROOT/p).read_text() for p in files})


def register():
    check(not any(x.exists() for x in (LOCK,RESULT,TRACE)),'Replay already registered')
    record=dict(protocol=data.plan()['id'],code=code(),time=now(),subwindows=digest(json.loads(PROBE.read_text())))
    record['id']=digest(record)
    write(LOCK,canonical(record).encode())
    print('Analysis locked',record['id'])


def guarded():
    record=json.loads(LOCK.read_text())
    p=data.plan()
    probe=json.loads(PROBE.read_text())
    check(record.get('subwindows')==digest(probe) and probe['plan']==p['id']
          and probe['symbol']==p['markets']['WLD']['symbol'] and probe['interval']=='4h'
          and probe['queries']==[dict(start=data.START+j*DAY,end=data.START+(j+64)*DAY,rows=0)
                                  for j in range(0,DAYS,64)],'WLD coverage evidence changed')
    check(record['id']==digest({k:v for k,v in record.items() if k!='id'}) and
          record['time']>=p['created'] and record['protocol']==p['id'] and
          record['code']==code(),'Analysis code or protocol changed')
    hype=json.loads(pair_study.PLAN.read_text())
    check(hype['hash']==digest(pair_study.spec())==digest(hype['spec']) and
          digest(hype)==p['design']['prior_hype'],'HYPE specification changed')
    return record,p


def engine(decimals):
    """Private copy of the frozen HYPE engine, with the exchange lot size for this pair."""
    check(type(decimals) is int and 0<=decimals<=5,'Invalid lot precision')
    spec=importlib.util.spec_from_file_location('unit_reference',ROOT/'pair_sim.py')
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.DECIMALS=decimals
    return module.simulate


def accuracy(bars,points):
    # Descriptive, overlapping 28-day windows. No new strategy is fit to these labels.
    rows=[]
    for d,p in sorted(points.items()):
        a=d*6+1
        b=a+6*pm.HORIZON
        if b>len(bars):
            break
        check(bars[a]['t']==p['asof']+BAR and p['last_label_before']<p['asof'],
              'Forecast used future information')
        actual=pm.total(bars[a:b])
        rows.append(dict(t=p['asof'],actual=actual,forecast=p['expected_funding'],
                         trailing=pm.HORIZON*p['trailing7']))
    check(len(rows)>0,'No mature labels')
    return dict(labels=len(rows),errors_bp={key:10000*fmean(abs(x[key]-x['actual']) for x in rows)
                for key in ('forecast','trailing')},last_cutoff=rows[-1]['t'])


def episodes(events,scale):
    legs=0
    current=None
    closed=[]
    for e in events:
        if e['kind']=='funding':
            check(current is not None,'Funding without an open hedge')
            current['funding']+=e['usd']
        if e['kind']!='fill':
            continue
        if not legs:
            current=dict(open=e['t'],fees=0.,slippage=0.,funding=0.,basis=0.)
        q=e['dq']
        legs+=round(q*scale)
        check(legs>=0,'Negative spot inventory')
        current['basis']+=q*(e['perp']-e['spot'])
        current['fees']+=e['perp_fee']+e['spot_fee']
        current['slippage']+=e['slip']
        if not legs:
            current.update(close=e['t'],reason=e['reason'],
                net=current['basis']+current['funding']-current['fees']-current['slippage'])
            closed.append(current)
            current=None
    check(not legs,'Unclosed episode')
    return closed


def instrument(coin,rows,precision):
    import unit_audit
    points=dict(pm.generate(rows,WARM,DAYS))
    check(set(points)==set(range(WARM,DAYS)),'Missing decision day')
    trace=dict(points=points,events={})
    result=dict(coin=coin,complete=True,accuracy=accuracy(rows,points),paths={})
    simulate=engine(precision)
    for name,multiple in (('base',1),('stress',2)):
        result['paths'][name]={}
        trace['events'][name]={}
        for policy in pm.POLICIES:
            summary,events=simulate(rows,points,policy,WARM,DAYS,stress=multiple)
            replay=pair_check.verify(events,summary,precision,stress=multiple)
            controls=unit_audit.audit(rows,points,policy,WARM,DAYS,events,summary,precision,multiple)
            trades=episodes(events,10**precision)
            check(len(trades)==summary['trades'] and
                  abs(sum(x['net'] for x in trades)-replay['net_usd'])<1e-6,
                  'Episode attribution failed')
            trace['events'][name][policy]=events
            decisions=[e for e in events if e['kind']=='decision']
            result['paths'][name][policy]=dict(
                **{k:v for k,v in summary.items() if k not in ('daily','curve','sharpe')},
                sharpe=summary['sharpe'] if stdev(summary['daily']) else None,
                closing_equity=[x['equity'] for x in summary['curve']],
                episodes=trades,decisions=dict(Counter(e['reason'] for e in decisions)),
                allocated_days=sum(e['target']>0 for e in decisions),verified=replay,exposure=controls)
    return result,trace


def pool(members,policies,length):
    # Each account starts with the same cash and then drifts independently.
    # Averaging daily percentages would assume transfers between the accounts.
    series=[]
    totals={k:0. for k in ('fees','slippage','funding','basis','net_usd')}
    trades=0
    failed=[]
    for coin in members:
        r=policies[coin]
        if r is None:
            series.append([CAPITAL]*(length+1))
            continue
        eq=r['closing_equity']
        check(len(eq)==length+1 and eq[0]==CAPITAL and all(isfinite(x) and x>0 for x in eq),
              'Invalid account curve')
        check(abs(eq[-1]-CAPITAL*(1+r['net']))<1e-6,'Closing balance differs')
        series.append(eq)
        totals['net_usd']+=eq[-1]-CAPITAL
        for key in ('fees','slippage','funding'):
            totals[key]+=r[key]
        totals['basis']+=sum(e['basis'] for e in r['episodes'])
        trades+=r['trades']
        if r['halt'] or r['exposure']['breaches']:
            failed.append(coin)
    check(abs(totals['basis']+totals['funding']-totals['fees']-totals['slippage']
              -totals['net_usd'])<1e-5,'Portfolio attribution differs')
    curve=[sum(row) for row in zip(*series,strict=True)]
    daily=[b/a-1 for a,b in zip(curve,curve[1:])]
    vol=stdev(daily)
    peak=curve[0]
    drawdown=0.
    for eq in curve:
        peak=max(peak,eq)
        drawdown=max(drawdown,1-eq/peak)
    return dict(**totals,daily=daily,net=curve[-1]/curve[0]-1,equity=curve,
        sharpe=fmean(daily)*sqrt(365)/vol if vol else None,drawdown=drawdown,
        trades=trades,expectancy=totals['net_usd']/trades if trades else None,violations=failed)


def lower(xs,cfg):
    """Circular block bootstrap. One common resampling scheme for paired excess."""
    n=len(xs)
    width=cfg['block_days']
    check(n>=width and all(isfinite(x) for x in xs),'Insufficient daily evidence')
    rng=Random(cfg['seed'])
    full,tail=divmod(n,width)
    doubled=xs+xs
    sums=[sum(doubled[j:j+width]) for j in range(n)]
    spare=[sum(doubled[j:j+tail]) for j in range(n)]
    means=sorted((sum(sums[rng.randrange(n)] for k in range(full))+spare[rng.randrange(n)])/n
                 for i in range(cfg['draws']))
    k=int(cfg['draws']*cfg['one_sided']/cfg['comparisons'])
    return means[max(0,k-1)]


def group(members,accounts,cfg):
    def selected(path,name):
        return {c:accounts[c]['paths'][path][name] if accounts[c]['complete'] else None
                for c in members}
    paths={k:{name:pool(members,selected(k,name),DAYS-WARM) for name in pm.POLICIES}
           for k in ('base','stress')}
    base=paths['base']
    m=base[pm.MODEL]
    controls={k:lower([a-b for a,b in zip(m['daily'],base[k]['daily'],strict=True)],cfg)
              for k in CONTROLS}
    profits={c:(r['net']*CAPITAL if r else 0.) for c,r in selected('base',pm.MODEL).items()}
    omitted={c:sum(p for k,p in profits.items() if k!=c) for c in members}
    gates=dict(complete=all(accounts[c]['complete'] for c in members),
               episodes=m['trades']>=20,positive=(m['expectancy'] or 0)>0,
               stress=paths['stress'][pm.MODEL]['net']>0,
               risk_adjusted=m['sharpe'] is not None and m['sharpe']>0 and
                   all(base[p]['sharpe'] is not None and m['sharpe']>base[p]['sharpe']
                       for p in (pm.ALWAYS,pm.TRAIL)),
               paired=min(controls.values())>0,
               risk=not any(r['violations'] for path in paths.values() for r in path.values()),
               breadth=sum(v>0 for v in profits.values())>=2,leave_one_out=min(omitted.values())>0)
    return dict(members=list(members),initial=CAPITAL*len(members),paths=paths,checks=gates,
                passed=all(gates.values()),daily_lower=controls,leave_one_out_usd=omitted)


def calculate():
    lock,p=guarded()
    raw,coverage=data.read()
    check(coverage['counts']['WLD']['spot']==0,'Contradictory WLD coverage')
    accounts={}
    traces={}
    for coin in SLOTS:
        if not coverage['counts'][coin]['complete']:
            accounts[coin]=dict(coin=coin,complete=False,reason='Incomplete coverage. Held cash.')
            continue
        rows=data.bars(raw,coin)
        accounts[coin],traces[coin]=instrument(coin,rows,p['markets'][coin]['common_decimals'])
        print('Reconciled',coin,flush=True)
    trace=dict(plan=p['id'],lock=lock['id'],pairs=traces)
    cfg=p['design']['inference']
    primary=group(NEW,accounts,cfg)
    diagnostic=group(KNOWN,accounts,cfg)
    return dict(protocol=p['id'],lock=lock['id'],coverage=digest(coverage),trace=digest(trace),
                accounts=accounts,primary=primary,diagnostic=diagnostic,passed=primary['passed'],
                approved_for_trading=False,start=TEST,end=data.END),trace


def run():
    result,trace=calculate()
    if RESULT.exists() or TRACE.exists():
        check(RESULT.is_file() and TRACE.is_file() and canonical(result)==RESULT.read_text()
              and digest(load(TRACE))==result['trace'],'Transfer replay differs from original')
    else:
        save(TRACE,trace)
        write(RESULT,canonical(result).encode())
    for key in ('primary','diagnostic'):
        group_=result[key]
        print(key,group_['members'],group_['checks'])
        for name,r in group_['paths']['base'].items():
            print(name,{k:r[k] for k in ('net','sharpe','trades','expectancy','drawdown','violations')},
                  'stress',group_['paths']['stress'][name]['net'])
        print('Paired daily lower bounds',group_['daily_lower'])
    return result


if __name__=='__main__':
    if sys.argv[1:]==['register']:
        register()
    elif len(sys.argv)==1:
        run()
    else:
        raise SystemExit('usage: python3 research/unit/unit_study.py [register]')
