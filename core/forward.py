"""Read-only prospective evidence. No deployment or signing functions."""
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
from statistics import fmean, stdev
from math import sqrt
from history import DAY, HOUR
from research import interval
from model import BENCH
from risk import INITIAL


def summarize(db, state, now_ms):
    """Daily portfolio comparisons use consecutive, well-observed UTC days only."""
    daily = {}
    for t,raw in db.execute("""SELECT t,body FROM ledger WHERE id IN (
        SELECT max(id) FROM ledger WHERE kind='mark' AND t<? GROUP BY t/86400000)
        ORDER BY t""",(now_ms//DAY*DAY,)):
        record = json.loads(raw)
        daily[t//DAY] = (t,record['covered'],record.get('shadow_net') or record['shadow_equity'])
    name = (state.get('model') or {}).get('name')
    pairs = []
    for d,(t,cov,values) in daily.items():
        if d-1 not in daily:
            continue
        prev,old,prior = daily[d-1]
        if (cov-old < DAY*.99 or (d+1)*DAY-t>180000 or d*DAY-prev>180000):
            continue
        if all(k in values and k in prior and prior[k]>-1 for k in (name,BENCH[1])):
            pairs.append([(1+values[k])/(1+prior[k])-1 for k in (name,BENCH[1])])
    legs = {c:[] for c in state['a']['pos']}
    # Assign delayed funding to the episode open at its scheduled hour.
    for t,c,kind,raw in db.execute("""SELECT t,coin,kind,body FROM ledger
                                       WHERE kind IN ('fill','funding') ORDER BY id"""):
        x = json.loads(raw)
        if kind=='funding':
            legs[c].append((x['h'],0,0.,x['usd']))
        else:
            legs[c].append((t,1,x['qty'],x['realized']-x['fee']))
    closed,unclosed = [],0.
    for c,events in legs.items():
        position = pnl = 0.
        for t,_,delta,cash in sorted(events,key=lambda e:e[:2]):
            position += delta
            pnl += cash
            if delta and abs(position)<1e-10:
                closed.append(pnl)
                position = pnl = 0.
        unclosed += pnl
    a = state['a']
    if abs(sum(closed)+unclosed+INITIAL-a['cash'])>1e-6:
        raise ValueError('trade attribution and cash differ')
    pending = bool(state.get('obligations'))
    def stats(xs):
        if len(xs)<30:
            return dict(sharpe=None,mean_daily_95=None)
        vol = stdev(xs)
        return dict(sharpe=fmean(xs)*sqrt(365)/vol if vol else None,mean_daily_95=interval(xs))
    return dict(observed_hours=state['covered']/HOUR,eligible_days=len(pairs),
            primary=stats([a for a,b in pairs]),trend=stats([b for a,b in pairs]),
            difference=stats([a-b for a,b in pairs]),closed_trades=len(closed),
            net_per_closed_trade=fmean(closed) if closed and not pending else None,
            funding_pending=pending,closed_net=sum(closed),open_cash_flow=unclosed,
            paper_only=True)


if __name__=='__main__':
    import journal
    from contextlib import closing
    from history import STATE,now
    with closing(journal.connect(STATE)) as db:
        journal.verify(db)
        with db:
            db.execute('BEGIN')
            print(json.dumps(summarize(db,journal.read(db),now()),indent=2))
