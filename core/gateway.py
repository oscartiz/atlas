"""Opt-in testnet IOC gateway. No imports, credentials or orders in the paper engine."""
from __future__ import annotations
import sys
from pathlib import Path as _AtlasPath
_ATLAS_ROOT = _AtlasPath(__file__).resolve().parent
while _ATLAS_ROOT != _ATLAS_ROOT.parent and not (_ATLAS_ROOT / "README.md").is_file():
    _ATLAS_ROOT = _ATLAS_ROOT.parent
for _atlas_dir in [_ATLAS_ROOT, _ATLAS_ROOT / "core", *sorted(p for p in (_ATLAS_ROOT / "research").iterdir() if p.is_dir())]:
    _atlas_s = str(_atlas_dir)
    if _atlas_s not in sys.path:
        sys.path.append(_atlas_s)

import fcntl
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import time
from decimal import Decimal as D

import ioc_depth
from ioc_depth import GuardError
import testnet_public
import testnet_wire
import venue_margin

TESTNET = "https://api.hyperliquid-testnet.xyz"
KEYCHAIN_SERVICE = "Atlas Hyperliquid testnet agent"
CONSENT = "ALLOW TESTNET IOC"
TERMINAL = {"filled", "partial", "canceled", "rejected"}


# Unknown statuses are never promoted to a settled state by suffix matching.
CANCELED = frozenset("""
    canceled marginCanceled vaultWithdrawalCanceled openInterestCapCanceled
    selfTradeCanceled reduceOnlyCanceled siblingFilledCanceled delistedCanceled
    liquidatedCanceled scheduledCancel
""".split())
REJECTED = frozenset("""
    rejected tickRejected minTradeNtlRejected perpMarginRejected reduceOnlyRejected
    badAloPxRejected iocCancelRejected badTriggerPxRejected marketOrderNoLiquidityRejected
    positionIncreaseAtOpenInterestCapRejected positionFlipAtOpenInterestCapRejected
    tooAggressiveAtOpenInterestCapRejected openInterestIncreaseRejected
    insufficientSpotBalanceRejected oracleRejected perpMaxPositionRejected
""".split())


def _require(ok, reason):
    if not ok:
        raise GuardError(reason)


def _ms():
    return time.time_ns() // 1_000_000


def _marker(path):
    """Any directory entry or inability to inspect it must veto an opening."""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _decimal(value):
    n = D(str(value))
    _require(n.is_finite(), "non-finite number")
    return n


def _fresh(timestamp):
    _require(type(timestamp) is int and -1000 <= _ms() - timestamp <= 10_000,
             "stale state or clock skew")


