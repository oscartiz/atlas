"""Offline review of one dedicated testnet rehearsal. No key lookup or exchange calls."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import closing
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path
import sqlite3

from gateway import CANCELED, REJECTED, GuardError, TERMINAL, _batch, _decimal, _fill_facts, _require
from rehearsal import Approval, ENTRY, MAX_HOLD
from history import HOUR
import settlement
import execution_guard
import owner_budget
import ioc_depth
import venue_margin


def _check_limits(row, plan, observation, permit):
    """Recheck the approval and risk budget from persisted inputs before attributing P&L."""
    value, qty = _decimal(plan['equity']), _decimal(plan['qty'])
    bid, ask, limit = (_decimal(plan[k]) for k in ('bid','ask','price'))
    gross = max(ask,limit) * abs(qty)
    instrument = plan.get('instrument')
    _require(type(instrument) is dict and set(instrument)=={'asset','digits'}
             and type(instrument['asset']) is int and 0<=instrument['asset']<10000,
             'missing or invalid contract')
    expected = ioc_depth.vetted(plan.get('book'),permit.coin,instrument['digits'],qty,row['opening'])
    _require(json.dumps(expected,sort_keys=True)==json.dumps(plan.get('depth'),sort_keys=True)
             and all(plan.get(k)==expected[k] for k in ('book_ms','bid','ask','price')),
             'recorded quote differs from preflight')
    _require(observation.get('stage')=='preflight' and observation.get('marked')==plan.get('marked')
             and _decimal(observation['equity']) == value
             and observation['account_ms'] == plan['account_ms'], 'unbound equity observation')
    if row['opening']:
        margin=plan.get('margin')
        gross=venue_margin.entry(margin,permit.owner,permit.coin,qty,ask,limit,row['ts'])
        timing=plan.get('entry_clock')
        _require(type(timing) is dict and plan['expiry']==venue_margin.window(
                 timing,margin,plan['book_ms'],permit.valid_until_ms,row['ts'],timing.get('reserved_ns')),
                 'order deadline differs from reservation')
    else:
        _require(plan.get('margin') is None,'unexpected entry margin in reduction')
    _require(plan.get('exposure')==str(gross),'wrong preflight exposure')
    _require(0 < bid < ask <= bid*D('1.002') and gross <= 25
             and (ask <= limit <= ask*D('1.001') if qty > 0 else bid*D('.999') <= limit <= bid),
             'order outside notional or price bounds')
    if row['state'] != 'rejected':
        _require(0 < plan['expiry'] - row['ts'] <= 5000
                 and all(-1000 <= row['ts']-plan[k] <= 10_000 for k in ('book_ms','account_ms')),
                 'order validity or data age mismatch')
    if row['opening']:
        _require(plan['expiry']<=plan['book_ms']+ioc_depth.ENTRY_BOOK_MS
                 and plan['expiry']<=row['ts']+ioc_depth.ENTRY_BOOK_MS
                 and (row['state']=='rejected' or plan['expiry']-row['ts']>=ioc_depth.MIN_SEND_MS),
                 'entry quote deadline exceeded')
        mark = _decimal(plan['paper_mark'])
        fraction = _decimal(plan['paper_fraction'])
        _require(permit.started <= plan['paper_ms'] <= row['ts'] <= plan['paper_ms']+90_000
                 and plan['abstraction'] == settlement.MODE and mark > 0
                 and abs(limit/mark-1) <= D('.02') and qty*fraction > 0
                 and abs(fraction) <= D('.20') and abs(qty)*limit >= 10
                 and gross <= _decimal(plan['withdrawable'])
                 and max(gross,abs(qty)*limit*D('1.004')) <=
                 min(D(20),value*D('.05'),value*abs(fraction)),
                 'entry outside approved risk limits')
        sizing = plan.get('sizing_book')
        first_ask = ioc_depth.prices(sizing,permit.coin,instrument['digits'])[1][0][0]
        _require(sizing['time']<=plan['book_ms'] and
                 ioc_depth.size(first_ask,value,fraction,instrument['digits'])==qty,
                 'entry size or sizing timestamp mismatch')


def _venue_history(records,row,plan,terminal,observed):
    """Independently compare recorded exchange polls with the local settlement."""
    samples=[e for e in records if e['kind']=='order_seen']
    ack=[json.loads(e['detail']) for e in records if e['kind']=='ack']
    _require(len(ack)<=1,'multiple acknowledgements')
    original=abs(_decimal(plan['qty']))
    prior=None
    quantity=original
    prefix=[]
    last_fill=0
    conflict=False
    intent_id=next(e['id'] for e in records if e['kind']=='intent')
    for event in records:
        if event['kind'] not in ('order_seen','fills_seen','fill_conflict'):
            continue
        _require(not conflict and event['id']>intent_id and
                 (not terminal or event['id']<terminal[0]['id']),'misplaced venue observation')
        x=json.loads(event['detail'])
        if event['kind']!='order_seen':
            _require(prior and prior['status']!='open' and type(x) is list and x,
                     'fill evidence without a matching order')
            batch=_batch(x,plan,prior['oid'],prior['created'],prior['changed'])
            _require(x==batch['fills'],'fill evidence out of inventory order')
            common=min(len(x),len(prefix))
            conflict=_fill_facts(x[:common])!=_fill_facts(prefix[:common])
            if event['kind']=='fill_conflict':
                _require(conflict and not terminal,'invalid or settled fill conflict')
            else:
                _require(not conflict and len(x)>len(prefix),'fill evidence replaced or repeated')
                prefix=x
                last_fill=event['id']
            continue
        remaining=_decimal(x['remaining'])
        venue_margin.lot(plan,remaining)
        _require(type(x['oid']) is int and x['oid']>0 and
                 type(x['created']) is type(x['changed']) is int and
                 max(plan['account_ms'],row['ts']-10000)<=x['created']<=plan['expiry']
                 and x['created']<=x['changed']
                 and x['status'] in (CANCELED|REJECTED|{'open','filled'})
                 and 0<=remaining<=quantity and (x['status']!='open' or remaining>0),
                 'invalid venue observation')
        if prior:
            _require(prior['oid']==x['oid'] and prior['created']==x['created'] and
                     prior['changed']<=x['changed'] and (x['status']==prior['status'] or
                     (prior['status']=='open' and x['status'] not in REJECTED)),
                     'venue order changed or regressed')
        if ack:
            data=ack[0].get('filled',ack[0].get('resting'))
            _require(data and data['oid']==x['oid'],'inconsistent order acknowledgement')
        prior=x
        quantity=remaining
    if not terminal:
        return
    result=json.loads(row['result'])
    if 'oid' not in result:
        _require(not samples and not ack,'local rejection contradicts venue records')
        return
    _require(prior and samples[-1]['id']<terminal[0]['id'] and
             (prior['oid'],prior['created'],prior['changed'],prior['status'])==
             (result['oid'],result['order_time'],result['settled_ms'],result['exchange_status']),
             'settlement differs from last venue observation')
    filled=abs(_decimal(result['qty']))
    status=prior['status']
    _require((status in REJECTED and filled==0 and result['state']=='rejected') or
             ((status in CANCELED or (status=='filled' and filled>0)) and
              original-quantity==filled and (filled or result['state']=='canceled')),
             'inconsistent venue residual')
    if ack and 'filled' in ack[0]:
        _require(_decimal(ack[0]['filled']['totalSz'])==filled,'inconsistent acknowledged size')
    _require(_fill_facts(result['fills'])==_fill_facts(prefix),'settlement differs from fill evidence')
    account=next((e for e in reversed(observed) if e['id']<terminal[0]['id']),None)
    _require(account and account['id']>max(samples[-1]['id'],last_fill),'missing settlement equity sample')
    value=json.loads(account['detail'])
    _require(value.get('stage')=='settlement' and
             value['account_ms']==result['account_ms']>=result['settled_ms']
             and value['equity']==result['settlement_equity'],'settlement account sample mismatch')
    _match_position(value,plan['coin'],_decimal(result['position']))


def _match_position(sample,coin,quantity):
    _require('marked' in sample,'missing marked inventory')
    marked=sample['marked']
    if not quantity:
        _require(marked is None,'unexpected marked position')
    else:
        _require(type(marked) is dict and marked.get('coin')==coin and 'size' in marked and
                 _decimal(marked['size'])==quantity,'missing or incorrect marked inventory')


def _sdk_reservations(events,intents):
    """Reconstruct permission to hand off an SDK action, never infer delivery."""
    orders={row['ref']:row for row in intents}
    checks=dict(reservations=0,withheld=[],rejected_snapshots=[])
    last=0
    slot=None
    for event in events:
        kind,ref=event['kind'],event['ref']
        if kind=='account_regression':
            sample=json.loads(event['detail'])
            checks['rejected_snapshots'].append({k:sample[k] for k in ('stage','account_ms','through')})
        if kind in ('rejected','uncertain'):
            x=json.loads(event['detail'])
            if 'stage' in x:
                _require(ref in orders and x['stage'] in ('request','reservation','authority','deadline')
                         and x['reason']==('testnet transport veto' if kind=='rejected' else
                                           'testnet cancel veto'),'unknown transport veto')
                checks['withheld'].append(dict(ref=ref,stage=x['stage'],
                                               action='order' if kind=='rejected' else 'cancelByCloid'))
        if kind in ('intent','cancel_intent'):
            slot=(ref,'order' if kind=='intent' else 'cancelByCloid')
            continue
        if kind!='sdk_reservation':
            if kind in TERMINAL or kind in ('ack','uncertain','cancel_reply','order_seen'):
                slot=None
            continue
        x=json.loads(event['detail'])
        _require(type(x) is dict and set(x)=={'start','expiry','nonce','action','cloid'} and
                 ref in orders and slot==(ref,x['action']) and
                 all(type(x[k]) is int for k in ('start','expiry','nonce')),
                 'unbound SDK reservation')
        row=orders[ref]
        expected=(json.loads(row['plan'])['expiry'] if x['action']=='order' else x['start']+5000)
        _require(x['cloid']==row['cloid'] and last<x['nonce'] and
                 row['ts']<=x['start']<=x['nonce']<x['expiry']==expected,
                 'SDK sequence or deadline mismatch')
        last=x['nonce']
        checks['reservations']+=1
        slot=None
    return checks


def _account_clock(events,stops):
    """A discarded snapshot cannot become the basis of a later confirmation."""
    through=0
    current=False
    for event in events:
        kind=event['kind']
        if kind not in ('equity','account_regression','position_flat','confirmed_flat'):
            continue
        sample=json.loads(event['detail'])
        stamp=sample['account_ms']
        _require(type(stamp) is int and stamp>0,'invalid account time')
        if kind=='equity':
            _require(stamp>=through,'account clock regressed')
            through=stamp
            current=True
        elif kind=='account_regression':
            _require(stops and stops[0]['id']<event['id'] and stamp<through and
                     sample['through']==through and
                     sample['stage'] in ('poll','flat','preflight','settlement'),
                     'invalid rejected account time')
            current=False
        else:
            _require(current and stamp==through,'flat time differs from accepted account')


def _margin_review(events,intents,coin,stops):
    """Verify recorded stops even when a subsequent poll shows an affordable position."""
    position=D(0)
    examined=0
    breaches=[]
    for event in events:
        kind=event['kind']
        if kind in TERMINAL:
            terminal=json.loads(event['detail'])
            if 'position' in terminal:
                position=_decimal(terminal['position'])
        if kind!='equity':
            continue
        sample=json.loads(event['detail'])
        _require(sample.get('stage') in ('poll','flat','preflight','settlement') and
                 'marked' in sample and 'margin_stop' in sample,'missing margin observation')
        if sample['stage']!='settlement':
            _match_position(sample,coin,position)
        data=sample['marked']
        _require(data is None or type(data) is dict,'invalid margin observation')
        equity=_decimal(sample['equity'])
        breach=venue_margin.violation(data,equity)
        _require(sample['margin_stop']==breach,'incorrect margin verdict')
        if data is not None:
            examined+=1
        if breach:
            _require(stops and stops[0]['id'] <= event['id']+1,'margin breach without immediate stop')
            breaches.append(dict(event=event['id'],stage=sample['stage'],reason=breach,
                                 account_ms=sample['account_ms'],equity=str(equity),
                                 cap=str(min(D(20),equity*D('.05'))),marked=data))
    opening=None
    if intents:
        plan=json.loads(intents[0]['plan'])
        margin=plan['margin']
        opening=dict(leverage=margin['data']['leverage'],mark=margin['data']['markPx'],
                     gross=plan['exposure'],request_ms=margin['received']-margin['start'])
    return dict(opening=opening,held_samples=examined,breaches=breaches)


def _hold_review(events, intents, permit, stops):
    """Bind each recorded hold evaluation to inventory, account, signal and quote."""
    count = 0
    previous_book = previous_paper = 0
    position = D(0)
    for i, event in enumerate(events):
        if event['kind'] in TERMINAL:
            result = json.loads(event['detail'])
            if 'position' in result:
                position = _decimal(result['position'])
        if event['kind'] != 'hold_check':
            continue
        _require(i and intents and intents[0]['opening'] and position and event['ref']==ENTRY
                 and (not stops or event['id'] < stops[0]['id']), 'hold outside active position')
        row = intents[0]
        plan = json.loads(row['plan'])
        poll = events[i-1]
        _require(poll['kind']=='equity' and poll['ref']==ENTRY, 'hold without preceding poll')
        sample = json.loads(poll['detail'])
        x = json.loads(event['detail'])
        _require(type(x) is dict and set(x)=={'at','entry_ms','account_ms','paper_ms',
                 'model','fraction','position','book'}, 'incomplete hold evidence')
        _require(sample['stage']=='poll' and not sample['margin_stop']
                 and sample['account_ms']==x['account_ms'] and str(position)==x['position'],
                 'hold poll mismatch')
        _match_position(sample,permit.coin,position)
        ask = ioc_depth.prices(x['book'],permit.coin,plan['instrument']['digits'])[1][0][0]
        _require(abs(position)*ask <= min(D(20),_decimal(sample['equity'])*D('.05')),
                 'hold above exposure limit')
        at, paper, book = x['at'], x['paper_ms'], x['book']['time']
        _require(all(type(x[k]) is int for k in ('at','entry_ms','account_ms','paper_ms'))
                 and x['entry_ms']==row['ts'] and 0<=at-row['ts']<MAX_HOLD
                 and poll['ts']<=at<=event['ts'] and book>=max(previous_book,plan['book_ms'])
                 and all(-1000<=at-t<=10_000 for t in (book,x['account_ms'])),
                 'invalid hold clock')
        _require(x['model']==permit.model and x['fraction']==plan['paper_fraction']
                 and paper>=max(plan['paper_ms'],previous_paper)
                 and 0<=at-paper<=90_000 and at//HOUR==paper//HOUR, 'invalid hold signal')
        previous_book, previous_paper = book, paper
        count += 1
    return count


def replay(path, *, check_guard=False):
    """Report the last recorded state. This cannot attest to current exchange inventory."""
    path = Path(path).resolve()
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.execute('BEGIN')
        db.row_factory=sqlite3.Row
        _require(db.execute('PRAGMA quick_check').fetchone()[0]=='ok','unreadable testnet journal')
        owner = db.execute('SELECT account FROM owner').fetchone()[0]
        run = db.execute('SELECT * FROM rehearsal WHERE id=1').fetchone()
        namespace = db.execute('SELECT namespace FROM identity WHERE singleton=1').fetchone()[0]
        permit = Approval(**json.loads(run['approval']))
        permit.validate()
        _require(permit.owner==owner,'wrong journal owner')
        witness=execution_guard.Witness(permit,Path(run['origin']),path)
        budget=owner_budget.statement(db,witness.key)
        binding=witness.inspect(db) if check_guard else None
        events = list(db.execute('SELECT * FROM events ORDER BY id'))
        intents = list(db.execute('SELECT * FROM intents ORDER BY rowid'))
    approvals = [e for e in events if e['kind']=='approval']
    _require(len(approvals)==1 and json.loads(approvals[0]['detail'])==json.loads(run['approval']),
             'approval record missing or inconsistent')
    stops = [e for e in events if e['kind']=='stop']
    _require(len(stops)==int(bool(run['halt'])) and
             (not stops or json.loads(stops[0]['detail'])['reason']==run['halt']),
             'stop record mismatch')
    _account_clock(events,stops)
    transport=_sdk_reservations(events,intents)
    observed = [e for e in events if e['kind']=='equity']
    observations = [_decimal(json.loads(e['detail'])['equity']) for e in observed]
    if observations:
        _require(max(observations)==_decimal(run['peak']) and observations[0]==_decimal(run['initial']),
                 'equity record mismatch')
        peak = observations[0]
        for e, value in zip(observed, observations):
            peak = max(peak, value)
            _require(_decimal(json.loads(e['detail'])['peak']) == peak, 'equity peak mismatch')
            if value<=0 or observations[0]-value>=1 or peak-value>=D('1.50'):
                _require(stops and (stops[0]['id']<=e['id'] or
                         (stops[0]['id']==e['id']+1 and run['halt']=='testnet loss limit')),
                         'loss observation without a stop')
    equity_delta = observations[-1]-observations[0] if observations else None
    fees = gross = turnover = shortfall = position = D(0)
    fills = 0
    pending,seen_orders,seen_fills = [],set(),set()
    detail=[]
    event_intents=[e['ref'] for e in events if e['kind']=='intent']
    _require(event_intents==[x['ref'] for x in intents],'intent sequence mismatch')
    _require(all(e['ref'] in event_intents for e in events
                 if e['kind'] in ('fills_seen','fill_conflict')),'fill evidence without an intent')
    latest_order_event=0
    for i,row in enumerate(intents):
        _require(not pending,'order while previous outcome uncertain')
        p = json.loads(row['plan'])
        ref = row['ref']
        req = _decimal(p['qty'])
        opened = bool(row['opening'])
        cid = '0x'+hashlib.sha256(f'testnet/{owner}/{namespace}/{ref}'.encode()).hexdigest()[:32]
        _require(p['namespace']==namespace and p['cloid']==row['cloid']==cid
                 and p['coin']==permit.coin and p['reduce_only'] is not opened
                 and row['equity']==p['equity'] and _decimal(p['before'])==position,
                 'intent metadata mismatch')
        _require(opened==(i==0) and ref==(ENTRY if opened else f'rehearsal-exit-{i}'),
                 'unexpected order sequence')
        if opened:
            _require(req*(1 if permit.side=='long' else -1)>0 and p['model']==permit.model
                     and p['expiry']<=permit.valid_until_ms,'unauthorized entry')
        else:
            _require(req*position<0 and abs(req)<=abs(position) and stops,
                     'exit outside reduce-only policy')
        records=[e for e in events if e['ref']==ref]
        intent=next(e for e in records if e['kind']=='intent')
        _require(json.loads(intent['detail'])==p and approvals[0]['id']<intent['id']
                 and latest_order_event < intent['id'],
                 'order plan differs from event')
        sample = next((e for e in reversed(observed) if e['id'] < intent['id']),None)
        _require(sample is not None and sample['id'] > latest_order_event,
                 'missing preflight equity observation')
        _check_limits(row,p,json.loads(sample['detail']),permit)
        _require(p['instrument']==json.loads(intents[0]['plan'])['instrument'],
                 'testnet instrument changed during rehearsal')
        if not opened:
            _require(stops[0]['id']<intent['id'],'exit before stop')
        if opened and stops and intent['id']>stops[0]['id']:
            _require(row['state']=='rejected' and not any(e['kind']=='ack' for e in records),
                     'entry after stop')
        terminal=[e for e in records if e['kind'] in TERMINAL]
        _venue_history(records,row,p,terminal,observed)
        if row['state'] not in TERMINAL:
            _require(not terminal,'lost terminal state')
            pending.append(ref)
            continue
        result=json.loads(row['result'])
        _require(len(terminal)==1 and terminal[0]['id']>intent['id']
                 and terminal[0]['kind']==result['state']==row['state'] and result['ref']==ref
                 and json.loads(terminal[0]['detail'])=={k:v for k,v in result.items() if k not in ('ref','state')},
                 'terminal record mismatch')
        latest_order_event=terminal[0]['id']
        if 'oid' not in result:
            _require(row['state']=='rejected' and 'reason' in result,'missing venue identifier')
            detail.append(dict(ref=ref,state='rejected'))
            continue
        oid=result['oid']
        _require(oid not in seen_orders,'order identifier reused')
        seen_orders.add(oid)
        batch=_batch(result['fills'],p,oid,result['order_time'],result['settled_ms'])
        signed=batch['filled'].copy_sign(req)
        _require(_decimal(result['qty'])==signed and _decimal(result['position'])==batch['position']
                 and all(_decimal(result[k])==batch[k] for k in ('fees','realized','notional'))
                 and _decimal(result['net_closed_after_fees'])==batch['realized']-batch['fees'],
                 'fill totals mismatch')
        if signed:
            _require(result['state']==('filled' if signed==req else 'partial'),'wrong fill classification')
        else:
            _require(result['state'] in ('canceled','rejected'),'missing execution')
        for f in batch['fills']:
            key=(f['coin'],f['time'],f['tid'])
            _require(key not in seen_fills,'duplicate trade identifier')
            seen_fills.add(key)
        mid=(_decimal(p['bid'])+_decimal(p['ask']))/2
        impact=batch['notional'].copy_sign(signed)-signed*mid
        # Compare only what traded. A partial reduction may see more liquidity than
        # was displayed. Avoid extrapolating prices in that case.
        cost_vs_book = None
        if signed:
            ladder=ioc_depth.prices(p['book'],p['coin'],p['instrument']['digits'])
            estimate=ioc_depth.walk(ladder,signed,_decimal(p['price']))
            if estimate['full']:
                cost_vs_book=str(batch['notional'].copy_sign(signed) -
                                 _decimal(estimate['notional']).copy_sign(signed))
        shortfall+=impact
        position=batch['position']
        fees+=batch['fees']
        gross+=batch['realized']
        turnover+=batch['notional']
        fills+=len(batch['fills'])
        detail.append(dict(ref=ref,state=result['state'],qty=str(signed),fees=str(batch['fees']),
                           midpoint_cost=str(impact),position=str(position),
                           additional_cost_vs_displayed=cost_vs_book,
                           full_request_displayed=p['depth']['requested']['full']))
    confirmation=next((e for e in reversed(events) if e['kind']=='confirmed_flat'),None)
    confirmed=bool(confirmation and confirmation['id']>latest_order_event and not pending and not position
                   and json.loads(confirmation['detail']).get('state')=='flat')
    accounting=settlement.replay(events, observed, confirmation if confirmed else None, intents,
                                 permit.coin, gross, fees)
    if confirmed and binding:
        _require(not binding['awaiting_flat_observation'],'unreleased execution journal')
    return dict(environment='testnet',historical_only=True,coin=permit.coin,model=permit.model,
                transport=transport,hold_checks=_hold_review(events,intents,permit,stops),
                instrument=json.loads(intents[0]['plan'])['instrument'] if intents else None,
                host_guard=binding,owner_entry_number=budget['sequence'] if budget else None,
                prior_openings_in_window=len(budget['active']) if budget else None,
                accounting=accounting,margin=_margin_review(events,intents,permit.coin,stops),
                fill_conflicts=[e['ref'] for e in events if e['kind']=='fill_conflict'],
                halt=run['halt'],pending=pending,last_recorded_position=str(position),
                last_confirmed_flat_ms=confirmation['ts'] if confirmed else None,
                fills=fills,orders=detail,turnover=str(turnover),fees=str(fees),
                realized_before_fees=str(gross),realized_after_fees=str(gross-fees),
                midpoint_cost_included_in_prices=str(shortfall),
                sampled_equity_change=str(equity_delta) if equity_delta is not None else None,
                other_equity_change=str(equity_delta-gross+fees) if confirmed and equity_delta is not None else None)


def main(argv=None):
    """Local report only. A zero exit code is never a trading authorization."""
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('journal', type=Path, help='dedicated testnet rehearsal SQLite journal')
    parser.add_argument('--check-guard',action='store_true',help='require the original host and journal index')
    args = parser.parse_args(argv)
    try:
        report = replay(args.journal,check_guard=args.check_guard)
    except Exception as exc:
        print(json.dumps(dict(state='review_required', historical_only=True,
                              error=type(exc).__name__)))
        return 2
    print(json.dumps(report, indent=2, allow_nan=False))
    cash = report['accounting']
    if args.check_guard and report['host_guard']['closing_audit_committed'] is False:
        return 1
    return 0 if cash['state']=='reconciled' and cash['round_trip'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
