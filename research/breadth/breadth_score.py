"""Reconstruct every path of the pre-registered majority short experiment offline."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from datetime import UTC, datetime
from decimal import Decimal
import json
from math import log
from statistics import fmean, stdev
import sys

import basket_check
from basket_diagnostics import attribution
import breadth as b
import breadth_check
import breadth_data as d
from cohort import lower_bound
from history import BAR, DAY, HOUR, EVIDENCE, canonical, digest, load, now, require_grid, save
import leg_data
import residual_check
import residual_engine
from residual_model import check
import residual_search as past
import residual_transfer
import spread_check
import spread_data
import spread_engine

KNOWN = EVIDENCE/'breadth-earlier.json'
CORRECTION = EVIDENCE/'breadth-score-correction.json'
FILES = ('breadth_check.py','breadth_score.py','spread_engine.py','spread_check.py',
         'leg_data.py','spread_data.py','residual_transfer.py')
DISPLAY = ('net','sharpe','drawdown','trades','expectancy','fees','slippage','funding','price_pnl',
           'loss_days','halt','breaches','volume','cash_ledger','audit','trace','range_drawdown')


def spec():
    return dict(protocol=d.registered()['id'], implementation=past.fingerprint(FILES),
                earlier='Simulate both seen 39-week panels with eight-hour closes, midnight decisions and 08 UTC opens. Compare every reference. No revisions to the selection.',
                audit='Independent feature and target check on the new panel, order and funding audit and separate Decimal cash ledger for each normal, stress, delay and omission path.',
                diagnostic='Rotate the entry permission in eligible-week order through all offsets while recomputing exposure from each actual week. Re-execute each base path, including stops and costs. Descriptive timing diagnostic only. Rotations can use future permissions, so never report them as deployable strategies or formal tests.',
                publication='Preserve candidate execution traces, all weekly signals, references and omission summaries. Recompute and match every artifact on offline replay.')


def register():
    check(not any(f.exists() for f in (d.LOCK, d.RESULT, d.EVENTS, KNOWN)), 'Prior scoring artifacts')
    definition = spec()
    t = now()
    with d.LOCK.open('x') as out:
        out.write(canonical(dict(t=t, definition=definition, id=digest([t,definition]))))
    print('Scoring protocol', locked()['id'],datetime.fromtimestamp(t/1000,UTC))


def original():
    entry = json.loads(d.LOCK.read_text())
    before = spec()
    original_file = 'evidence/breadth-score-initial.txt'
    before['implementation']['breadth_score.py'] = past.fingerprint([original_file])[original_file]
    check(entry['definition']==before and entry['t']>=d.registered()['created']
          and entry['id']==digest([entry['t'],entry['definition']]), 'Scoring protocol changed')
    return entry


def correction():
    return dict(original=original()['id'],implementation=spec()['implementation'],
        reason='Two keywords named checks in the result constructor. Rename the forecast counts to forecast_audit and retain checks for the ten pass criteria. The other changes preserve and verify the initial source and link this correction to the report.',
        locked='The data plan, forecast, benchmark, replay, gate, timing and earlier-sample calculations stay fixed. No fresh performance results were calculated.')


def amend():
    check(not any(path.exists() for path in (CORRECTION,d.RESULT,d.WIRE,d.EVENTS)), 'Already amended or frozen')
    details = correction()
    t = now()
    with CORRECTION.open('x') as f:
        f.write(canonical(dict(t=t,details=details,id=digest([t,details]))))
    print('Output correction',locked()['amendment'],datetime.fromtimestamp(t/1000,UTC))


def locked():
    entry = original()
    diff = json.loads(CORRECTION.read_text())
    check(diff['details']==correction() and diff['t']>=entry['t'] and
          diff['id']==digest([diff['t'],diff['details']]), 'Output correction changed')
    return dict(entry, amendment=diff['id'], corrected=diff['t'])


def markets(raw, full, case):
    """No interpolation, market substitutions or deletion of unfavorable weeks."""
    check(case in ('signed','zero','opposite'), 'Unknown rate treatment')
    start = past.START if full else past.START+364*DAY
    data = {'BTC':[x for x in past.development()['BTC'] if x['t']>=start]}
    for c in d.FRESH:
        rates = {}
        for event in raw['rates'][c]:
            t = (event['time']+HOUR//2)//HOUR*HOUR
            rate = Decimal(event['fundingRate'])
            if abs(rate)>Decimal('.005'):
                rate = Decimal('.005').copy_sign(rate) * {'zero':0,'opposite':-1,'signed':1}[case]
            check(t not in rates and event['coin']==c, 'Inconsistent hourly event')
            rates[t] = float(rate)
        data[c] = []
        for row in raw['candles'][c]:
            t = row['t']
            if t < start:
                continue
            costs = [rates[t+j*HOUR] for j in range(1,5)] if t>=past.RATES else []
            data[c].append(dict(row,rates=costs))
    for c, rows in data.items():
        require_grid(rows, start, past.END, BAR, c)
    return data


def signal_calendar(data):
    days = len(data['BTC'])//6
    signals = b.calendar(data,past.FIRST,days)
    audit = breadth_check.verify(data, signals, past.FIRST, days)
    audit['liquid'] = sum(len(p['eligible'])>=4 for p in signals.values())
    audit['eligible_counts'] = {c:sum(c in p['eligible'] for p in signals.values()) for c in data if c!='BTC'}
    return signals,audit


def old_calendar(data):
    """Apply the same rule to already-studied 8h bars without inventing intermediate prices."""
    first = spread_data.FIRST
    out = {}
    for day in range(first,len(data['BTC'])//3,7):
        cutoff = data['BTC'][0]['t']+day*DAY
        sample = {c:rows[3*(day-60):3*day] for c,rows in data.items()}
        ref = spread_engine.forecast(sample,cutoff)
        names = [c for c in sorted(sample) if c!='BTC' and ref['inputs'][c]['eligible']]
        policies = {name:{} for name in (b.NAME,*b.REFS)}
        down = sum(ref['inputs'][c]['trend']<0 for c in names)
        n = len(names)
        if n>=4:
            prices = {c:[r['c'] for r in sample[c][2::3]] for c in names}
            changes = {c:[log(x/y) for x,y in zip(v[-56:],v[-57:-1],strict=True)] for c,v in prices.items()}
            sigmas = {c:max(b.FLOOR,stdev(v)) for c,v in changes.items()}
            norm = sum(1/sigmas[c] for c in names)
            vector = {c:-b.GROSS/(norm*sigmas[c]) for c in names}
            vol = b.risk(vector,changes)
            scale = min(1., b.VOL/vol) if vol else 1.
            policies[b.PASSIVE] = {c:w*scale for c,w in vector.items()}
            policies[b.FIXED] = {c:-.06/n for c in names}
            if 2*down>n:
                policies[b.NAME] = dict(policies[b.PASSIVE])
                policies[b.GRADED] = {c:w*((2*down-n)/n) for c,w in policies[b.NAME].items()}
                policies[b.EQUAL] = {c:-b.GROSS*scale/n for c in names}
            direct = {c:w if ref['inputs'][c]['trend']<0 else 0. for c,w in vector.items()}
            risk = b.risk(direct,changes)
            factor = min(1.,b.VOL/risk) if risk else 1.
            policies[b.SELECT] = {c:w*factor for c,w in direct.items()}
            policies[b.LONG] = {c:b.GROSS/n for c in names}
            policies[b.TREND] = {c:(-1 if ref['inputs'][c]['trend']<0 else 1)*b.GROSS/n for c in names}
            policies[b.FUND] = spread_engine.tails({c:sum(Decimal(str(x)) for r in sample[c][-21:]
                                                           for x in r['rates']) for c in names})
        obj = dict(asof=cutoff,last_label=cutoff,source=ref['source'],eligible=names,down=down,policies=policies)
        out[day] = dict(obj,id=digest(obj)[:20])
    return out


def replay(data, signals, lots, name, stress=1, delay=0, *, earlier=False):
    engine, verifier, first = ((spread_engine, spread_check, spread_data.FIRST) if earlier
                               else (residual_engine, residual_check, past.FIRST))
    summary,events = engine.simulate(data, signals, name, lots, first, stress, delay)
    audit = verifier.verify(data, signals, summary, events, lots, first, delay=delay)
    money = basket_check.verify(events, summary, lots, stress)
    check(audit['fills']==money['fills'] and audit['settlements']==money['settlements']
          and audit['signals']==len(signals) and audit['days']==len(signals)*7, 'Different ledger counts')
    episodes, assets = attribution(events,summary)
    check('BTC' not in assets, 'Unregistered BTC trade')
    r = dict(**summary, trace=digest(events), cash_ledger=money, audit=audit,
             assets=assets, episodes=episodes, excluding_best=money['net_usd']-max([0.]+[x['net'] for x in episodes]))
    return r,events


def compact(result):
    return {k:result[k] for k in DISPLAY}


def development():
    expected = json.loads(d.DEV.read_text())
    check(len(expected)==2, 'Wrong development roster')
    for record,lots,data in zip(expected,(past.KNOWN,residual_transfer.LOTS),
                                (past.development(),load(residual_transfer.DATA)),strict=True):
        signals,audit = signal_calendar(data)
        check(digest(data)==record['data'] and digest(signals)==record['signals']
              and record['weeks']==audit['traded_weeks'] and record['assets']==list(lots),
              'Wrong selection history')
        for name in (b.NAME,*b.REFS):
            summary,_ = residual_engine.simulate(data, signals, name, lots, past.FIRST)
            check(record['rows'][name]=={k:summary[k] for k in record['rows'][name]},
                  'Changed development figures')
    earlier = []
    for module in (leg_data,spread_data):
        data,coverage = module.read()
        check(coverage['coverage']['complete'], 'Incomplete earlier history')
        signals = old_calendar(data)
        check(len(signals)==39, 'Wrong earlier sample')
        table = {}
        for name in (b.NAME,*b.REFS):
            summary,_ = replay(data, signals, module.LOTS, name, earlier=True)
            table[name] = compact(summary)
        case = dict(assets=list(module.LOTS)[1:], data=digest(data), decisions=digest(signals),
                    weeks=len(signals), active=sum(bool(p['policies'][b.NAME]) for p in signals.values()),
                    rows=table)
        earlier.append(case)
        print('Earlier',case['assets'][0],case['active'],table[b.NAME]['net'],table[b.NAME]['sharpe'],flush=True)
    return earlier


def rotate(signals, amount):
    valid = [k for k,p in signals.items() if len(p['eligible'])>=4]
    n = len(valid)
    check(type(amount) is int and 0<=amount<max(1,n), 'Rotation outside schedule')
    source = {when:valid[(i-amount)%n] for i,when in enumerate(valid)}
    out = {}
    for when,p in signals.items():
        permit = when in source and bool(signals[source[when]]['policies'][b.NAME])
        target = p['policies'][b.PASSIVE] if permit else {}
        alternative = dict(p,policies={b.NAME:target},counterfactual=True,shift=amount)
        alternative.pop('id')
        out[when] = dict(alternative,id=digest(alternative)[:20])
    return out


def timing(data, signals, count, observed):
    # The circular shifts are deliberately noncausal. Each gets the same count
    # of permissions and the eligible basket and risk cap on the actual dates.
    cases = []
    for shift in range(max(1,count)):
        rotated = rotate(signals,shift)
        path,_ = replay(data,rotated,d.LOTS,b.NAME)
        if not shift:
            check(all(path[k]==observed[k] for k in ('net','daily','fees','funding','slippage','trades')),
                  'Zero shift changed the original portfolio')
        cases.append(dict(shift=shift, **compact(path)))
    return cases


def run_paths(data, *, diagnostic=False):
    signals,audit = signal_calendar(data)
    rows,events = {},{}
    for label,stress,delay in d.CASES:
        rows[label] = {}
        for name in ((b.NAME,) if diagnostic else (b.NAME,*b.REFS)):
            r,trace = replay(data, signals, d.LOTS, name, stress, delay)
            rows[label][name] = r
            if name==b.NAME:
                events[label] = trace
        print('Replayed',label,'accounts',len(rows[label]),flush=True)
    return signals,audit,rows,events


def omissions(data):
    output = {}
    for coin in d.FRESH:
        precision = {c:v for c,v in d.LOTS.items() if c!=coin}
        subset = {c:data[c] for c in precision}
        signals, audit = signal_calendar(subset)
        r,_ = replay(subset, signals, precision, b.NAME)
        output[coin] = dict(**compact(r), forecasts=audit, decisions=digest(signals))
    return output


def assess(paths, leave, valid):
    check(set(leave)==set(d.FRESH) and set(paths)=={x[0] for x in d.CASES} and
          all(set(table)=={b.NAME,*b.REFS} for table in paths.values()),'Incomplete comparison')
    base = paths['Base'][b.NAME]
    days = len(base['daily'])
    check(days in (364,728) and (not valid or days==728) and all(len(r['daily'])==days
          for rows in paths.values() for r in rows.values()), 'Different calendar')
    measured = {}
    for n in b.REFS:
        alt = paths['Base'][n]
        diff = [x-y for x,y in zip(base['daily'],alt['daily'],strict=True)]
        measured[n] = dict(mean=fmean(diff),lower=lower_bound(diff,d.BOOT) if valid else None,
                           sharpe_delta=base['sharpe']-alt['sharpe'])
    eq = base['curve']
    parts = [eq[i+182]['equity']/eq[i]['equity']-1 for i in range(0,days,182)]
    gates = dict(data=valid, expectancy=base['net']>0 and (base['expectancy'] or 0)>0,
        episodes=base['trades']>=20,
        stress=all(table[b.NAME]['net']>0 for name,table in paths.items() if name!='Base'),
        risk=all(not (r['halt'] or r['breaches'] or r['volume']['unsupported'])
                 for r in (table[b.NAME] for table in paths.values())),
        stability=len(parts)==4 and sum(x>0 for x in parts)>=3,
        concentration=base['excluding_best']>0,
        omissions=all(r['net']>0 for r in leave.values()),
        sharpe=base['sharpe']>0 and all(m['sharpe_delta']>0 for m in measured.values()),
        inference=valid and all(m['lower']>0 for m in measured.values()))
    return dict(blocks=parts,tests=measured,checks=gates,passes_screen=all(gates.values()),
                approved_for_trading=False,paper_hours=0)


def evaluate(raw, coverage):
    can_use = all(row['last_missing_bar']<past.START+364*DAY and
                  row['last_missing_rate']<=past.START+364*DAY for row in coverage['assets'].values())
    if not coverage['complete'] and not can_use:
        return dict(phase='incomplete',protocol=coverage['plan'],source=coverage['payload'],
                    passes_screen=False,approved_for_trading=False,paper_hours=0),{}
    data = markets(raw,coverage['complete'],'signed')
    signals,audit,paths,events = run_paths(data)
    leave = omissions(data)
    verdict = assess(paths,leave,coverage['valid'])
    rotations = timing(data,signals,audit['liquid'],paths['Base'][b.NAME])
    alternatives = {}
    if coverage['conflicts']:
        for case in ('zero','opposite'):
            changed = markets(raw,coverage['complete'],case)
            _,_,diagnostic,_ = run_paths(changed,diagnostic=True)
            alternatives[case] = {s:compact(table[b.NAME]) for s,table in diagnostic.items()}
    bundle = dict(signals=list(signals.values()), events=events)
    return dict(phase='scored' if coverage['valid'] else 'diagnostic', market=digest(data),
                protocol=coverage['plan'], source=coverage['payload'], forecast_audit=audit, rows=paths,
                omissions=leave, timing=rotations, alternatives=alternatives,
                decisions=digest(bundle), **verdict),bundle


def transfer():
    proof = locked()
    earlier = json.loads(KNOWN.read_text())
    check(earlier['lock']==proof['id'] and earlier['results']==development(), 'Earlier study changed')
    raw,coverage = d.read()
    check(proof['corrected']<=raw['frozen'], 'Scoring design was not fixed before final market snapshot')
    outcome,events = evaluate(raw,coverage)
    payload = dict(lock=proof['id'], amendment=proof['amendment'], earlier=digest(earlier), result=outcome)
    if d.RESULT.exists():
        check(json.loads(d.RESULT.read_text())==payload and load(d.EVENTS)==events,'Study changed')
    else:
        check(not d.EVENTS.exists(),'Unlinked trace')
        save(d.EVENTS,events)
        with d.RESULT.open('x') as f:
            f.write(canonical(payload))
    print(outcome['phase'],outcome.get('checks'),outcome.get('passes_screen'))


if __name__=='__main__':
    if sys.argv[1:]==['amend']:
        amend()
    elif sys.argv[1:]==['register']:
        register()
    elif sys.argv[1:]==['known']:
        record = dict(lock=locked()['id'],results=development())
        if KNOWN.exists():
            check(json.loads(KNOWN.read_text())==record,'Different earlier study')
        else:
            with KNOWN.open('x') as f:
                f.write(canonical(record))
    elif not sys.argv[1:]:
        transfer()
    else:
        raise SystemExit('Usage: python3 research/breadth/breadth_score.py [amend | known]')
