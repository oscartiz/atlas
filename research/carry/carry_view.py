"""Minimal read-only dashboard projection. Never import the research worker."""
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
from history import APP,EVIDENCE,digest,DAY


def sealed(path):
    item=json.loads(path.read_text())
    h=item.pop('id')
    if digest(item)!=h:
        raise ValueError('Unverified research file')
    return dict(item,id=h)


def display(t,root=APP/'carry-state',protocol=EVIDENCE/'carry-schedule.json'):
    if not root.exists() and not protocol.exists():
        return None
    try:
        plan=sealed(protocol)
        spec=plan['study']
        enrollment=sealed(root/'enrolled.json')
        receipt=sealed(root/'enrolled.receipt')
        row=sealed(root/'latest.json')
        if not (row['study']==plan['id']==enrollment['data']['study']==enrollment['prev']
                and receipt['record']==enrollment['id'] and plan['created']<=enrollment['created']
                <=receipt['published']<spec['start'] and receipt['published']<=row['updated']<=t+3000
                and row['trading_enabled'] is False and row['approved_for_trading'] is False
                and row['start']==spec['start'] and row['horizon']==spec['days']
                and row['end']==row['start']+row['horizon']*DAY and
                row['phase'] in ('scheduled','observing','degraded','invalid','complete')
                and set(row['usable'])==set(spec['coins']) and
                0<=row['issued']<=row['horizon'] and 0<=row['samples']<=row['horizon']):
            raise ValueError('Invalid observer binding')
        if (any(not 0<=v<=row['samples'] for v in row['usable'].values()) or
                (not row['events'] and row['head']!=digest([enrollment['id'],receipt['id']])) or
                set(row['forecasts'])!=(set(spec['coins']) if row['issued'] else set()) or
                any(type(f[k]) is not bool for f in row['forecasts'].values()
                    for k in ('original','adjusted'))):
            raise ValueError('Invalid observer summary')
        for review in row['reviews']:
            n=review['days']
            if n not in spec['reviews']:
                raise ValueError('Invalid observation count')
            source=sealed(root/'reviews'/f'day-{n}.json')
            if (source['id']!=review['head'] or source['days']!=n or source['approved_for_trading']
                    or source['passes_statistical_screen']!=review['passes_statistical_screen']
                    or source['paths']['base']['adjusted']['net']!=review['net']['adjusted']
                    or source['paths']['base']['adjusted']['trades']!=review['trades']):
                raise ValueError('Invalid review linkage')
        phase=row['phase']
        if t-row['updated']>900000 or (row['next'] and row['next'][2]<=t):
            phase='stale'
        return dict(phase=phase,coins=spec['coins'],**{k:row[k] for k in
            ('study','start','end','horizon','updated','issued','samples','usable','issues','failures',
             'forecasts','latest','reviews','days','next','trading_enabled','approved_for_trading')})
    except (KeyError,ValueError,TypeError,AttributeError,IndexError,OSError):
        return dict(phase='unavailable',trading_enabled=False,approved_for_trading=False)
