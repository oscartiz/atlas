"""One synchronized cycle on public data. No signing module, credentials or exchange writes."""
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
import math
import evaluation
import hourly

import cohort
import discovery
import journal
import lab
import liquidations
import market
import risk
import research
import shadowbreak
from history import (COINS, BAR, HOUR, DAY, now, digest, load, save, extend, require_grid,
                     canonical, ROOT, STATE)

FRESH = 180_000
POLICY_ID = cohort.fingerprint()


def evidence():
    report = json.loads(research.REPORT.read_text())
    plan = json.loads(research.PLAN.read_text())
    if digest(plan)!=report['plan_sha256'] or plan['code']!=research.code_id():
        raise RuntimeError("model, strategy or research lock changed")
    corrected = json.loads(evaluation.CORRECTION.read_text())
    second = json.loads(hourly.DIAGNOSTIC.read_text())
    if (digest(report)!=corrected['original_sha256'] or
        digest(corrected)!=second['corrected_sha256'] or
        any(x['selected']!=plan['selected'] for x in (report,corrected,second))):
        raise RuntimeError('replay linkage failed')
    second['base'] = research.compact(corrected['rows'][0])
    return second


def enrich(snapshot, last, liq, t):
    out = {}
    for c,s in snapshot.items():
        mid,spread = risk.check_book(s,t)
        bid,ask = [sum(x[0]*x[1] for x in levels[:5]) for levels in [s['bids'],s['asks']]]
        old = last.get(c,s)
        oi_drop = max(0.,1-s['oi']/max(1.,old['oi']))
        shock = abs(s['mark']/old['mark']-1)
        stress = min(1.,25*oi_drop+50*shock)
        z = liq['totals'][c] if liq and 0<=t-liq['t']<=15*60_000 else None
        usd = z['long']+z['short'] if z else None
        reason = None
        if stress>.8 or (usd is not None and usd>max(1e6,.003*s['volume'])):
            reason = 'Liquidation or open interest shock'
        elif abs(s['funding'])>.0005:
            reason = 'Extreme funding'
        elif abs(s['mark']/s['oracle']-1)>.005:
            reason = 'Oracle divergence'
        elif spread>risk.LIMITS.max_spread_bps:
            reason = 'Wide spread'
        elif s['oi']<=0 or s['volume']<1e7 or min(bid,ask)<10_000:
            reason = 'Insufficient liquidity'
        out[c] = dict(coin=c,mark=s['mark'],mid=mid,oi=s['oi'],volume=s['volume'],
            funding=s['funding'],oracle=s['oracle'],spread_bps=spread,imbalance=(bid-ask)/(bid+ask),
            stress=stress,liquidation_usd=usd,liquidations=z,block=reason)
    if set(out)!=set(COINS):
        raise ValueError('incomplete universe')
    return out


