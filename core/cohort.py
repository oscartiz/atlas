"""Prospective, time-locked comparisons. No trading, authorization or promotion path."""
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
from dataclasses import asdict
from math import sqrt
from pathlib import Path
from random import Random
from statistics import fmean, stdev
import json

from history import DAY, HOUR, EVIDENCE, ROOT, COINS, canonical, digest, now, write
from model import BENCH, PRIORS
from risk import INITIAL, LIMITS, FEE, SLIP

LOCK = EVIDENCE / 'prospective.json'
LONG = 'Capped long'
CONTROLS = (BENCH[1],LONG)
MODELS = (*PRIORS, 'Trend consensus','Adaptive breakout','Discovery')
PRIMARY = 'Carry blend'
DRAWS = 12000
WINDOW = 90
INTERIM = 30
SOURCES = ('model.py','risk.py','paper.py','market.py','history.py','journal.py','lab.py',
           'discovery.py','evaluation.py','research.py','liquidations.py','shadowbreak.py',
           'challenger.py','cohort.py')


def fingerprint():
    return digest({p:(ROOT/p).read_text() for p in SOURCES})


def lock():
    if LOCK.exists():
        raise FileExistsError('prospective comparison already scheduled')
    t = now()
    start = (t//DAY+1)*DAY
    spec = dict(created=t,start=start,end=start+WINDOW*DAY,interim=start+INTERIM*DAY,
                horizon=WINDOW,models=MODELS,controls=CONTROLS,primary=PRIMARY,
                code=fingerprint(),calendar='UTC, last observation strictly before midnight',
                markets=COINS,limits=asdict(LIMITS),fee=FEE,additional_slippage=SLIP,
                day_minimum=.99,close_age_ms=180000,min_episodes=20,
                stress='Deduct an additional realized fee and spread plus slippage at unchanged fills',
                bootstrap=dict(block_days=7,seed=193037,draws=DRAWS,alpha=.05,
                               tests=len(MODELS)*(len(CONTROLS)+1)),
                decision='30 days interim only. At 90 days, research review only. No autodeployment.')
    write(LOCK,canonical(dict(spec,id=digest(spec))).encode())


def protocol():
    data = json.loads(LOCK.read_text())
    if data.get('id')!=digest({k:v for k,v in data.items() if k!='id'}):
        raise ValueError('prospective protocol integrity failure')
    return data


def signal(cutoff):
    m = dict(name=LONG,version='fixed-long-v1',asof=cutoff,
             legs={c:dict(fraction=.20,regime='Control',confidence=1.,
                 reason='Daily long control with the same risk limits') for c in COINS})
    m['id'] = digest(m)[:16]
    return m


def lower_bound(values, cfg):
    """One-sided percentile bound on paired returns, resampling circular time blocks."""
    n = len(values)
    if not n:
        raise ValueError('empty return series')
    rng = Random(cfg['seed'])
    k = cfg['block_days']
    blocks,tail = divmod(n,k)
    whole = [sum(values[(i+j)%n] for j in range(k)) for i in range(n)]
    last = [sum(values[(i+j)%n] for j in range(tail)) for i in range(n)]
    samples = []
    for _ in range(cfg['draws']):
        z = sum(whole[rng.randrange(n)] for _ in range(blocks))
        if tail:
            z += last[rng.randrange(n)]
        samples.append(z/n)
    samples.sort()
    return samples[int(len(samples)*cfg['alpha']/cfg['tests'])]


def episodes(events,start,end):
    """Only positions opened and fully closed inside the fixed window qualify."""
    qty = cash = cost = 0.
    opened = None
    results = []
    for t,priority,row in sorted(events,key=lambda e:e[:2]):
        if t>=end:
            break
        if priority==0:  # Scheduled funding precedes trading at the same boundary.
            if not qty:
                raise ValueError('funding without position')
            cash += row['usd']
            continue
        if not qty:
            opened = t
        new = qty+row['qty']
        if new*qty < 0 and abs(new)>1e-10:
            raise ValueError('unsplit reversal')
        qty = new if abs(new)>1e-10 else 0.
        cash += row['realized']-row['fee']
        if start<=t:
            cost += row['fee']+max(0.,row['slippage'])
        if not qty:
            if opened>=start:
                results.append(cash)
            cash = 0.
    return results,cost


def collect(db,p,stop):
    """Read only events known by each close. Subsequent returns cannot enter the trial."""
    start = p['start']
    members = set(p['models']+p['controls'])
    series,flags,legs = {},defaultdict(set),defaultdict(list)
    faults = set()
    for t,k,c,raw in db.execute("""SELECT t,kind,coin,body FROM ledger
        WHERE t<? AND kind IN ('mark','fill','shadow.fill','funding','shadow.funding',
                                'control','model','shadow.model') ORDER BY id""",(stop,)):
        if k=='mark':
            if t<start-p['close_age_ms']:
                continue
            mark = json.loads(raw)
            key = (t//DAY+1)*DAY
            data = mark.get('shadow_net',{})
            if mark.get('policy')!=p['code']:
                faults.add('Unregistered code or missing policy fingerprint')
            if not members.issubset(data):
                faults.add('Missing member in the common window')
            if (mark.get('unsettled') or mark.get('degraded')) and t>=start:
                faults.add('Unsettled funding or incomplete forecast')
            for name in mark.get('halted',[]):
                flags[name].add('Risk halt')
            series[key] = (t,mark['covered'],data,mark.get('unsettled') or mark.get('degraded'))
            continue
        if k=='control':
            if t>=start:
                faults.add('Operator intervention')
            continue
        event = json.loads(raw)
        name = p['primary']
        if k.startswith('shadow.'):
            name,event = event['name'],event['data']
        if name not in members:
            continue
        if k.endswith('model'):
            if t>=start and (event.get('error') or event.get('version')=='unavailable'):
                flags[name].add('Forecast unavailable')
        elif k.endswith('funding'):
            legs[name,c].append((event['h'],0,event))
        else:
            legs[name,c].append((t,1,event))
    return series,flags,legs,faults


def measure(db,p,t):
    """All members receive the same dates. A failed date invalidates the screen."""
    start = p['start']
    elapsed = max(0,min(p['horizon'],(t-start)//DAY))
    end = start+elapsed*DAY
    out = dict(id=p['id'],start=start,interim=p['interim'],end=p['end'],horizon=p['horizon'],
               elapsed=elapsed,days=0,asof=t,errors=[],rows=[],phase='scheduled' if t<start else 'observing',
               approved_for_trading=False)
    if p['code']!=fingerprint():
        out.update(phase='invalid',errors=['Research or execution code differs from the registered version'])
        return out
    if t<start:
        return out
    series,flags,legs,errors = collect(db,p,end)
    names = (*p['models'],*p['controls'])
    closes = {name:[] for name in names}
    valid = set()
    for d in range(elapsed+1):
        boundary = start+d*DAY
        row = series.get(boundary)
        if (not row or not 0<boundary-row[0]<=p['close_age_ms'] or row[3]
                or any(n not in row[2] or row[2][n]<=-1 for n in names)):
            errors.add(f'Day {d} has an invalid or missing closing observation')
            continue
        valid.add(d)
        for name in names:
            closes[name].append(INITIAL*(1+row[2][name]))
        if d and d-1 in valid:
            observed = row[1]-series[boundary-DAY][1]
            actual = row[0]-series[boundary-DAY][0]
            if observed<actual*p['day_minimum'] or observed>actual:
                errors.add(f'Day {d} has invalid or insufficient observed time')
            else:
                out['days'] += 1
    if errors:
        out.update(phase='invalid',errors=sorted(errors))
        return out
    if not elapsed:
        return out
    if elapsed==p['horizon']:
        out['phase'] = 'complete'
    returns,rows = {},{}
    for name in names:
        path = closes[name]
        daily = returns[name] = [b/a-1 for a,b in zip(path,path[1:])]
        vol = stdev(daily) if elapsed>=10 else 0.
        peak = path[0]
        dd = 0.
        for value in path:
            peak = max(peak,value)
            dd = max(dd,1-value/peak)
        trades,cost = [],0.
        for c in COINS:
            pnl,extra = episodes(legs[name,c],start,end)
            trades.extend(pnl)
            cost += extra
        role = 'model' if name in p['models'] else 'benchmark'
        rows[name] = dict(name=name,role=role,net=path[-1]/path[0]-1,
            sharpe=fmean(daily)*sqrt(365)/vol if vol else None,drawdown=dd,
            trades=len(trades),expectancy=fmean(trades) if trades else None,
            stress=(path[-1]-cost)/path[0]-1,eligible=False,
            failures=sorted(flags[name]),daily=daily)
    for name in p['models']:
        row = rows[name]
        fail = row['failures']
        if elapsed<p['horizon']:
            fail.append('Observation period incomplete')
            continue
        if row['trades']<p['min_episodes']:
            fail.append('Too few completed positions')
        if (row['expectancy'] or 0)<=0 or row['stress']<=0:
            fail.append('Net expectancy or cost stress failed')
        if row['drawdown']>=p['limits']['max_drawdown']:
            fail.append('Drawdown limit reached')
        if any(flags[n] for n in p['controls']):
            fail.append('Control interrupted')
        compare = list(p['controls'])+([p['primary']] if name!=p['primary'] else [])
        if row['sharpe'] is None or row['sharpe']<=0 or any(
                rows[n]['sharpe'] is None or row['sharpe']<=rows[n]['sharpe'] for n in compare):
            fail.append('No risk-adjusted lead')
        row['adjusted_lower_daily'] = {'Cash':lower_bound(returns[name],p['bootstrap'])}
        for control in p['controls']:
            diff = [a-b for a,b in zip(returns[name],returns[control],strict=True)]
            row['adjusted_lower_daily'][control] = lower_bound(diff,p['bootstrap'])
        if min(row['adjusted_lower_daily'].values())<=0:
            fail.append('No adjusted statistical lead')
        row['eligible'] = not fail
    out['rows'] = list(rows.values())
    return out


def checkpoint(db,p,asof):
    report = measure(db,p,asof)
    # Bind the evidence to a stable prefix. Later observations cannot move the cutoff.
    limit = min(p['end'],p['start']+report['elapsed']*DAY)
    row = db.execute("SELECT id,hash FROM ledger WHERE kind='mark' AND t<? ORDER BY id DESC LIMIT 1",
                     (limit,)).fetchone()
    report['anchor'] = list(row) if row else None
    return dict(report,checksum=digest(report))


def cache(db,directory,t):
    """Run on the ledger-verified backup. Freeze the two reviews even after downtime."""
    p = protocol()
    for days,boundary in ((INTERIM,p['interim']),(WINDOW,p['end'])):
        frozen = directory/f"review-{days}.json"
        if boundary<=t and not frozen.exists():
            write(frozen,canonical(checkpoint(db,p,boundary)).encode())
    result = checkpoint(db,p,min(t,p['end']))
    write(directory/'matched.json',canonical(result).encode())
    return result


def display(db,t):
    """Read the cached analysis only if it matches this exact protocol and ledger."""
    p = protocol()
    if t<p['start']:
        return measure(db,p,t)
    path = Path(db.execute('PRAGMA database_list').fetchone()[2]).parent/'matched.json'
    expected_day = min((t-p['start'])//DAY,p['horizon'])
    try:
        report = json.loads(path.read_text())
        checksum = report.pop('checksum')
        if (digest(report)!=checksum or report['id']!=p['id'] or report['elapsed']!=expected_day
            or report['phase']=='scheduled' or report['asof']>t or fingerprint()!=p['code']):
            raise ValueError('outdated analysis')
        if report['anchor']:
            number,h = report['anchor']
            if db.execute("SELECT hash FROM ledger WHERE id=?",(number,)).fetchone()!=(h,):
                raise ValueError('different ledger')
        return report
    except (OSError,TypeError,ValueError,KeyError):
        return dict(id=p['id'],start=p['start'],interim=p['interim'],end=p['end'],
            horizon=p['horizon'],elapsed=expected_day,asof=t,days=0,phase='invalid',rows=[],
            errors=['Waiting for a verified report for this UTC day'],approved_for_trading=False)


if __name__=='__main__':
    import sys
    if sys.argv[1:]==['register']:
        lock()
    elif sys.argv[1:]:
        raise SystemExit('Usage: python3 core/cohort.py [register]')
    print(json.dumps(protocol(),indent=2))


