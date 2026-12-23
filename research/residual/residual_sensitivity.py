"""Post-evaluation stress replays for every benchmark. No effect on selection."""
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
from history import digest, EVIDENCE, canonical, now
import residual_transfer as transfer
import residual_search as search
import residual_score as score
from residual_model import check

PATH=EVIDENCE/'residual-sensitivity.json'


def replays(primary,held):
    data,precision=(transfer.read(),transfer.LOTS) if held else (search.development(),search.KNOWN)
    check(primary['source']==digest(data) and primary['lock']==score.locked()['id'],'primary changed')
    forecasts,_=score.calendar(data)
    rows={}
    for label,stress,lag in score.SCENARIOS[1:]:
        table=rows[label]={}
        for name in transfer.REFS:
            result,_=score.replay(data,forecasts,precision,name,stress,lag)
            check(result['name']==name and result['stress']==stress and result['delay']==lag and
                  result['curve'][0]==primary['paths'][name]['curve'][0],'wrong test')
            table[name]={k:v for k,v in result.items() if k not in ('episodes','daily','assets')}
    return dict(source=digest(primary),cases=rows)


def validate(development,transfer_result,extra):
    for key,primary in (('development',development),('transfer',transfer_result)):
        dataset=extra[key]
        check(digest(primary)==dataset['source'] and
              set(dataset['cases'])=={score.STRESS,score.LAG},'unexpected sensitivity inputs')
        for label,stress,lag in score.SCENARIOS[1:]:
            case=dataset['cases'][label]
            check(set(case)==set(transfer.REFS),'incomplete sensitivity')
            for name,r in case.items():
                check((r['name'],r['stress'],r['delay'])==(name,stress,lag) and
                      r['observations']['days']==728 and r['observations']['signals']==104 and
                      r['cash_ledger']['episodes']==r['trades'] and
                      abs(r['cash_ledger']['net_usd']-10000*r['net'])<1e-6,
                      'invalid sensitivity comparison')
                if key=='development' and name in search.REFERENCE:
                    previous=json.loads(search.RESULT.read_text())['output']['controls'][name][1+lag]
                    check(all(previous[k]==r[k] for k in ('net','sharpe','trades','drawdown','slippage','funding')),
                          'different development control')
    check(extra['approved_for_trading'] is False and extra['post_hoc'] is True,'invalid use')


def sources():
    data=json.loads(transfer.RESULT.read_text())
    check(data['id']==digest([data['created'],data['result']]),'unexpected transfer result')
    return json.loads((EVIDENCE/'residual-development.json').read_text()),data


def read():
    development,record=sources()
    row=json.loads(PATH.read_text())
    extra=row['result']
    check(row['id']==digest([row['created'],extra]) and row['created']>record['created']
          and extra['code']==search.fingerprint(['residual_sensitivity.py']),'sensitivity record changed')
    validate(development,record['result'],extra)
    return extra


def run():
    development,record=sources()
    result=dict(development=replays(development,False),transfer=replays(record['result'],True),
                code=search.fingerprint(['residual_sensitivity.py']),post_hoc=True,approved_for_trading=False)
    validate(development,record['result'],result)
    if not PATH.exists():
        stamp=now()
        with PATH.open('x') as f:
            f.write(canonical(dict(result=result,created=stamp,id=digest([stamp,result]))))
    check(read()==result,'replay differs')
    for label,case in result['transfer']['cases'].items():
        for k,v in case.items():
            print(label,k,'net %',round(v['net']*100,4),'Sharpe',round(v['sharpe'],4),'halt',v['halt'])


if __name__=='__main__':
    run()