def trade(book, forecast, features, snapshot, t, log, forced=None):
    a = book['a']
    marks = {c:x['mark'] for c,x in features.items()}
    stop = risk.monitor(a,t,marks) or forced
    eq = risk.portfolio(a,marks)['equity']
    tag = forecast['id']
    if book.get('tag')!=tag:
        book.update(tag=tag,done={},targets={c:eq*leg['fraction'] for c,leg in forecast['legs'].items()})
        log('model',forecast['name']+' · '+tag,body=forecast)
    for c in COINS:
        leg = forecast['legs'][c]
        s = snapshot[c]
        x = features[c]
        p = a['pos'][c]
        bad_flow = (leg['fraction']*x['imbalance']<0 and abs(x['imbalance'])>.94)
        exits = book.setdefault('exits',{})
        gate = stop or exits.get(c) or x['block'] or ('Adverse order book' if bad_flow else None)
        pending = not book['done'].get(c)
        # Out-of-cycle interventions can only reduce. Wait for a new daily signal to re-enter.
        if stop or x['block'] in ('Liquidation or open interest shock','Extreme funding','Oracle divergence'):
            exits[c] = stop or x['block']
        if c in exits:
            book['targets'][c] = 0.
        position = p['qty']*marks[c]
        target = book['targets'][c]
        if not pending and target:
            target = position
        if gate:
            # A condition that bars entries must still permit a reversal's closing side.
            target = math.copysign(min(abs(position),abs(target)),target) if position*target>0 else 0.
        qty = risk.clip(a,marks,c,target,s['decimals'],bool(stop))
        reason = gate or leg['reason']
        if pending or qty or book.get('last_gate',{}).get(c)!=gate:
            log('decision',reason,c,dict(model=tag,want=book['targets'][c],qty=qty,
                allowed_target=target,guard=gate,confidence=leg['confidence'],features=x))
        book.setdefault('last_gate',{})[c] = gate
        if not qty:
            if not p['qty']:
                exits.pop(c,None)
            if not gate or not book['targets'][c]:
                book['done'][c] = True
            continue
        ref = digest([forecast['name'],t,c,qty])[:24]
        log('order',f'IOC {qty:+.6f}',c,dict(ref=ref,qty=qty,model=tag,
            levels=s['asks'] if qty>0 else s['bids']))
        sweep = risk.sweep(s,t,qty)
        if not sweep:
            log('cancel','No acceptable depth, retry on fresh book',c,dict(ref=ref))
            continue
        try:
            risk.verify_fill(a,marks,c,sweep,gate)
        except ValueError as exc:
            log('reject',str(exc),c,dict(ref=ref))
            continue
        units,px,mid = sweep
        old = p['qty']
        result = risk.post_fill(a,c,units,px,mid)
        book['fills'] = book.get('fills',0)+1
        if old and not p['qty']:
            exits.pop(c,None)
            book['trades'] = book.get('trades',0)+1
        log('fill',f'{units:+.6f} @ {px:,.3f}',c,dict(**result,reference=mid,ref=ref,model=tag))
        if abs(units-qty)>1e-10:
            log('cancel','Partial fill, residual canceled',c,dict(ref=ref,residual=qty-units))
        elif not gate and not risk.clip(a,marks,c,target,s['decimals']):
            book['done'][c] = True
        stop = risk.monitor(a,t,marks) or forced
    if stop:
        for c,p in a['pos'].items():
            if p['qty']:
                book.setdefault('exits',{})[c] = stop
    m = risk.portfolio(a,marks)
    book['worst'] = max(book.get('worst',0.),m['drawdown'])
    return m


def book_log(emit,name,primary):
    def log(kind,message,coin='',body=None):
        if name==primary:
            emit(kind,message,coin,body)
        else:
            emit('shadow.'+kind,message,coin,dict(name=name,data=body))
    return log


def clear_funding(s, books, primary, snap, events, current, emit):
    """Capture exchange-hour inventory even if rates have not been published yet."""
    pending = s.setdefault('obligations',[])
    first = s['funding_at'] if s['funding_at'] is not None else current
    for h in range(first+HOUR,current+1,HOUR):
        for name,b in books.items():
            for c,p in b['a']['pos'].items():
                if p['qty']:
                    pending.append(dict(h=h,name=name,coin=c,qty=p['qty'],oracle=snap[c]['oracle'],
                                        oracle_time=snap[c]['t'],pricing='first post-boundary oracle'))
    s['funding_at'] = current
    left = []
    for item in pending:
        c,h,name = item['coin'],item['h'],item['name']
        rate = events.get(c,{}).get(h)
        if rate is None:
            left.append(item)
            continue
        a = books[name]['a']
        usd = -item['qty'] * item['oracle'] * rate
        if not math.isfinite(usd) or abs(rate)>.005001:
            raise ValueError('invalid funding settlement')
        a['cash'] += usd
        a['funding'] += usd
        book_log(emit,name,primary)('funding',f'Funding {usd:+.4f} USD',c,
            dict(**item,rate=rate,usd=usd))
    s['obligations'] = left
    return 'Funding incomplete' if left else None


