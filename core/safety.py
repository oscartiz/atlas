"""Independent operator controls around the registered paper engine."""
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
import cohort
import continuity
import journal
import paper_audit
from history import COINS


def accounts(state):
    if state['model']['name'] in state.get('shadows',{}):
        raise ValueError('Duplicate primary account')
    return {state['model']['name']:state,**state.get('shadows',{})}


def residuals(state):
    return {name:{coin:book['a']['pos'][coin]['qty'] for coin in COINS}
            for name,book in accounts(state).items()}


def flat(state):
    return all(not any(row.values()) for row in residuals(state).values())


def cleared(state):
    return all(not b.get('exits') and all(b['targets'][coin]==0 for coin in COINS)
               for b in accounts(state).values())


def stopped_mark(db,state):
    # Record numbers disambiguate two controls with the same wall clock.
    halt=db.execute("""SELECT max(id) FROM ledger WHERE kind='control'
                       AND message LIKE 'Halt latched%'""").fetchone()[0]
    row=db.execute("SELECT id,t,body FROM ledger WHERE kind='mark' ORDER BY id DESC LIMIT 1").fetchone()
    if not (halt and row and row[0]>halt and row[1]==state['last_ok']):
        return False
    mark=json.loads(row[2])
    return bool(state['model']['name'] in mark['halted'] and not mark['degraded']
                and not mark['unsettled'] and set(mark['shadow_net'])==set(accounts(state)))


def release(db,clock,recovered=None):
    # Run both replays outside the write lock. Recheck their exact tip after
    # obtaining the lock, so no approval can carry over to a newer checkpoint.
    verified=journal.verify(db)
    audit=paper_audit.audit(db,include_risk=True)
    if audit['drawdown'] or audit['daily']:
        raise ValueError('Independent loss limit still active')
    t=clock()
    with journal.transaction(db,t) as (state,emit):
        if (not journal.head(db)==verified['hash']==audit['head'] or
                (recovered is not None and recovered!=audit['head'])):
            raise ValueError('Paper history changed during verification. Retry.')
        if state['a']['halt']!='operator halt' or state['a']['daily_stop']:
            raise ValueError('Only an operator halt with loss limits clear can be released')
        if state['model']['name']==cohort.PRIMARY and set(accounts(state))!=set(cohort.MODELS+cohort.CONTROLS):
            raise ValueError('Incomplete registered accounts')
        if not flat(state) or not cleared(state):
            raise ValueError('Outstanding inventory, targets or exits in a paper account')
        if (state['error'] or state['obligations'] or audit['pending'] or
                not audit['stopped_mark'] or not stopped_mark(db,state)
                or not 0<=clock()-state['last_ok']<=180000):
            raise ValueError('Wait for a healthy, settled observation after the latest stop')
        state['a']['halt']=None
        emit('control','Manual halt released, next scheduled signal required',
             body=dict(verified=audit['head'],accounts=audit['accounts'],observed=state['last_ok']))


def guard_writer(db):
    """Check again after I/O at the writer's last checkpoint statement.

    A marker may arrive between before_step and a fill. Roll back the whole
    observation on new exposure. A pending reduction can still commit.
    This trigger is connection-local, absent from the database and backups.
    """
    def unsafe(previous,candidate):
        if not continuity.stopped('primary'):
            return False
        new=json.loads(candidate)
        if not new['model']:
            return False
        old=json.loads(previous) if previous else None
        prior=residuals(old) if old and old['model'] else {}
        for name,row in residuals(new).items():
            for coin,qty in row.items():
                was=prior.get(name,{}).get(coin,0)
                if abs(qty)>abs(was) or qty*was<0:
                    return True
        return False
    db.create_function('blocked_increase',2,unsafe)
    db.execute("""CREATE TEMP TRIGGER IF NOT EXISTS stop_guard BEFORE INSERT ON main.checkpoint
                  WHEN blocked_increase((SELECT state FROM checkpoint WHERE id=1),NEW.state)
                  BEGIN SELECT RAISE(ABORT,'Stop marker forbids new paper exposure'); END""")
