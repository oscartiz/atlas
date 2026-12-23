"""Supervised one-entry testnet rehearsal. No scheduler, CLI, or mainnet support."""
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from decimal import Decimal as D, ROUND_DOWN
from pathlib import Path
import json
import re
import sqlite3
import time

import gateway as gw
import ioc_depth
import venue_margin
import execution_guard
import owner_budget
import continuity
import journal
import risk
from history import BAR, DAY, HOUR, canonical, digest

CONSENT = "AUTHORIZE ONE DEDICATED TESTNET REHEARSAL AND PROTECTIVE EXITS"
ENTRY = "rehearsal-entry"
MAX_HOLD = 15 * 60_000
EXIT_REQUESTS = 6


@dataclass(frozen=True)
class Approval:
    """Bind one instruction to an authorized owner and exact paper model instance."""
    owner: str
    started: int
    model: str
    coin: str
    side: str
    valid_until_ms: int

    def validate(self):
        gw._require(re.fullmatch(r'0x[0-9a-f]{40}', self.owner), 'invalid dedicated owner')
        gw._require(self.coin in ('BTC', 'ETH') and self.side in ('long', 'short'),
                    'unsupported signal')
        gw._require(re.fullmatch(r'[0-9a-f]{16}', self.model), 'invalid model id')
        gw._require(type(self.started) is type(self.valid_until_ms) is int
                    and 0 < self.started < self.valid_until_ms, 'invalid approval time')


def _paper_stopped(source):
    # The emergency marker is durable before the paper writer can take its lock.
    path=source.parent/'operator-stop'
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        return path.is_symlink() or not path.is_file() or path.read_bytes()!=b'clear'
    except OSError:
        return True


def _approved_signal(source, permit):
    """Read one consistent local checkpoint. Never write to the paper account."""
    gw._require(not _paper_stopped(source),'paper emergency stop')
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro', uri=True, timeout=1)) as db:
        db.execute('BEGIN')
        s = journal.read(db)
        if continuity.managed(db,'primary'):
            try:
                primary,mirror=continuity.paths('primary')
                receipt=continuity.check(primary,mirror,'primary')
                anchor=continuity._anchor(primary,'primary',required=True)
                gw._require(not receipt['pending'] and journal.head(db)==receipt['hash']
                            and all(receipt[k]==anchor[k] for k in ('id','hash','started','saved')),
                            'paper recovery copy differs')
            except (OSError,sqlite3.Error,ValueError,KeyError) as exc:
                raise gw.GuardError('paper recovery evidence unavailable') from exc
    return signal_at(s, gw._ms(), permit.coin, permit.model, permit.started, permit.side)