def apply(db,t,fc,snap,events,liq,liq_checked,*,fault=None,degraded=None,trial=None):
    """Atomic ledger + account + uptime. Retry after rollback gets a new observation."""
    primary = next(iter(fc))
    with journal.transaction(db,t) as (s,emit):
        last = s['last_ok']
        if last and t<=last:
            raise ValueError('non-monotone observation')
        if s['model'] and s['model']['name']!=primary:
            raise ValueError('incumbent change requires new trial')
        epoch = (t-BAR)//DAY*DAY
        if any(v['asof']!=epoch for v in fc.values()):
            raise ValueError('expired signal')
        previous = {x['coin']:x for x in s['markets']} if last and t-last<=FRESH else {}
        metrics = enrich(snap,previous,liq,t)
        if any(x not in fc for x in s.get('shadows',{})):
            raise ValueError('missing existing shadow account')
        if not last:
            s['started'] = t
            emit('start','Public data · isolated paper trial',body=dict(initial=risk.INITIAL))
        elif t-last>FRESH:
            s['gaps'] += 1
            emit('gap',f'{(t-last)/60000:.1f} minutes without observation, no backfilled trades')
        elif not degraded and not s['error'] and not s['a']['halt'] and not s['obligations']:
            s['covered'] += t-last
        if s['error'] and not degraded:
            emit('recovery',f"Fresh books after {s['failures']} failed cycle(s)")
        if trial and trial.get('id')!=(s.get('trial') or {}).get('id'):
            if 'error' in trial:
                emit('warning','Discovery isolated | '+trial['error'])
            else:
                emit('discovery',trial['chosen']+(' · shadow eligible' if trial['historical_pass']
                                                   else ' · remains flat'),body=trial)
            s['trial'] = trial
        books = {primary:s}
        for name in list(fc)[1:]:
            books[name] = s.setdefault('shadows',{}).setdefault(name,dict(a=risk.account(),started=t,covered_at_start=s['covered']))
        blocked = clear_funding(s,books,primary,snap,events,t//HOUR*HOUR,emit)
        if blocked:
            emit('warning','Pending hourly rates, reduce only')
        if degraded:
            emit('error',degraded)
            blocked = degraded
        if liq_checked!=s['liq_checked']:
            if not liq:
                emit('warning','Liquidation aggregate unavailable · using OI/price proxy')
            else:
                emit('liquidations','1h totals · Hyperliquid Watch',body=liq)
        s.update(liquidations=liq,liq_checked=liq_checked)
        marks = {c:v['mark'] for c,v in metrics.items()}
        before = s['a']['halt'] or s['a']['daily_stop']
        for name,b in books.items():
            stats = trade(b,fc[name],metrics,snap,t,book_log(emit,name,primary),blocked or s['a']['halt'])
            if name==primary:
                main = stats
        after = s['a']['halt'] or s['a']['daily_stop']
        if after and not before:
            emit('control',s['a']['halt'] or 'Daily loss limit')
        if fault:
            fault()
        views = []
        for c,x in metrics.items():
            p = s['a']['pos'][c]
            leg = fc[primary]['legs'][c]
            target = s['targets'][c]
            views.append(dict(**x,position=p['qty'],notional=p['qty']*marks[c],entry=p['entry'],
                    unrealized=p['qty']*(marks[c]-p['entry']),regime=leg['regime'],
                    signal='flat' if not target else 'long' if target>0 else 'short',
                    target=target,confidence=leg['confidence'],reason=s['last_gate'][c] or leg['reason']))
        if not s['model'] or s['model']['id']!=fc[primary]['id']:
            s['model'] = fc[primary]
        s['review'] = lab.review(books,marks,s['covered'],t)
        if not last or t//DAY!=last//DAY:
            emit('review','Prospective comparison · no automatic promotion',body=s['review'])
        s.update(last_ok=t,markets=views,error=degraded,failures=s['failures']+1 if degraded else 0)
        emit('mark','Paper checkpoint',body=dict(stats=main,markets=metrics,covered=s['covered'],
             model=s['model']['id'],policy=POLICY_ID,unsettled=bool(s['obligations']),
             degraded=bool(degraded),halted=[name for name,b in books.items() if b['a']['halt']],
             shadow_net={x['name']:x['net'] for x in s['review']['rows']}))
        db.execute('INSERT INTO curve VALUES(?,?,?)',(t,main['equity'],s['covered']))
    return main


class Feed:
    def __init__(self,directory=STATE):
        self.report = evidence()
        self.path = directory / 'rolling.gz'
        data = load()
        if digest(data)!=self.report['data_sha256']:
            raise ValueError('corpus integrity failure')
        self.data = load(self.path) if self.path.exists() else data
        if any(self.data[c][:len(data[c])]!=data[c] for c in COINS):
            raise ValueError('rolling corpus prefix differs')
        for c in COINS:
            require_grid(self.data[c],data[c][0]['t'],self.data[c][-1]['t']+BAR,BAR,c)
        self.fc = None
        self.trial = None

    def refresh(self, cutoff):
        end = cutoff + BAR
        if any(self.data[c][-1]['t']+BAR!=end for c in COINS):
            candidate = extend({c:list(self.data[c]) for c in COINS},end)
            for c in COINS:
                require_grid(candidate[c],candidate[c][0]['t'],end,BAR,c)
            save(self.path,candidate)
            self.data = candidate
        self.fc = lab.forecasts(self.data,self.report['selected'])
        shadowbreak.attach(self.fc,self.data,cutoff)
        self.fc[cohort.LONG] = cohort.signal(cutoff)

    def step(self,db):
        s = journal.read(db)
        t = now()
        cutoff = (t-BAR)//DAY*DAY
        degraded = None
        try:
            if not self.fc or next(iter(self.fc.values()))['asof']!=cutoff:
                self.refresh(cutoff)
                week = cutoff-((cutoff//DAY+3)%7)*DAY
                try:
                    prior = s.get('trial') or {}
                    self.trial = (prior if prior.get('week')==week and 'error' not in prior
                                  else discovery.run(self.data,s.get('review')))
                    discovery.attach(self.fc,self.trial,s.get('review'))
                except Exception as exc:
                    msg = str(exc)[:120]
                    self.trial = dict(id=digest(msg),error=msg,week=week)
                    self.fc[discovery.NAME] = dict(name=discovery.NAME,asof=cutoff,
                        id=f"discovery-unavailable-{cutoff}",legs={c:dict(fraction=0.,
                        confidence=0.,regime='Unavailable',reason='Shadow model offline') for c in COINS})
            fc = self.fc
        except Exception as exc:
            # A failure of the predictive layer must not prevent risk exits.
            degraded = f"Forecast unavailable | {type(exc).__name__} | {str(exc)[:150]}"
            fc = {name:dict(name=name,asof=cutoff,id=f"protect-{cutoff}",
                  legs={c:dict(fraction=0.,confidence=0.,regime="Unavailable",
                          reason="Protective exit") for c in COINS})
                  for name in [self.report['selected'],*s.get('shadows',{})]}
        liq,checked = s['liquidations'],s['liq_checked']
        if t-checked>=10*60_000:
            checked = t
            try:
                liq = liquidations.fetch()
            except (OSError,KeyError,ValueError,TypeError):
                liq = None
        rates = {}
        hour = now()//HOUR*HOUR
        start = min([x['h'] for x in s.get('obligations',[])]+[(s['funding_at'] or hour)+HOUR])
        if start<=hour:
            for c in COINS:
                try:
                    rates[c] = {x['t']:x['rate'] for x in market.funding(c,start,hour+HOUR)}
                except (OSError,ValueError,KeyError):
                    rates[c] = {}
        snap = market.snapshots(COINS)
        t = now()
        if t//HOUR*HOUR!=hour:
            raise ValueError('funding boundary during collection, resample')
        return apply(db,t,fc,snap,rates,liq,checked,degraded=degraded,trial=getattr(self,'trial',None))
