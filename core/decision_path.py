"""Rebuild targets and order requests from paper models, aggregate markets and held inventory.

This observer consumes the cash auditor's transactions. It never asks for another
quote, changes an account or infers missing order book sizes.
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
from collections import Counter
import math
from history import BAR,COINS,DAY,canonical,digest
import paper
from paper_audit import check,ACTIONS
import risk

PRECISION={'BTC':5,'ETH':4}


def check_snapshot(snapshot,t,previous,liquidations,metrics):
    check(set(snapshot)==set(COINS),'incomplete decision quote')
    for c in COINS:
        x=snapshot[c]
        check(x['decimals']==PRECISION[c] and type(x['t']) is int and
              x['oi']>=0 and x['volume']>=0 and x['oracle']>0 and x['mark']>0
              and abs(x['funding'])<=.005,'invalid decision quote')
        for side,direction in (('bids',-1),('asks',1)):
            levels=x[side]
            check(levels and all(len(pair)==2 and all(type(v) in (int,float)
                  and math.isfinite(v) and v>0 for v in pair) for pair in levels)
                  and all(direction*(b[0]-a[0])>0 for a,b in zip(levels,levels[1:])),
                  'invalid depth order')
    check(paper.enrich(snapshot,previous,liquidations,t)==metrics,'two-sided quote does not explain mark')


def check_features(metrics,t,previous,liquidations):
    """Replay context vetoes. Five-level liquidity needs the separately saved books."""
    check(set(metrics)==set(COINS),'incomplete features')
    for c,x in metrics.items():
        check(x['coin']==c and min(x['mid'],x['mark'],x['oracle'],x['spread_bps'])>0
              and abs(x['mid']/x['mark']-1)<=.01 and abs(x['imbalance'])<=1
              and min(x['volume'],x['oi'])>=0 and abs(x['funding'])<=.005,
              'invalid market feature')
        last=previous.get(c,x)
        change=abs(x['mark']/last['mark']-1)
        shock=min(1.,25*max(0.,1-x['oi']/max(1.,last['oi']))+50*change)
        z=liquidations['totals'][c] if liquidations and 0<=t-liquidations['t']<=900_000 else None
        usd=z['long']+z['short'] if z else None
        check(x['stress']==shock and x['liquidations']==z and x['liquidation_usd']==usd,
              'unexplained stress or liquidation indicator')
        block=None
        if shock>.8 or (usd is not None and usd>max(1e6,.003*x['volume'])):
            block='Liquidation or open interest shock'
        elif abs(x['funding'])>.0005:
            block='Extreme funding'
        elif abs(x['mark']/x['oracle']-1)>.005:
            block='Oracle divergence'
        elif x['spread_bps']>risk.LIMITS.max_spread_bps:
            block='Wide spread'
        elif x['oi']<=0 or x['volume']<1e7 or x['block']=='Insufficient liquidity':
            block='Insufficient liquidity'
        check(x['block']==block,'unexplained market veto')


class Trader:
    """Replay each account's decision state and require the correct event or silence."""
    def __init__(self,name):
        self.name=name
        self.account=risk.account()
        self.model=None
        self.exits={}
        self.gates={}
        self.trades=0
        self.fills=0
        self.counts=Counter()
        self.reasons=Counter()

    def feedback(self,marks):
        a=self.account
        return dict(name=self.name,net=risk.portfolio(a,marks)['equity']/risk.INITIAL-1,
                    round_trips=self.trades,halt=a['halt'])

    def apply(self,t,model,metrics,snapshot,events,forced):
        a=self.account
        marks={c:metrics[c]['mark'] for c in COINS}
        stop=risk.monitor(a,t,marks) or forced
        if self.model!=model['id']:
            self.model=model['id']
            eq=risk.portfolio(a,marks)['equity']
            self.targets={c:eq*model['legs'][c]['fraction'] for c in COINS}
            self.done={}
        it=iter(events)
        def take(kind,c):
            item=next(it,None)
            check(item and item[0]==kind and item[1]==c,
                  f'{self.name} {c} missing or misplaced {kind} at {t}')
            return item[2],item[3]
        for c in COINS:
            self.counts['checks']+=1
            x=metrics[c]
            leg=model['legs'][c]
            held=a['pos'][c]['qty']
            pending=not self.done.get(c)
            imbalance=x['imbalance']
            flow='Adverse order book' if abs(imbalance)>.94 and leg['fraction']*imbalance<0 else None
            gate=stop or self.exits.get(c) or x['block'] or flow
            if stop or x['block'] in ('Liquidation or open interest shock','Oracle divergence','Extreme funding'):
                self.exits[c]=stop or x['block']
            if c in self.exits:
                self.targets[c]=0.
            want=self.targets[c]
            signed_usd=held*marks[c]
            target=want if pending or not want else signed_usd
            if gate:
                target=math.copysign(min(abs(signed_usd),abs(target)),target) if signed_usd*target>0 else 0.
            qty=risk.clip(a,marks,c,target,PRECISION[c],bool(stop))
            if pending or qty or self.gates.get(c)!=gate:
                msg,p=take('decision',c)
                expected=dict(model=self.model,want=want,qty=qty,allowed_target=target,
                              guard=gate,confidence=leg['confidence'],features=x)
                check(canonical(expected)==canonical(p) and msg==(gate or leg['reason']),
                      f'{self.name} {c} decision differs at {t}')
                self.counts['decisions']+=1
                if gate:
                    self.counts['guarded']+=1
                    self.reasons[gate]+=1
                if not qty:
                    self.counts['no_order']+=1
                if not leg['fraction']:
                    self.counts['zero_signal']+=1
            self.gates[c]=gate
            if not qty:
                if not held:
                    self.exits.pop(c,None)
                if not gate or not want:
                    self.done[c]=True
                continue
            self.counts['orders']+=1
            msg,order=take('order',c)
            ref=digest([self.name,t,c,qty])[:24]
            check(order['ref']==ref and order['qty']==qty and order['model']==self.model
                  and msg==f'IOC {qty:+.6f}','incorrect order request')
            if snapshot is not None:
                check(order['levels']==snapshot[c]['asks' if qty>0 else 'bids'],
                      'trade used another order book')
                sweep=risk.sweep(snapshot[c],t,qty)
            else:
                # Early observations preserved the traded side, but no simultaneous
                # opposite depth. The independent decimal auditor rewalks each fill.
                sweep=None
            outcome=next(it,None)
            check(outcome and outcome[1]==c and outcome[3]['ref']==ref,'order has no outcome')
            kind,_,message,fill=outcome
            if snapshot is not None:
                expected='cancel' if sweep is None else 'fill'
                if sweep:
                    try:
                        risk.verify_fill(a,marks,c,sweep,gate)
                    except ValueError as exc:
                        check(message==str(exc),'incorrect rejection reason')
                        expected='reject'
                check(kind==expected,'order outcome differs from recorded book')
            if kind!='fill':
                check(kind in ('cancel','reject'),'invalid order outcome')
                if kind=='reject' and snapshot is None:
                    self.counts['early_rejects']+=1
                continue
            units,px,mid=fill['qty'],fill['px'],fill['reference']
            if snapshot is not None:
                check((units,px,mid)==sweep,'execution differs from the original book')
            risk.verify_fill(a,marks,c,(units,px,mid),gate)
            result=risk.post_fill(a,c,units,px,mid)
            check(dict(**result,reference=mid,ref=ref,model=self.model)==fill,'post-fill accounting differs')
            self.fills+=1
            if held and not a['pos'][c]['qty']:
                self.exits.pop(c,None)
                self.trades+=1
            if abs(qty-units)>1e-10:
                _,residual=take('cancel',c)
                check(residual==dict(ref=ref,residual=qty-units),'partial order residual')
            elif not gate and not risk.clip(a,marks,c,target,PRECISION[c]):
                self.done[c]=True
            stop=risk.monitor(a,t,marks) or forced
        check(next(it,None) is None,f'{self.name} unexpected action at {t}')
        if stop:
            self.exits.update({c:stop for c,p in a['pos'].items() if p['qty']})

    def final(self,state):
        for field,value in (('a',self.account),('tag',self.model),('targets',self.targets),
                            ('done',self.done),('last_gate',self.gates),('exits',self.exits)):
            check(state.get(field,{})==value,f'{self.name} closing {field} differs')
        check(state.get('trades',0)==self.trades and state.get('fills',0)==self.fills,
              'inconsistent position counts')
        return dict(name=self.name,**self.counts,fills=self.fills,closed=self.trades,
                    guards=dict(self.reasons),model=self.model)