def signal_at(s, now, coin, model, started, direction):
    """The signal portion of the controller checks, also usable on archived inputs."""
    gw._require(coin in ioc_depth.DIGITS and direction in ('long','short'), 'no directional signal')
    tag = dict(s['model'])
    gw._require(tag.pop('id') == model == digest(tag)[:16] == s['tag']
                and s['started'] == started, 'different trial or model')
    gw._require(0 <= now-s['last_ok'] <= 90_000 and tag['asof'] == (now-BAR)//DAY*DAY
                and s['funding_at'] == now//HOUR*HOUR, 'stale paper state')
    a = s['a']
    gw._require(not (s['error'] or s['failures'] or s['obligations'] or a['halt']
                     or a['daily_stop'] or s['last_gate'][coin] or s['exits'].get(coin)),
                'paper veto')
    markets = {x['coin']:x for x in s['markets']}
    m = markets[coin]
    p = risk.portfolio(a, {k:x['mark'] for k,x in markets.items()})
    limits = risk.LIMITS
    gw._require(p['equity'] > 0 and p['leverage'] <= limits.max_leverage
                and p['gross'] <= limits.max_gross and p['day_return'] > -limits.max_day_loss
                and p['drawdown'] < limits.max_drawdown
                and all(abs(pos['qty'] * markets[k]['mark']) <= p['equity']*limits.max_symbol
                        for k,pos in a['pos'].items()), 'paper risk limit')
    side = 1 if direction == 'long' else -1
    fraction = gw._decimal(tag['legs'][coin]['fraction'])
    gw._require(m['signal'] == direction and not m['block'] and s['done'][coin]
                and m['target'] == s['targets'][coin] and m['target']*side > 0
                and a['pos'][coin]['qty'] == m['position'] and m['position']*side > 0
                and 0 < fraction*side <= D('.20'), 'paper signal not filled or unauthorized')
    return fraction, gw._decimal(m['mark']), s['last_ok']


class _Session(gw.Gateway):
    """Same file lock, transaction log and order reconciliation as the gateway."""

    def _write(self, **options):
        return self.witness.write(self.db,**options)

    def _ready(self):
        source, permit = self.source, self.permit
        self.db.execute("""CREATE TABLE IF NOT EXISTS rehearsal(
            id INTEGER PRIMARY KEY CHECK(id=1), approval TEXT NOT NULL, origin TEXT NOT NULL,
            initial TEXT, peak TEXT, halt TEXT)""")
        row = self.db.execute('SELECT * FROM rehearsal').fetchone()
        spec = canonical(asdict(permit))
        recovery=getattr(self,'recovery_only',False)
        gw._require(not recovery or row,'no existing session to recover')
        self.witness.attach(self.db,new=not row)
        if not row:
            gw._require(not self.db.execute('SELECT 1 FROM intents LIMIT 1').fetchone() and
                        not self.db.execute('SELECT 1 FROM events LIMIT 1').fetchone(),
                        'requires a dedicated testnet journal')
            gw._require(0<permit.valid_until_ms-gw._ms()<=30000,'approval expires outside allowed window')
            _approved_signal(source,permit)
            with self._write(new=True):
                self.db.execute('INSERT INTO rehearsal(id,approval,origin) VALUES(1,?,?)',
                                (spec,str(source)))
                self._event(ENTRY,'approval',asdict(permit))
        else:
            gw._require((row['approval'],row['origin']) == (spec,str(source)),
                        'approval or paper source changed')
            self.witness.verify(self.db)
            gw._require(all((r['ref']==ENTRY if r['opening'] else
                            re.fullmatch(r'rehearsal-exit-[0-9]+',r['ref']))
                           and json.loads(r['plan'])['coin']==permit.coin
                           for r in self.db.execute('SELECT ref,opening,plan FROM intents')),
                        'unrelated testnet intents')
            if recovery:
                entry=self._row(ENTRY)
                gw._require(entry and entry['opening']==1 and
                            json.loads(entry['plan']).get('closing_audit') is True,
                            'no supervised opening to recover')
                self.latch('controller process interrupted')
        self.bound = True
        self._save_offline_stop()

    def _marker_reason(self):
        if gw._marker(self.stop):
            return 'operator stop'
        if _paper_stopped(self.source):
            return 'paper emergency stop'

    def _save_offline_stop(self):
        """Before connecting and on failure, preserve stops for outstanding exposure."""
        reason = self._marker_reason()
        if reason and self.witness.busy(self.db):
            self.latch(reason)

    def __exit__(self, *error):
        # Gateway also calls this without arguments when its own setup fails.
        try:
            if getattr(self,'bound',False) and (not error or error[0] is not None):
                self._save_offline_stop()
        finally:
            self.bound = False
            super().__exit__(*error)

    def _stop_in_transaction(self, reason):
        if self.db.execute('UPDATE rehearsal SET halt=? WHERE halt IS NULL',
                           (reason,)).rowcount:
            self._event(ENTRY,'stop',dict(reason=reason))

    def latch(self, reason):
        with self._write():
            self._stop_in_transaction(reason)

    def _account_clock(self, stamp, stage):
        """Compare exchange time with this approval's durable observations, including before restart."""
        gw._require(type(stamp) is int and stamp>0,'invalid account clock')
        # A session is bounded. Reading all accepted samples also handles older
        # journals whose last sample may already have gone backwards.
        through=max((json.loads(row[0])['account_ms'] for row in self.db.execute(
            "SELECT detail FROM events WHERE kind='equity'")),default=0)
        if stamp < through:
            with self._write():
                self._stop_in_transaction('account clock regressed')
                self._event(ENTRY,'account_regression',
                            dict(stage=stage,account_ms=stamp,through=through))
            raise gw.GuardError('account clock regressed')

    def observe(self, equity, account_ms, *, marked=None, stage='flat'):
        self._account_clock(account_ms,stage)
        state = self.db.execute('SELECT * FROM rehearsal').fetchone()
        initial = D(state['initial']) if state['initial'] else equity
        peak = max(equity, D(state['peak'])) if state['peak'] else equity
        with self._write():
            self.db.execute('UPDATE rehearsal SET initial=?, peak=?',(str(initial),str(peak)))
            breach=venue_margin.violation(marked,equity)
            self._event(ENTRY,'equity',dict(equity=str(equity),peak=str(peak),account_ms=account_ms,
                                            stage=stage,marked=marked,margin_stop=breach))
            if equity <= 0 or initial-equity >= 1 or peak-equity >= D('1.50'):
                self._stop_in_transaction('testnet loss limit')
            if breach:
                self._stop_in_transaction(breach)
            if gw._marker(self.stop):
                self._stop_in_transaction('operator stop')
            if _paper_stopped(self.source):
                self._stop_in_transaction('paper emergency stop')
        return self.db.execute('SELECT halt FROM rehearsal').fetchone()[0]

    def _entry_blocked(self):
        return (getattr(self,'recovery_only',False) or super()._entry_blocked() or _paper_stopped(self.source) or
                self.db.execute("SELECT halt FROM rehearsal").fetchone()[0] is not None)

    def _settlement_observed(self,state):
        # Commit any loss stop together with this observation before releasing
        # the intent. A later rebound must not erase an intervening risk breach.
        self.observe(gw._decimal(state['marginSummary']['accountValue']),state['time'],
                     marked=venue_margin.capture(state,self.permit.coin),stage='settlement')

    def _dispatch_guard(self, opening):
        self._authorize_dispatch(opening,'entry')

    def _transport_guard(self, opening):
        # A second heartbeat verifies the parent is still supervising after
        # signing. Only the earlier handshake consumes entry authority.
        if opening:
            self._heartbeat('cycle')
        stamp=self._authorize_dispatch(opening,None)
        if opening:
            # Only this exact funding hour is confirmed. The signal age
            # includes 90 seconds, the next funding boundary is exclusive.
            return stamp,min(stamp+90_000,(stamp//HOUR+1)*HOUR-1)

    def _heartbeat(self, kind):
        monitor=getattr(self,'monitor',None)
        if monitor is not None and not monitor(kind):
            self.latch('monitor unavailable')
            raise gw.GuardError('lost supervision before dispatch')

    def _authorize_dispatch(self, opening, heartbeat):
        # The committed intent must still belong to the same two files.
        self.witness.verify(self.db)
        if opening:
            gw._require(not getattr(self,'recovery_only',False),'recovery cannot enter')
            owner_budget.match(self.db,self.db,self.witness.key)
            try:
                fraction,mark,stamp=_approved_signal(self.source,self.permit)
                plan=json.loads(self._row(ENTRY)['plan'])
                gw._require(fraction==D(plan['paper_fraction']) and stamp>=plan['paper_ms']
                            and abs(D(plan['price'])/mark-1)<=D('.02'),'paper signal moved')
            except Exception as exc:
                self.latch('paper veto')
                raise gw.GuardError('paper veto before dispatch') from exc
            if heartbeat:
                self._heartbeat(heartbeat)
            return stamp

    def _preflight_account(self,equity,timestamp,before,marked,reduce_only):
        if before != self.before or (not reduce_only and marked is not None):
            self.latch('unexplained inventory')
            raise gw.GuardError('position changed during preflight')
        stop=self.observe(equity,timestamp,marked=marked,stage='preflight')
        if not reduce_only:
            gw._require(not stop, 'risk stop')
            first=self.db.execute('SELECT initial FROM rehearsal WHERE id=1').fetchone()[0]
            if (equity!=D(first) or equity!=self.flat_snapshot['cash'] or
                    timestamp<self.flat_snapshot['time']):
                self.latch('flat balance changed')
                raise gw.GuardError('flat balance changed during entry')

    def _preflight(self, coin, qty, reduce_only):
        if reduce_only:
            opening=json.loads(self._row(ENTRY)['plan'])
            if opening.get('closing_audit'):
                count=self.db.execute('SELECT count(*) FROM intents WHERE opening=0').fetchone()[0]
                gw._require(count<EXIT_REQUESTS,'supervised exit request cap')
            self._same_instrument(opening)
        try:
            plan = super()._preflight(coin,qty,reduce_only)
        except venue_margin.MarginError as exc:
            if not reduce_only:
                self.latch(str(exc))
            raise
        equity = D(plan['equity'])
        if not reduce_only:
            gw._require(plan['book_ms'] >= self.sizing_book['time'], 'testnet book time regressed')
            # Bound the greater of the latest ask and sell limit under Gateway's
            # 20 bp spread and 10 bp slip limits, allowing for side and rounding.
            limit = D(plan['price'])
            try:
                fraction, mark, stamp = _approved_signal(self.source,self.permit)
            except Exception as exc:
                self.latch('paper veto')
                raise gw.GuardError('paper veto in final preflight') from exc
            gw._require(qty*fraction > 0 and abs(limit/mark-1) <= D('.02'),
                        'wrong direction or divergent testnet quote')
            if (max(D(plan['exposure']),abs(qty)*limit*D('1.004')) >
                    min(D(20),equity*D('.05'),equity*abs(fraction))):
                self.latch('testnet budget exceeded')
                raise gw.GuardError('testnet budget exceeded')
            plan.update(closing_audit=getattr(self,'closing_audit',False),
                        paper_ms=stamp,model=self.permit.model,paper_fraction=str(fraction),
                        paper_mark=str(mark),sizing_book=self.sizing_book)
        return plan

    def check_position(self, state):
        gw._fresh(state['time'])
        self._account_clock(state['time'],'poll')
        settled = self.db.execute("""SELECT result FROM intents
            WHERE state IN ('filled','partial') ORDER BY rowid DESC LIMIT 1""").fetchone()
        expected = D(json.loads(settled['result'])['position']) if settled else D(0)
        positions = [x['position'] for x in state['assetPositions']]
        if not (len(positions) == int(bool(expected)) and all(
                p['coin'] == self.permit.coin and gw._decimal(p['szi']) == expected
                for p in positions)):
            self.latch('unexplained inventory')
            raise gw.GuardError('dedicated account position disagrees with ledger')
        last = self.db.execute("""SELECT result FROM intents WHERE state IN
            ('filled','partial','canceled','rejected') ORDER BY rowid DESC""")
        gw._require(all(json.loads(x['result']).get('settled_ms',0) <= state['time'] for x in last),
                    'account snapshot predates order settlement')
        if not expected:
            self.flat_snapshot = dict(time=state['time'], cash=gw._flat_cash(state))
        self.before = expected
        return expected

    def resolve_pending(self):
        # Only a confirmed open status permits cancellation. Unknown outcomes
        # stay blocked, including through process restart.
        pending=self.pending()
        if pending:
            self.latch('unconfirmed order')
        for ref in pending:
            result = self.reconcile(ref)
            if result['state'] == 'open':
                result = self.cancel(ref)
            if result['state'] not in gw.TERMINAL:
                return result
        return None

    @staticmethod
    def _review_by(entry_ms, paper_ms):
        return min(entry_ms+MAX_HOLD,paper_ms+90_001,(paper_ms//HOUR+1)*HOUR)

    def _hold_veto(self, now, entry_ms, paper_ms, account_ms, book_ms):
        if getattr(self,'hold_deadline',None) is not None and time.monotonic() >= self.hold_deadline:
            return 'supervisor time limit'
        if not 0 <= now-entry_ms < MAX_HOLD:
            return 'holding time limit'
        if not (0 <= now-paper_ms <= 90_000 and paper_ms//HOUR == now//HOUR):
            return 'paper veto'
        if not all(-1000 <= now-stamp <= 10_000 for stamp in (account_ms,book_ms)):
            return 'stale holding snapshot'

    def _can_hold(self, entry, preliminary_ms, account_ms, book, pos):
        """A positive decision requires fresh authority after the blocking quote read."""
        if self.db.execute('SELECT halt FROM rehearsal').fetchone()[0]:
            return False
        reason = self._marker_reason()
        if not reason and self.monitor is not None:
            try:
                supervised = self.monitor('cycle')
            except Exception:
                supervised = False
            if not supervised:
                reason = 'monitor unavailable'
        if not reason:
            reason = self._marker_reason() or self._hold_veto(
                gw._ms(),entry['ts'],preliminary_ms,account_ms,book['time'])
        if reason:
            self.latch(reason)
            return False
        plan = json.loads(entry['plan'])
        previous = self.db.execute(
            "SELECT detail FROM events WHERE kind='hold_check' ORDER BY id DESC LIMIT 1").fetchone()
        last = json.loads(previous[0]) if previous else None
        if book['time'] < (last['book']['time'] if last else plan['book_ms']):
            self.latch('holding book clock regressed')
            return False
        try:
            fraction, _, stamp = _approved_signal(self.source,self.permit)
            lower = last['paper_ms'] if last else plan['paper_ms']
            gw._require(stamp >= preliminary_ms >= lower and
                        fraction == D(plan['paper_fraction']), 'paper signal changed')
        except Exception:
            self.latch(self._marker_reason() or 'paper veto')
            return False

        with self._write():
            reason = self._marker_reason()
            now = gw._ms()
            reason = reason or self._hold_veto(now,entry['ts'],stamp,account_ms,book['time'])
            if reason:
                self._stop_in_transaction(reason)
                return False
            self._event(ENTRY,'hold_check',dict(at=now,entry_ms=entry['ts'],account_ms=account_ms,
                        paper_ms=stamp,model=self.permit.model,fraction=str(fraction),
                        position=str(pos),book=book))
        # A slow durable commit cannot extend the authority it records.
        reason = self._marker_reason() or self._hold_veto(
            gw._ms(),entry['ts'],stamp,account_ms,book['time'])
        if reason:
            self.latch(reason)
            return False
        self.hold_until = min(self._review_by(entry['ts'],stamp),
                              account_ms+10_001,book['time']+10_001)
        return True

    def cycle(self, flatten):
        if flatten or gw._marker(self.stop):
            self.latch('operator stop')
        if _paper_stopped(self.source):
            self.latch('paper emergency stop')
        pending=self.resolve_pending()
        if pending is not None:
            return pending
        gw._require(self.info.open_orders(self.account)==[], 'unexpected open orders')
        state = self.info.user_state(self.account)
        pos = self.check_position(state)
        equity = gw._decimal(state['marginSummary']['accountValue'])
        halt = self.observe(equity, state['time'],stage='poll',
                            marked=venue_margin.capture(state,self.permit.coin))
        if pos and not self._entry_blocked():
            # A mode change invalidates equity-based holding decisions. A mode
            # endpoint failure must not prevent a pre-authorized risk exit.
            try:
                mode = self.info.query_user_abstraction_state(self.account)
            except Exception:
                self.latch('account mode unavailable')
            else:
                if mode != 'disabled':
                    self.latch('unsupported account mode')
            if gw._marker(self.stop):
                self.latch('operator stop')
        entry = self._row(ENTRY)
        if not pos and (entry or halt):
            with self._write(flat=True):
                self._event(ENTRY,'position_flat',dict(account_ms=state['time']))
            return dict(state='flat',halt=halt,entry=entry['state'] if entry else None)
        if pos and (not entry or not 0 <= gw._ms()-entry['ts'] < MAX_HOLD):
            self.latch('holding time limit')
        preliminary_ms = None
        try:
            fraction, _, preliminary_ms = _approved_signal(self.source,self.permit)
        except Exception as exc:
            self.latch('paper veto')
            if not pos:
                raise gw.GuardError('paper state unavailable or vetoed') from exc
        coin = self.permit.coin
        book = self.info.l2_snapshot(coin)
        gw._fresh(book['time'])
        digits = self._instrument(coin)['digits']
        ask = ioc_depth.prices(book,coin,digits)[1][0][0]
        lot = D(1).scaleb(-digits)
        if pos:
            if abs(pos)*ask > min(D(20),equity*D('.05')):
                self.latch('testnet exposure limit')
            if self._can_hold(entry,preliminary_ms,state['time'],book,pos):
                return dict(state='holding',position=str(pos))
            size = min(abs(pos), D(24)/ask).quantize(lot,rounding=ROUND_DOWN)
            gw._require(size>0,'exit below minimum lot')
            count = self.db.execute('SELECT count(*) FROM intents').fetchone()[0]
            return self.submit(f'rehearsal-exit-{count}',coin,str(size.copy_sign(-pos)),
                               reduce_only=True,valid_until_ms=gw._ms()+15_000)
        size = ioc_depth.size(ask, equity, fraction, digits)
        self.sizing_book = book
        result = self.submit(ENTRY,coin,str(size),reduce_only=False,
                             valid_until_ms=self.permit.valid_until_ms)
        if result['state'] in ('filled','partial'):
            entry = self._row(ENTRY)
            self.hold_until = self._review_by(entry['ts'],json.loads(entry['plan'])['paper_ms'])
        return result


def _persist_exit(permit,source,target,reason):
    """Save a stop before connection or wallet setup, including when offline."""
    with closing(sqlite3.connect(target.as_uri()+'?mode=rw',uri=True,timeout=2)) as db:
        witness=execution_guard.Witness(permit,source,target)
        witness.attach(db)
        with witness.write(db):
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            gw._require({'owner','events','rehearsal','intents'}<=tables and 'ledger' not in tables,
                        'no bound rehearsal to stop')
            gw._require(db.execute('SELECT account FROM owner').fetchall()==[(permit.owner,)],
                        'testnet owner mismatch')
            exact = (canonical(asdict(permit)),str(source))
            gw._require(db.execute('SELECT approval,origin FROM rehearsal').fetchall()==[exact],
                        'approval or paper source changed')
            if db.execute('UPDATE rehearsal SET halt=? WHERE id=1 AND halt IS NULL',(reason,)).rowcount:
                db.execute("INSERT INTO events(ts,ref,kind,detail) VALUES(?,?,?,?)",
                           (gw._ms(),ENTRY,'stop',canonical(dict(reason=reason))))


@contextmanager
def _session(permit: Approval, paper_db: Path, testnet_db: Path, *,
             consent: str, gateway_consent: str, flatten: bool=False,
             recovery_only: bool=False, monitor=None):
    gw._require(consent == CONSENT and gateway_consent == gw.CONSENT,
                'independent controller and gateway testnet consent required')
    gw._require(type(flatten) is bool, 'explicit boolean required')
    permit.validate()
    source, target = Path(paper_db).resolve(), Path(testnet_db).resolve()
    gw._require(type(recovery_only) is bool and
                (not recovery_only or (monitor is not None and target.is_file() and target.stat().st_size)),
                'missing monitored recovery journal')
    if monitor is None and (gw._marker(Path(str(target)+'.watch')) or
                            gw._marker(execution_guard.watch_path(permit))):
        if flatten and target.is_file():
            _persist_exit(permit,source,target,'operator stop')
        raise gw.GuardError('use the original process monitor for watched approvals')
    gw._require(source != target and (not target.exists() or not source.exists()
                or not source.samefile(target)), 'separate journals required')
    witness=execution_guard.Witness(permit,source,target)
    witness.precheck()
    if target.exists() and target.stat().st_size:
        # Never let the gateway initialize its tables inside an unrelated database.
        with closing(sqlite3.connect(target.as_uri()+'?mode=rw',uri=True,timeout=1)) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            gw._require({'owner','intents','events'} <= tables and 'ledger' not in tables,
                        'not a testnet journal')
            gw._require(db.execute('SELECT account FROM owner').fetchall()==[(permit.owner,)],
                        'testnet owner mismatch')
    else:
        gw._require(not flatten and 0 < permit.valid_until_ms-gw._ms() <= 30_000,
                    'approval expires outside allowed window')
        _approved_signal(source,permit)
    if flatten:
        _persist_exit(permit,source,target,'operator stop')
    gateway=_Session(permit.owner,target,consent=gateway_consent)
    gateway.source,gateway.permit,gateway.witness=source,permit,witness
    gateway.recovery_only,gateway.monitor=recovery_only,monitor
    with gateway:
        yield gateway


def step(permit: Approval, paper_db: Path, testnet_db: Path, *,
         consent: str, gateway_consent: str, flatten: bool=False):
    """One supervised poll. May send a testnet IOC or cancel an unresolved testnet order."""
    with _session(permit,paper_db,testnet_db,consent=consent,
                  gateway_consent=gateway_consent,flatten=flatten) as gateway:
        return gateway.cycle(flatten)
