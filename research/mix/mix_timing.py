"""Post-study audit of funding history timestamps, never an input to portfolio selection."""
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
from decimal import Decimal
from math import isfinite

from history import BAR,DAY,HOUR,EVIDENCE,canonical,load,digest
import mix_quarantine as q
import mix_inputs as plan
import residual_search as past
from residual_model import check


PAGES=EVIDENCE/'mix-funding-wire.json.gz'
REPORT=EVIDENCE/'mix-timing.json'


def verify(data,wire):
    """Check the published time and rate before grouping any observation by hour."""
    check(set(data)==set(wire)==set(plan.LOTS),'incomplete funding panel')
    dates=list(range(past.RATES+HOUR,past.END+HOUR,HOUR))
    weekly=list(range(past.TEST,past.END,7*DAY))
    last={t:0 for t in weekly}
    largest=0
    slow={}
    original=0
    for c in plan.LOTS:
        events=wire[c]
        check(len(events)==len(dates),'missing hour')
        check(len(data[c])==past.DAYS*6,'incorrect bar history')
        previous=None
        for i,(t,x) in enumerate(zip(dates,events,strict=True)):
            check(x['coin']==c and type(x['time']) is int and
                  (previous is None or x['time']>previous) and
                  t-HOUR//2<=x['time']<t+HOUR//2,'invalid event clock')
            previous=x['time']
            row=data[c][(t-past.START-1)//BAR]
            check(row['t']+(i%4+1)*HOUR==t and len(row['rates'])==4 and
                  isfinite(row['rates'][i%4]) and
                  Decimal(str(row['rates'][i%4]))==Decimal(x['fundingRate']),
                  'archived funding changed')
            elapsed=x['time']-t
            largest=max(largest,abs(elapsed))
            if abs(elapsed)>30000:
                slow.setdefault(str(t),{})[c]=elapsed
            if t in last:
                last[t]=max(last[t],x['time'])
                original+=int(x['time']>t)
    # All earlier records are at least 30 minutes older than each cutoff.
    # A feed may still have been unavailable in real time, regardless of event timestamps.
    for t,stamp in last.items():
        check(t-HOUR//2<=stamp<t+BAR,'funding timestamp after first trade')
    check(len(last)==104 and weekly[26]==plan.STUDY,'weekly interval changed')
    return dict(contracts=len(data),events=len(dates)*len(data),
        per_contract=len(dates),max_abs_difference_ms=largest,over_30_seconds=slow,
        cutoffs=len(last),scored_cutoffs=len(last)-26,
        last_funding_time=[dict(cutoff=t,latest=s) for t,s in last.items()],
        cutoff_events_after_hour=original,max_cutoff_lag_ms=max(s-t for t,s in last.items()),
        min_before_base_trade_ms=min(t+BAR-s for t,s in last.items()),
        min_before_late_trade_ms=min(t+2*BAR-s for t,s in last.items()),
        funding_digest=digest(wire),market_digest=digest(data),
        scope='Funding event timestamps only. Publication latency, candle availability and settlement cash are unverified.',
        approved_for_trading=False,paper_hours=0)


def audit():
    bundle=load(PAGES)
    out=verify(q.read(),bundle['events'])
    check(bundle['source']=='Hyperliquid fundingHistory' and
          bundle['study']==json.loads(plan.RESULT.read_text())['id'] and
          bundle['captured']>=json.loads(plan.RESULT.read_text())['t'],
          'unknown post-study audit')
    out.update(bundle=digest(bundle),study=bundle['study'])
    return out


def verify_saved():
    out=audit()
    check(canonical(out)==REPORT.read_text(),'timing report changed')
    return out


if __name__=='__main__':
    timing=verify_saved()
    print(timing['events'],'events,',timing['cutoffs'],'weekly cutoffs,',
          timing['max_cutoff_lag_ms'],'ms maximum cutoff lag,',
          timing['min_before_base_trade_ms'],'ms before first eligible order')

