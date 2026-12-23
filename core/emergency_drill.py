"""Rehearse a stop using only bundled histories, invented exit books and temporary files."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import closing,contextmanager,ExitStack
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import atlas
import continuity as c
import emergency
import history
import journal
import pair_forward as hedge
import pair_recovery as phases
import paper
import paper_snapshot
import recovery_replay
import safety

PROOF=history.EVIDENCE/'emergency-drill.json'
CURRENT=history.EVIDENCE/'emergency-drill-v3.json'
REAL_APP=history.APP


@contextmanager
def isolated():
    base=history.load(paper_snapshot.DATA)
    delta=history.load(recovery_replay.DATA)
    prior=json.loads(recovery_replay.PROOF.read_text())
    c.require(history.digest(base)==prior['base'] and history.digest(delta)==prior['events'],
              'Unexpected base ledger')
    with TemporaryDirectory() as temp,ExitStack() as stack:
        root=Path(temp).resolve()
        (root/'isolated-exit-replay').touch(exist_ok=False)
        source=root/'source.txt'
        source.write_text(str(emergency.ROOT))
        clock=[max(json.loads(delta['rows']['checkpoint'][0][1])['last_ok'],
                   json.loads(delta['rows']['history'][-1][2])['last'])+1000]
        stack.enter_context(patch.multiple(c,APP=root,RECOVERY=root/'recovery'))
        for mod in (hedge,history):
            stack.enter_context(patch.multiple(mod,APP=root,DEPLOYED=source))
        for mod in (c,history,journal,hedge,atlas):
            stack.enter_context(patch.object(mod,'now',side_effect=lambda:clock[0]))
        stack.enter_context(patch.object(paper.market,'_info',side_effect=AssertionError('offline only')))
        for kind in emergency.EXPECTED:
            active,copy=c.paths(kind)
            c.require(all(p.resolve().is_relative_to(root) for p in (active,copy)),'Outside drill')
            active.parent.mkdir()
            c.provision(kind)
            with closing(c.existing(active,write=True)) as db:
                recovery_replay.apply(db,kind,base,False)
                recovery_replay.apply(db,kind,delta['rows'],False)
            c.require(c.publish(kind)['hash']==prior[kind]['head'],'Starting checkpoint changed')
        # Mirror the operator lock initialized at the worker's first preflight.
        with c.lock('primary','operator'):
            c.require(not c.stopped('primary'),'Unexpected stop marker at initialization')
        yield clock


def primary_tick(t,thin):
    with closing(atlas.connect(c.paths('primary')[0].parent)) as db:
        safety.guard_writer(db)
        state=journal.read(db)
        model=state['model']
        forecasts={model['name']:model}
        for raw, in db.execute("SELECT body FROM ledger WHERE kind='shadow.model' ORDER BY id"):
            event=json.loads(raw)
            forecasts[event['name']]=event['data']
        snap={}
        for x in state['markets']:
            coin=x['coin']
            mid=x['mid']
            depth=(.001 if coin=='BTC' else .01) if thin else 100
            snap[coin]=dict(t=t,mark=x['mark'],oracle=x['oracle'],decimals=5 if coin=='BTC' else 4,
                oi=x['oi'],volume=x['volume'],funding=x['funding'],
                bids=[[mid*.99995,depth]],asks=[[mid*1.00005,depth]])
        paper.apply(db,t,forecasts,snap,{},None,state['liq_checked'])
        c.require(c.after_commit(db,'primary'),'Primary copy failed')


def _historical_stop(db,phase,**fields):
    """Only the temporary, already stopped copies may reconstruct the older event format."""
    c.require(not c.APP.resolve().is_relative_to(REAL_APP.resolve())
              and (c.APP/'isolated-exit-replay').is_file() and c.managed(db,'hedge')
              and c.stopped('hedge'),'Requires isolated stopped fixture')
    with db:
        db.execute('BEGIN IMMEDIATE')
        state,previous=hedge.last(db)
        c.require(state.get('operator') and phase in ('prepare','complete'),'Missing historical halt')
        event=dict(engine='sequential-2',phase=phase,**fields)
        logged=phases.process(state,event)
        hedge.append(db,previous,state,logged)
    c.require(c.after_commit(db,'hedge'),'Failed to mirror historical stop')


def hedge_tick(t,thin,*,archived=False):
    def book(asset,mid,stamp):
        size=1 if thin else 100
        return dict(asset=asset,t=stamp,bids=[[mid*.9999,size]],asks=[[mid*1.0001,size]])
    with closing(c.existing(c.paths('hedge')[0],write=True)) as db:
        state,_=hedge.last(db)
        sm,pm=state['reference']
        commit=_historical_stop if archived else phases.commit
        commit(db,'prepare',t=t-2300,point=state['point'],rates=[],veto=None,
            perp=book(hedge.PERP,pm,t-3500),spot=book(hedge.SPOT,sm,t-2800))
        commit(db,'complete',t=t,veto=None,perp=book(hedge.PERP,pm,t-100))


def observe(label):
    result=emergency.report(True)
    rows=result['groups']
    c.require(all(r.get('replayed') and r.get('mirrored') and r['fresh'] and not r.get('problem')
                  for r in rows.values()),'Unverified rehearsal checkpoint')
    count=sum(r['open_legs'] for r in rows.values())
    return dict(phase=label,verified=result['verified_stopped_and_flat'],open_legs=count,
                accounts=sum(r['accounts'] for r in rows.values()),
                heads={k:r['head'] for k,r in rows.items()},positions={k:r['positions'] for k,r in rows.items()},
                latched=all(r['marker'] and r['latched'] for r in rows.values()))


def rehearse(*,archived=False):
    with isolated() as clock:
        steps=[observe('before')]
        c.require(not emergency.halt(),'Halt request failed')
        steps.append(observe('requested'))
        for thin in (True,False):
            clock[0]+=60000
            primary_tick(clock[0],thin)
            hedge_tick(clock[0],thin,archived=archived)
            steps.append(observe('thin depth' if thin else 'fresh depth'))
        c.require([x['verified'] for x in steps]==[False,False,False,True]
                  and [x['latched'] for x in steps]==[False,True,True,True]
                  and [x['open_legs'] for x in steps]==[21,21,21,0]
                  and all(x['accounts']==13 for x in steps),'Unexpected stop results')
        for kind,rows in steps[1]['positions'].items():
            for name,legs in rows.items():
                for coin,q in legs.items():
                    remaining=steps[2]['positions'][kind][name][coin]
                    c.require((not q and not remaining) or (q*remaining>0 and abs(remaining)<abs(q)),
                              'Expected a partial reduction on every open leg')
        return dict(mode='Isolated paper rehearsal with synthetic exit books',authorized_for_trading=False,
                    source='recovery-proof.json',observations=steps)


def run():
    previous=rehearse(archived=True)
    c.require(previous==json.loads(PROOF.read_text()),'Previous emergency rehearsal changed')
    result=rehearse()
    c.require(result==json.loads(CURRENT.read_text()),'Current emergency rehearsal changed')
    for old,new in zip(previous['observations'],result['observations'],strict=True):
        c.require(old['heads']['primary']==new['heads']['primary'] and
                  all(old[k]==new[k] for k in old if k!='heads'),'Different stop outcome')
    return result


if __name__=='__main__':
    for row in run()['observations']:
        print(row['phase'],row['accounts'],'accounts,',row['open_legs'],'open legs, verified stop',row['verified'])
