"""Full scheduled life cycle with synthetic dates, private receipts and no network."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import datetime,UTC
import json

import carry_forward as cf
from history import DAY,BAR,EVIDENCE,canonical,digest,write
from unit_data import check
from tests.test_pair_research import sample
from tests.test_unit_transfer import synthetic

PROOF=EVIDENCE/'carry-rehearsal.json'


def run():
    with TemporaryDirectory() as tmp,ExitStack() as stack:
        root=Path(tmp)
        start=cf.BEGIN-120*DAY
        bars=sample(120+cf.DAYS,rate=.00002)
        for i,r in enumerate(bars):
            for x in (r,r['spot'],r['perp']):
                x['t']=start+i*BAR
            if i//6%45 in (1,4,5,6,11,14):
                r['spot']['v']=10.
        clock=[cf.BEGIN-5000]
        plan=dict(created=clock[0]-1,id=digest('Synthetic accounting only'))
        for mod in (cf.log,cf):
            stack.enter_context(patch.object(mod,'now',side_effect=lambda:clock[0]))
        stack.enter_context(patch.object(cf.market,'_info',side_effect=AssertionError('Unexpected API call')))
        stack.enter_context(patch.object(cf,'history_seed',side_effect=lambda:{c:bars[:119*6] for c in cf.COINS}))
        stack.enter_context(patch.object(cf,'fetch',side_effect=lambda a,b:{
            c:bars[(a-start)//BAR:(b-start)//BAR] for c in cf.COINS}))
        def observe(coin):
            q=synthetic(coin)
            q['time']=clock[0]
            for leg in ('initial','spot','later'):
                for key in ('start','received','t'):
                    q[leg][key]+=clock[0]
            if coin=='ENA':
                q['spot']['bids'][0][1]=.01
            clock[0]+=5000
            return q
        stack.enter_context(patch.object(cf.depth,'observe',side_effect=observe))
        cf.enrollment(root,plan,create=True)
        first=cf.tick(root,plan)
        check(first['phase']=='scheduled' and not first['reviews'],'Premature research')
        for i,slot in enumerate(cf.schedule()):
            clock[0]=slot[1]+10000
            with cf.log.writer(root):
                report=cf.tick(root,plan)
            check(report['events']==i+1 and not report['issues'],'Synthetic record missed')
            check([x['days'] for x in report['reviews']]==[d for d in cf.REVIEWS if 2*d<=i],
                  'Premature or skipped review')
            if i%60==0:
                print(datetime.fromtimestamp(clock[0]/1000,UTC).date(),i+1,
                      'synthetic events',len(report['reviews']),'reviews',flush=True)
                before=report['head']
                check(cf.tick(root,plan)['head']==before,'Repeated run changed history')
        verify=cf.tick(root,plan,verify=True)
        check(report==verify and verify['phase']=='complete' and
              verify['samples']==verify['issued']==verify['days']==cf.DAYS and not verify['failures']
              and not verify['usable']['ENA'] and verify['usable']['BTC']==cf.DAYS and
              all(not row['passes_statistical_screen'] for row in verify['reviews'])
              and not verify['approved_for_trading'],'Synthetic rehearsal failed')
        output=dict(synthetic=True,approved_for_trading=False,network=False,credited_hours=0,
                    daily_forecasts=report['issued'],book_rounds=report['samples'],
                    markets=len(cf.COINS),events=report['events'],head=report['head'],
                    usable=report['usable'],reviews=[dict(days=x['days'],head=x['head'],
                    passed=x['passes_statistical_screen']) for x in report['reviews']])
        if PROOF.exists():
            check(json.loads(PROOF.read_text())==output,'Synthetic evidence mismatch')
        else:
            write(PROOF,canonical(output).encode())
        return output


if __name__=='__main__':
    print(run())