def _connect(account):
    # The Keychain item's account is public. Never pass its password in argv or env.
    from eth_account import Account
    from hyperliquid.exchange import Exchange
    from hyperliquid.utils.constants import TESTNET_API_URL
    from hyperliquid.utils.types import Cloid

    _require(TESTNET_API_URL == TESTNET == testnet_public.URL, "unexpected SDK endpoint")
    # Supply the exact universe to the SDK. Its constructor would otherwise fetch
    # spot and perpetual metadata before we can set the session transport policy.
    meta = testnet_public.read()["response"]
    instruments = ioc_depth.instruments(meta)
    try:
        key = subprocess.run(
            ["/usr/bin/security", "find-generic-password", "-s", KEYCHAIN_SERVICE,
             "-a", account, "-w"], capture_output=True, timeout=30, check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        raise GuardError("testnet agent unavailable in Keychain") from None
    try:
        wallet = Account.from_key(key.decode("ascii"))
    except Exception:
        raise GuardError("invalid Keychain agent") from None
    finally:
        del key
    _require(wallet.address.lower() != account, "master key forbidden")
    exchange = Exchange(wallet, base_url=TESTNET, account_address=account, timeout=6,
                        meta=meta, spot_meta={"tokens":[], "universe":[]})
    for client in (exchange, exchange.info):
        client.session.max_redirects = 0
        client.session.trust_env = False
    try:
        for coin, spec in instruments.items():
            _require(exchange.info.name_to_asset(coin) == spec["asset"] and
                     exchange.info.asset_to_sz_decimals[spec["asset"]] == spec["digits"],
                     "unexpected testnet SDK mapping")
        exchange.atlas_instruments = instruments
        role = exchange.info.post("/info", {"type": "userRole", "user": wallet.address})
        _require(role["role"] == "agent" and role["data"]["user"].lower() == account,
                 "not the dedicated account's testnet agent")
    except BaseException:
        exchange.session.close()
        exchange.info.session.close()
        raise
    return exchange, Cloid


def _position(state, coin):
    _fresh(state["time"])
    legs = [row["position"] for row in state["assetPositions"] if row["position"]["coin"]==coin]
    _require(len(legs)<=1, "ambiguous dedicated position")
    return _decimal(legs[0]["szi"]) if legs else D(0)


def _flat_cash(state):
    """Use only the default perps ledger with no inventory or margin in use."""
    summary = state["marginSummary"]
    value = _decimal(summary["accountValue"])
    _require(state["assetPositions"] == [] and _decimal(summary["totalNtlPos"]) == 0
             and _decimal(summary["totalMarginUsed"]) == 0
             and _decimal(summary["totalRawUsd"]) == value, "inconsistent flat account")
    return value


def _order_progress(previous, current, qty):
    """Retain the same venue order and never lose previously observed executions."""
    status=current['status']
    remaining=_decimal(current['remaining'])
    _require(type(current['oid']) is int and current['oid']>0
             and type(current['created']) is type(current['changed']) is int
             and 0<current['created']<=current['changed'] and 0<=remaining<=abs(qty),
             'invalid order observation')
    _require(status in CANCELED or status in REJECTED or status in ('open','filled'),
             'unresolved status')
    if status=='open':
        _require(remaining>0,'open order without residual')
    if previous is None:
        return
    _require(current['oid']==previous['oid'] and current['created']==previous['created'],
             'venue order identity changed')
    _require(current['changed']>=previous['changed']
             and remaining<=_decimal(previous['remaining']),'venue order regressed')
    _require(status==previous['status'] or (previous['status']=='open' and status not in REJECTED),
             'conflicting venue status')


def _batch(fills, plan, oid, created, status_time):
    """Prove the chain of inventory transitions, even across simultaneous partial fills."""
    signed = D(plan['qty'])
    side = 'B' if signed>0 else 'A'
    position = D(plan['before'])
    venue_margin.lot(plan,signed)
    venue_margin.lot(plan,position)
    seen = set()
    fee = closed = value = total = D(0)
    # Within a single marketable order, all fills must move in one direction.
    ordered = sorted(fills, key=lambda f:(_decimal(f['startPosition'])*(1 if signed>0 else -1)))
    last = created
    for f in ordered:
        key = f['time'], f['tid']
        _require(type(f['time']) is int and type(f['tid']) is int and f['tid']>=0
                 and last<=f['time']<=status_time and key not in seen, 'duplicate or misplaced fill')
        seen.add(key)
        last = f['time']
        price, amount = _decimal(f['px']), _decimal(f['sz'])
        venue_margin.lot(plan,amount)
        _require(type(f['oid']) is int and f['oid']==oid and f['coin']==plan['coin']
                 and f['side']==side and f.get('feeToken')=='USDC'
                 and _decimal(f['startPosition'])==position and not f.get('liquidation')
                 and amount>0 and price>0 and (price-D(plan['price']))*signed<=0,
                 'unmatched fill or inventory sequence')
        position += amount.copy_sign(signed)
        total += amount
        value += price*amount
        fee += _decimal(f['fee'])
        closed += _decimal(f['closedPnl'])
    _require(total<=abs(signed), 'overfilled order')
    return dict(filled=total, position=position, notional=value,
                fees=fee, realized=closed, fills=ordered)


def _fill_facts(fills):
    # Preserve the complete wire records, including optional execution fields.
    # Reordering JSON keys or API rows is harmless. _batch sorts by inventory.
    return json.dumps(fills,sort_keys=True,separators=(',',':'),allow_nan=False)


class Gateway:
    """One context, one account, one durable journal, one outstanding intent."""

    def __init__(self, account: str, journal: Path, *, consent: str):
        _require(consent == CONSENT, "testnet consent required")
        _require(re.fullmatch(r"0x[0-9a-fA-F]{40}", account), "invalid account")
        self.account = account.lower()
        self.path = Path(journal).resolve()
        self.stop = self.path.parent / "STOP_TESTNET"

    def __enter__(self):
        self.lock = Path(str(self.path) + ".lock").open("a+")
        self.db = None
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.lock.seek(0)
            registered = self.lock.read()
            _require(not registered or (self.path.is_file() and self.path.stat().st_size>0),
                     "registered testnet journal missing or empty")
            self.db = sqlite3.connect(self.path)
            self.file_id = self._storage_id()
            self.db.row_factory = sqlite3.Row
            tables={r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            _require(not tables or ({'owner','events','intents'}<=tables and 'ledger' not in tables),
                     'not a dedicated testnet database')
            self.db.executescript("""
                PRAGMA synchronous = FULL;
                CREATE TABLE IF NOT EXISTS owner(singleton INTEGER PRIMARY KEY, account TEXT);
                CREATE TABLE IF NOT EXISTS identity(
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1), namespace TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS intents(
                    ref TEXT PRIMARY KEY, cloid TEXT UNIQUE, ts INTEGER, plan TEXT,
                    state TEXT, result TEXT, opening INTEGER, equity TEXT);
                CREATE TABLE IF NOT EXISTS events(
                    id INTEGER PRIMARY KEY, ts INTEGER, ref TEXT, kind TEXT, detail TEXT);
            """)
            with self.db:
                self.db.execute("INSERT OR IGNORE INTO owner VALUES(1,?)", (self.account,))
            _require(self.db.execute("SELECT account FROM owner").fetchone()[0] == self.account,
                     "journal bound to different account")
            with self.db:
                self.db.execute("INSERT OR IGNORE INTO identity VALUES(1,?)", (secrets.token_hex(16),))
            self.namespace = self.db.execute("SELECT namespace FROM identity").fetchone()[0]
            _require(re.fullmatch(r"[0-9a-f]{32}",self.namespace), "bad journal identifier")
            _require(not registered or registered==self.namespace, "testnet journal identity changed")
            if not registered:
                self.lock.write(self.namespace)
                self.lock.flush()
                os.fsync(self.lock.fileno())
            self._ready()
            self.exchange, self.cloid = _connect(self.account)
            self.info = self.exchange.info
            self._check_endpoint()
            self._http = testnet_wire.Session(self.exchange.session, TESTNET + '/exchange')
            self.exchange.session = self._http
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_):
        if self.db is not None:
            self.db.close()
            self.db = None
        self.lock.close()
        if getattr(self, 'exchange', None) is not None and getattr(self, '_http', None):
            self.exchange.session = self._http.original
            self._http = None
        for client in (getattr(self, "info", None), getattr(self, "exchange", None)):
            if client is not None:
                client.session.close()
        self.info = self.exchange = None

    def _ready(self):
        _require(not self.db.execute("SELECT 1 FROM sqlite_master WHERE name='rehearsal'").fetchone(),
                 "supervised journal requires the bound controller")

    def _write(self, **options):
        return self.db

    def _storage_id(self):
        info=self.path.lstat()
        _require(self.path.is_file() and not self.path.is_symlink() and info.st_nlink==1,
                 'unsafe testnet journal path')
        return info.st_dev,info.st_ino

    def _dispatch_guard(self, opening):
        _require(self._storage_id()==self.file_id and self.path.stat().st_size>0,
                 'testnet journal replaced or unavailable')

    def _transport_guard(self, opening):
        self._dispatch_guard(opening)

    def _wire(self, ref, plan, expiry, start, *, cancel=False, origin=None, approval=None):
        """Limit one SDK send to the committed intent. No signature enters the journal."""
        _require(self.exchange.session is self._http, 'changed testnet transport')
        issued = time.monotonic_ns()
        expected = testnet_wire.action(plan, cancel)
        opening = not cancel and not plan['reduce_only']

        def check(nonce, attempt):
            self._check_endpoint()
            _require(self.exchange.session is self._http and self._storage_id()==self.file_id,
                     'testnet connection or storage changed')
            with self._write():
                row = self._row(ref)
                _require(row['state']==('open' if cancel else 'pending') and
                         row['cloid']==plan['cloid'] and json.loads(row['plan'])==plan,
                         'testnet intent changed')
                previous = self.db.execute(
                    "SELECT detail FROM events WHERE kind='sdk_reservation' ORDER BY id DESC LIMIT 1"
                ).fetchone()
                _require(not previous or json.loads(previous[0])['nonce']<nonce,
                         'testnet nonce repeated or regressed')
                _require(row['ts']<=start<=nonce<=_ms() and nonce<expiry, 'invalid testnet nonce')
                # This is a reservation, never proof the request left or was filled.
                self._event(ref,'sdk_reservation',dict(nonce=nonce,expiry=expiry,
                            action=expected['type'],cloid=plan['cloid'],start=start))
            attempt.stage = 'authority'
            signal_window = self._transport_guard(opening)
            self._same_instrument(plan)
            if not cancel:
                _fresh(plan['account_ms'])
                _fresh(plan['book_ms'])
            _require(not opening or not self._entry_blocked(), 'testnet stopped')
            attempt.stage = 'deadline'
            now, tick = _ms(), time.monotonic_ns()
            _require(nonce<=now<expiry and 0<=tick-issued<(expiry-start)*1_000_000,
                     'testnet send expired')
            if opening:
                _require(signal_window is None or signal_window[0]<=now<=signal_window[1],
                         'paper signal expired')
                _require(expiry==venue_margin.window(plan['entry_clock'],plan['margin'],
                         plan['book_ms'],approval,now,tick-origin),'entry deadline changed')

        return self._http.authorize(expected,expiry,check)

    def _check_endpoint(self):
        _require(self.exchange.base_url == self.info.base_url == TESTNET,
                 "only testnet is permitted")
        _require(not logging.getLogger().isEnabledFor(logging.DEBUG),
                 "disable debug logging to protect signed requests")

    def _row(self, ref):
        return self.db.execute("SELECT * FROM intents WHERE ref=?", (ref,)).fetchone()

    def pending(self):
        return [r["ref"] for r in self.db.execute("SELECT ref,state FROM intents")
                if r["state"] not in TERMINAL]

    def _event(self, ref, kind, detail):
        self.db.execute("INSERT INTO events(ts,ref,kind,detail) VALUES(?,?,?,?)",
                        (_ms(), ref, kind, json.dumps(detail)))

    def _record(self, ref, state, **detail):
        result = dict(ref=ref, state=state, **detail)
        with self._write():
            self.db.execute("UPDATE intents SET state=?, result=? WHERE ref=?",
                            (state, json.dumps(result), ref))
            self._event(ref, state, detail)
        return result

    def _entry_blocked(self):
        return _marker(self.stop)

    def _instrument(self, coin):
        _require(coin in ioc_depth.DIGITS, "unsupported market")
        asset = self.info.name_to_asset(coin)
        _require(type(asset) is int and 0 <= asset < 10000, "wrong perp asset")
        digits = self.info.asset_to_sz_decimals.get(asset)
        _require(type(digits) is int and digits == ioc_depth.DIGITS[coin],
                 "unexpected lot precision")
        contract = dict(asset=asset, digits=digits)
        expected = getattr(self.exchange, "atlas_instruments", None)
        _require(expected is None or expected.get(coin) == contract, "contract mapping changed")
        return contract

    def _same_instrument(self, plan):
        _require(self._instrument(plan["coin"]) == plan.get("instrument"),
                 "instrument differs from intent")

    def _preflight_account(self, equity, timestamp, before, marked, reduce_only):
        """Supervised sessions must record this snapshot before another network call."""

    def _preflight(self, coin, qty, reduce_only):
        contract = self._instrument(coin)
        digits = contract["digits"]
        _require(0 < abs(qty) <= 1 and qty == qty.quantize(D(1).scaleb(-digits)),
                 "invalid quantity or lot size")
        mode = None
        if not reduce_only:
            # Unified and portfolio margin accounts require different balance sources.
            # An unavailable mode endpoint must never disable protective reductions.
            mode = self.info.query_user_abstraction_state(self.account)
            _require(mode == "disabled", "require explicitly disabled account abstraction")
        _require(self.info.open_orders(self.account) == [], "open orders present")
        state = self.info.user_state(self.account)
        before = _position(state, coin)
        equity = _decimal(state["marginSummary"]["accountValue"])
        marked=venue_margin.capture(state,coin)
        self._preflight_account(equity,state["time"],before,marked,reduce_only)
        venue_margin.lot(dict(coin=coin,instrument=contract),before)
        margin = None
        if not reduce_only:
            _require(not self._entry_blocked(), "testnet stopped")
            _flat_cash(state)
            self._margin_tick=time.monotonic_ns()
            margin=venue_margin.active(self.info,self.account,coin,_ms)
        book = self.info.l2_snapshot(coin)
        if not reduce_only:
            self._quote_tick=time.monotonic_ns()
            self._quote_received=_ms()
        depth = ioc_depth.vetted(book, coin, digits, qty, not reduce_only)
        _fresh(depth["book_ms"])
        bid, ask, price = (D(depth[k]) for k in ("bid", "ask", "price"))
        exposure = (abs(qty)*max(ask,price) if reduce_only else
                    venue_margin.entry(margin,self.account,coin,qty,ask,price,_ms()))
        _require(exposure <= 25, "order exceeds $25")
        if reduce_only:
            _require(before * qty < 0 and abs(qty) <= abs(before), "not a reduction")
        else:
            _require(not self._entry_blocked(), "testnet stopped")
            _fresh(state["time"])
            _require(abs(qty * price) >= 10 and exposure <= equity / 10
                     and exposure <= _decimal(state["withdrawable"]), "entry capital limit")
            past = self.db.execute(
                "SELECT equity FROM intents WHERE opening=1 AND ts>? ORDER BY ts",
                (_ms() - 86_400_000,)).fetchall()
            _require(len(past) < 3, "entry frequency cap")
            if past:
                _require(equity > max(_decimal(r[0]) for r in past) - 2,
                         "testnet equity loss cap")
        return {"coin": coin, "qty": str(qty), "reduce_only": reduce_only,
                "before": str(before), "price": str(price), "equity": str(equity),
                "withdrawable": str(state["withdrawable"]) if not reduce_only else None,
                "book_ms": book["time"], "account_ms": state["time"], "abstraction": mode,
                "bid": str(bid), "ask": str(ask), "book": book, "depth": depth,
                "margin": margin, "exposure": str(exposure),
                "marked":marked,
                "instrument": contract}

    def submit(self, ref: str, coin: str, signed_size: str, *, valid_until_ms: int,
               reduce_only: bool = True):
        """Positive buys, negative sells. Reuse the exact ref on recovery."""
        self._check_endpoint()
        _require(re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", ref), "invalid reference")
        _require(type(reduce_only) is bool, "explicit boolean required")
        qty = _decimal(signed_size)
        old = self._row(ref)
        if old:
            p = json.loads(old["plan"])
            _require((coin, qty, reduce_only) == (p["coin"], D(p["qty"]), p["reduce_only"]),
                     "reference already used for a different order")
            return self.reconcile(ref)
        _require(not self.pending(), "reconcile outstanding intent first")
        origin = time.monotonic_ns()
        start = _ms()
        _require(type(valid_until_ms) is int and 0 < valid_until_ms - start <= 30_000,
                 "require decision expiring within 30 seconds")
        plan = self._preflight(coin, qty, reduce_only)
        cid = "0x" + hashlib.sha256(f"testnet/{self.account}/{self.namespace}/{ref}".encode()).hexdigest()[:32]
        preflight = _ms()
        with self._write(opening=not reduce_only):
            reserved = _ms()
            _require(reserved>=preflight, "reservation clock regressed")
            if reduce_only:
                expiry = min(valid_until_ms, preflight + 5000)
            else:
                timing=plan['entry_clock']=dict(start=start,received=self._quote_received,
                            margin_ns=self._margin_tick-origin,quote_ns=self._quote_tick-origin,
                            reserved_ns=time.monotonic_ns()-origin)
                expiry=venue_margin.window(timing,plan['margin'],plan['book_ms'],valid_until_ms,
                                           reserved,timing['reserved_ns'])
            plan.update(cloid=cid, expiry=expiry, namespace=self.namespace)
            self.db.execute("INSERT INTO intents VALUES(?,?,?,?,'pending',NULL,?,?)",
                            (ref, cid, reserved, json.dumps(plan), int(not reduce_only),
                             plan["equity"]))
            self._event(ref, "intent", plan)
        # A crash from here on must never cause automatic resubmission.
        _require(self._storage_id()==self.file_id,'testnet journal replaced')
        try:
            self._check_endpoint()
            self._dispatch_guard(not reduce_only)
            self._same_instrument(plan)
            _fresh(plan["account_ms"])
            _fresh(plan["book_ms"])
            _require(reduce_only or not self._entry_blocked(), "expired or stopped")
            send_time = _ms()
            _require(send_time>=reserved, "dispatch clock regressed")
            remaining = expiry - send_time
            if not reduce_only:
                _require(expiry==venue_margin.window(timing,plan['margin'],plan['book_ms'],
                         valid_until_ms,send_time,time.monotonic_ns()-origin),'changed entry expiry')
            _require(remaining >= (1 if reduce_only else ioc_depth.MIN_SEND_MS), "expired or stopped")
        except GuardError as err:
            _require(self._storage_id()==self.file_id,'testnet journal replaced')
            return self._record(ref, "rejected", reason=str(err))
        attempt = None
        try:
            with self._wire(ref,plan,expiry,send_time,origin=origin,approval=valid_until_ms) as attempt:
                self.exchange.set_expires_after(expiry)
                reply = self.exchange.order(coin, qty > 0, float(abs(qty)), float(plan["price"]),
                                            {"limit": {"tif": "Ioc"}}, reduce_only=reduce_only,
                                            cloid=self.cloid(cid))
            _require(reply["status"] == "ok" and reply["response"]["type"] == "order",
                     "ambiguous response")
            status, = reply["response"]["data"]["statuses"]
            _require(type(status) is dict and len(status)==1, "ambiguous order response")
            if "error" in status:
                _require(isinstance(status["error"],str) and status["error"], "ambiguous rejection")
                return self._record(ref, "rejected", reason=status["error"])
            _require("filled" in status or "resting" in status, "unrecognized acknowledgement")
            with self._write():
                self._event(ref, "ack", status)
        except Exception as err:
            if attempt is not None and attempt.denied:
                _require(self._storage_id()==self.file_id,'testnet journal replaced')
                return self._record(ref, "rejected", reason="testnet transport veto",
                                    stage=attempt.stage)
            return self._record(ref, "uncertain", reason=type(err).__name__)
        return self.reconcile(ref)

    def cancel(self, ref):
        """Cancel a known pending intent by cloid. A cancel ack is not settlement."""
        self._check_endpoint()
        row = self._row(ref)
        _require(row and row["state"] not in TERMINAL, "no pending intent")
        # A cancel is a write. Re-check identity even when the previous poll said open.
        current = self.reconcile(ref)
        if current["state"] != "open":
            return current
        with self._write():
            self._event(ref, "cancel_intent", row["cloid"])
        self._dispatch_guard(False)
        plan = json.loads(row["plan"])
        self._same_instrument(plan)
        attempt = None
        try:
            start = _ms()
            with self._wire(ref,plan,start+5000,start,cancel=True) as attempt:
                self.exchange.set_expires_after(start + 5000)
                result = self.exchange.cancel_by_cloid(plan["coin"],self.cloid(row["cloid"]))
            with self._write():
                self._event(ref, "cancel_reply", result)
        except Exception as err:
            if attempt is not None and attempt.denied:
                _require(self._storage_id()==self.file_id,'testnet journal replaced')
                return self._record(ref, "uncertain", reason="testnet cancel veto",
                                    stage=attempt.stage)
            return self._record(ref, "uncertain", reason=type(err).__name__)
        return self.reconcile(ref)

    def reconcile(self, ref):
        self._check_endpoint()
        row = self._row(ref)
        _require(row is not None, "unknown intent")
        if row["state"] in TERMINAL:
            return json.loads(row["result"])
        try:
            return self._inspect(row)
        except Exception as err:
            return self._record(ref, "uncertain", reason=type(err).__name__)

    def _observe_order(self,ref,qty,observation):
        # The first valid status can be the only identity after a lost ACK.
        # Commit it before another network operation, including a fill history read.
        last=self.db.execute("""SELECT detail FROM events WHERE ref=? AND kind='order_seen'
                                ORDER BY id DESC LIMIT 1""",(ref,)).fetchone()
        previous=json.loads(last[0]) if last else None
        _order_progress(previous,observation,qty)
        if not previous:
            # Older pending journals could already have an ACK-less open poll.
            for record in self.db.execute("SELECT detail FROM events WHERE ref=? AND kind='open'",(ref,)):
                _require(json.loads(record[0])['oid']==observation['oid'],'open order identity changed')
            for record in self.db.execute("""SELECT detail FROM events WHERE ref<>?
                                            AND kind IN ('order_seen','open')""",(ref,)):
                _require(json.loads(record[0])['oid']!=observation['oid'],'reused venue order id')
        if previous!=observation:
            with self._write():
                self._event(ref,'order_seen',observation)

    def _settlement_observed(self,state):
        """The supervised controller also checks the equity of this account snapshot."""

    def _observe_fills(self,ref,fills):
        """Pin every validated prefix before the next request, even on a short page."""
        last=self.db.execute("""SELECT detail FROM events WHERE ref=? AND kind='fills_seen'
                                ORDER BY id DESC LIMIT 1""",(ref,)).fetchone()
        previous=json.loads(last[0]) if last else []
        common=min(len(previous),len(fills))
        if _fill_facts(previous[:common])!=_fill_facts(fills[:common]):
            # Both snapshots independently passed the signed inventory checks.
            # A later response cannot tell us which trade actually occurred.
            with self._write():
                self._event(ref,'fill_conflict',fills)
            raise GuardError('conflicting fill evidence')
        _require(len(fills)>=len(previous),'earlier fills unavailable')
        if len(fills)>len(previous):
            with self._write():
                self._event(ref,'fills_seen',fills)

    def _inspect(self, row):
        ref, cid = row["ref"], row["cloid"]
        _require(not self.db.execute("SELECT 1 FROM events WHERE ref=? AND kind='fill_conflict'",
                                     (ref,)).fetchone(),'conflicting fill evidence')
        p = json.loads(row["plan"])
        _require(p['cloid']==cid and p.get('namespace',self.namespace)==self.namespace,
                 "intent metadata mismatch")
        qty = D(p["qty"])
        side = "B" if qty > 0 else "A"
        result = self.info.query_order_by_cloid(self.account, self.cloid(cid))
        if result["status"] != "order":
            return self._record(ref, "uncertain", reason="order not confirmed")
        order = result["order"]["order"]
        status = result["order"]["status"]
        _require(order["cloid"] == cid and order["coin"] == p["coin"] and
                 order["side"] == side and order["reduceOnly"] is p["reduce_only"]
                 and _decimal(order["origSz"]) == abs(qty)
                 and _decimal(order["limitPx"]) == D(p["price"]), "order mismatch")
        oid = order["oid"]
        created,changed = order['timestamp'],result['order']['statusTimestamp']
        _require(type(oid) is int and oid>0 and type(created) is int and type(changed) is int
                 and max(p['account_ms'],row['ts']-10_000)<=created<=p['expiry']
                 and created<=changed<=_ms()+1000
                 and order['tif']=='Ioc' and order['isTrigger'] is False,
                 "invalid order metadata")
        ack = self.db.execute("SELECT detail FROM events WHERE ref=? AND kind='ack'",
                              (ref,)).fetchone()
        data = json.loads(ack[0]) if ack else {}
        if data:
            acknowledged = data.get('filled',data.get('resting'))
            _require(type(acknowledged['oid']) is int and acknowledged['oid']==oid, 'wrong ack oid')
        remaining = _decimal(order['sz'])
        venue_margin.lot(p,remaining)
        _require(status!='open' or 'filled' not in data,'open despite fill acknowledgment')
        self._observe_order(ref,qty,dict(oid=oid,created=created,changed=changed,
                                         status=status,remaining=str(remaining)))
        if status == "open":
            return self._record(ref, "open", oid=oid)
        rejected = status in REJECTED
        history = self.info.user_fills_by_time(self.account, row["ts"] - 10_000)
        _require(type(history) is list,"invalid fill history")
        batch = _batch([f for f in history if f['oid']==oid],p,oid,created,changed)
        self._observe_fills(ref,batch['fills'])
        _require(len(history)<500,"incomplete fill history")
        total = batch['filled']
        _require((not rejected or total==0) and (status!='filled' or total>0),
                 "inconsistent execution status")
        if 'filled' in data:
            _require(_decimal(data['filled']['totalSz'])==total and total>0, "fill ack mismatch")
        if not rejected:
            _require(total==abs(qty)-remaining, "unreconciled order remainder")
        _require(self.info.open_orders(self.account)==[], "open orders remain")
        state = self.info.user_state(self.account)
        after = _position(state, p["coin"])
        _require(state["time"]>=changed and after==batch['position'], "position mismatch")
        self._settlement_observed(state)
        final = ("filled" if total==abs(qty) else "partial" if total else
                 "rejected" if rejected else "canceled")
        return self._record(ref,final,oid=oid,exchange_status=status,order_time=created,
                            settled_ms=changed,qty=str(total.copy_sign(qty)),position=str(after),
                            account_ms=state["time"],settlement_equity=str(_decimal(state["marginSummary"]["accountValue"])),
                            fills=batch["fills"],notional=str(batch['notional']),
                            fees=str(batch['fees']),realized=str(batch['realized']),
                            net_closed_after_fees=str(batch['realized']-batch['fees']))
