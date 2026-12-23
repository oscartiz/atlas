"""Offline, point-in-time testnet order book study. No signing, dispatch or account access."""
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
from contextlib import closing
from decimal import Decimal as D
import json
import sqlite3
from statistics import median

import decision_snapshot as anchor
import decision_audit
from history import COINS, EVIDENCE, HOUR, canonical, digest, load
import ioc_depth as depth
from ioc_depth import GuardError, require
import journal
import rehearsal
from testnet_observe import DELAYS, WINDOWS
import testnet_public
import uptime


DATA = EVIDENCE / "testnet-windows.json.gz"
REPORT = EVIDENCE / "testnet-quotes.json"
CAPITAL = D(500)
FEE = D(".00045")


def checked_states(delta, samples):
    """Bind sampled primary positions to their own committed hashes and audit the full extension."""
    prior = anchor.run()["uptime"]
    require(delta["prior"]==prior["head"] and delta["rows"]["ledger"][0][0]==prior["tip"]+1,
            "unexpected quote study prefix")
    data = load()
    for coin, bars in load(anchor.BARS).items():
        data[coin].extend(bars)
    saved = load(anchor.DATA)
    earlier = anchor.anchor
    with closing(sqlite3.connect(":memory:")) as db:
        earlier.base.apply(db,"primary",load(earlier.sample.DATA),True)
        for part in (earlier.base.DATA,earlier.previous.DATA,earlier.DATA,anchor.DATA):
            earlier.base.apply(db,"primary",load(part)["rows"],False)
        require(journal.head(db)==prior["head"], "earlier paper ledger differs")
        earlier.base.apply(db,"primary",delta["rows"],False)
        db.execute("PRAGMA query_only=ON")
        report = decision_audit.replay(db,data,[*saved["books"],*delta["books"]])
        clock = uptime.assess(db,delta["t"])
        require(report["head"]==clock["head"] and not report["book_gaps"] and
                report["last_book"]==clock["last_ok"] and clock["healthy"],
                "paper audit failed for quote sample")
        last = prior["tip"]
        for sample in samples:
            for key in ("initial","final"):
                link = sample[key]
                require(last<=link["tip"]<=report["tip"] and type(link["stop"]) is bool,
                        "missing or unordered paper input")
                last = link["tip"]
                stamp,kind,body,h = db.execute("SELECT t,kind,body,hash FROM ledger WHERE id=?",
                                               (last,)).fetchone()
                require(kind=="commit" and h==link["head"] and
                        json.loads(body)["state"]==digest(link["state"]) and
                        stamp<=link["t"]<=delta["t"], "unlinked paper input")
    return dict(head=report["head"],prior=prior["head"],tip=report["tip"],through=report["through"],
                books=report["book_count"],marks=report["marks"],verified_ms=clock["credited_ms"],
                accounts=len(report["accounts"]),decisions=report["counts"]["decisions"])


def _frame(raw, after):
    if "failure" in raw:
        require(type(raw["failure"]) is str and type(raw["t"]) is int and raw["t"]>=after,
                "invalid failed observation")
        return raw["t"]
    a,b=raw["sent"],raw["arrived"]
    require(type(a) is type(b) is int and after<=a<=b<=a+10000, "invalid sampling clock")
    return b


def validate_sample(payload):
    require(payload["host"]==testnet_public.HOST, "unexpected quote source")
    first,last = payload["first"],payload["last"]
    start = _frame(first,0)
    specs = depth.instruments(first["response"])
    require(specs==depth.instruments(last["response"]), "testnet specifications changed")
    require(len(payload["samples"])==WINDOWS, "incomplete quote sample")
    for i, sample in enumerate(payload["samples"]):
        require(sample["index"]==i and start<=sample["initial"]["t"], "unordered quote windows")
        start = sample["initial"]["t"]
        for stage in ("sizing","quote",*(str(t) for t in DELAYS)):
            pair = sample[stage]
            require(set(pair)==set(COINS),"incomplete pair")
            start = max(_frame(pair[c],start) for c in COINS)
            if stage=="quote":
                # The final signal must be frozen before looking at the later books.
                require(start<=sample["final"]["t"],"paper veto before preflight")
                original = start
                start = sample["final"]["t"]
            elif stage in ("1","5"):
                require(all(r.get("sent",r.get("t"))>=original+1000*int(stage)-2
                            for r in pair.values()), "early follow-up quote")
    _frame(last,start)
    return specs


def _quote(raw,coin,digits,at=None):
    require("failure" not in raw, "quote unavailable")
    book = raw["response"]
    levels = depth.prices(book,coin,digits)
    require(-1000 <= (raw["arrived"] if at is None else at) - book["time"] <= 10000,
            "stale testnet input")
    return book, levels


def _signal(link, coin, model, start, side):
    require(not link["stop"],"paper stop")
    return rehearsal.signal_at(link["state"],link["t"],coin,model,start,side)


def _cost(depths):
    req,rev = depths["requested"],depths["reverse"]
    if not req["full"] or not rev["full"]:
        return None
    first, second = D(req["notional"]),D(rev["notional"])
    spread = abs(first-second)
    fees = (first+second)*FEE
    return dict(spread_and_depth=str(spread),fees=str(fees),combined=str(spread+fees),
                bps_of_entry=str((spread+fees)*10000/first))


def initial(sample,coin,spec):
    """Nothing here can see future quote observations."""
    start, end = sample["initial"], sample["final"]
    state = start["state"]
    model = state["model"]
    fraction = D(str(model["legs"][coin]["fraction"]))
    side = "long" if fraction>0 else "short" if fraction<0 else "flat"
    row = dict(index=sample["index"],coin=coin,side=side,model=model["id"],t=end["t"],
               paper_tip=end["tip"],reasons=[],passed=False)
    digits=spec["digits"]
    try:
        # Calculate a hypothetical size even when the active paper controls veto it.
        require(fraction!=0,"flat signal")
        sizing, levels = _quote(sample["sizing"][coin],coin,digits)
        qty = depth.size(levels[1][0][0], CAPITAL, fraction, digits)
        book, _ = _quote(sample["quote"][coin],coin,digits,end["t"])
        require(book["time"]>=sizing["time"],"book time regressed")
        estimate = depth.quote(book,coin,digits,qty)
        mark = D(str(next(m["mark"] for m in end["state"]["markets"] if m["coin"]==coin)))
        limit = D(estimate["price"])
        drift = limit/mark-1
        row.update(qty=str(qty),paper_mark=str(mark),limit_gap_bps=str(drift*10000),
                   depth=estimate,immediate_return_cost=_cost(estimate))
        reasons = row["reasons"]
        expiry = depth.entry_deadline(end["t"],book["time"],end["t"]+30000)
        if expiry-end["t"] < depth.MIN_SEND_MS:
            reasons.append("entry quote deadline too close")
        if not estimate["within_spread"]:
            reasons.append("wide spread")
        if not estimate["requested"]["full"]:
            reasons.append("insufficient entry depth")
        if not estimate["reverse"]["full"]:
            reasons.append("insufficient exit depth")
        if abs(drift)>D(".02"):
            reasons.append("limit over 2% from paper")
        if not (abs(qty)*limit >= 10 and abs(qty)*max(D(estimate["ask"]),limit)<=25 and
                abs(qty)*limit*D("1.004")<=min(D(20),CAPITAL*D(".05"),CAPITAL*abs(fraction))):
            reasons.append("outside size limits")
        a = _signal(start,coin,model["id"],state["started"],side)
        b = _signal(end,coin,model["id"],state["started"],side)
        require(a[0]==b[0]==fraction and a[2]<=b[2] and b[1]==mark,"paper signal moved")
        row["passed"]=not reasons
    except GuardError as err:
        row["reasons"].append(str(err))
    return row


def score(sample,coin,spec):
    row = initial({k:sample[k] for k in ("initial","final","index","sizing","quote")},coin,spec)
    row["later"]={}
    if "depth" not in row:
        return row
    qty = D(row["qty"])
    price = D(row["depth"]["price"])
    t = row["depth"]["book_ms"]
    for seconds in DELAYS:
        stage = str(seconds)
        raw = sample[stage][coin]
        try:
            book,levels=_quote(raw,coin,spec["digits"])
            require(book["time"]>t,"no newer quote")
            view=depth.walk(levels,qty,price)
            row["later"][stage]=dict(elapsed_ms=book["time"]-t,
                                     observed_ms=raw["arrived"]-row["t"],depth=view)
        except GuardError as exc:
            row["later"][stage]=dict(failure=str(exc))
    return row


def aggregate(rows):
    def distribution(values):
        return dict(n=len(values),low=str(min(values)),median=str(median(values)),
                    high=str(max(values))) if values else None
    priced = [r for r in rows if r.get("depth")]
    eligible = [r for r in priced if r["passed"]]
    def coverage(group, delay):
        later = [row["later"][str(delay)] for row in group]
        visible = [x for x in later if "depth" in x]
        return dict(full=sum(x["depth"]["full"] for x in visible),observed=len(visible),
                    elapsed_ms=distribution([D(x["elapsed_ms"]) for x in visible]))
    return dict(windows=len(rows),priced=len(priced),passed=len(eligible),
                reasons=dict(Counter(x for row in rows for x in row["reasons"])),
                two_sided=sum(bool(x["immediate_return_cost"]) for x in priced),
                limit_gap_bps=distribution([D(x["limit_gap_bps"]) for x in priced]),
                cost_bps=distribution([D(x["immediate_return_cost"]["bps_of_entry"])
                                       for x in priced if x["immediate_return_cost"]]),
                fixed_limit={str(s):dict(all_priced=coverage(priced,s),
                                         passing_checks=coverage(eligible,s)) for s in DELAYS})


def replay(dataset):
    payload = dataset["sample"]
    require(digest(payload)==dataset["digest"],"changed testnet observations")
    instruments = validate_sample(payload)
    trail = checked_states(dataset["paper"],payload["samples"])
    rows = [score(s,c,instruments[c]) for s in payload["samples"] for c in COINS]
    return dict(public_testnet_only=True,credentials_used=False,approved_for_trading=False,
                dataset=digest(dataset),synthetic_balance=str(CAPITAL),assumed_fee=str(FEE),
                paper=trail,instruments=instruments,first=payload["first"]["sent"],
                last=payload["last"]["arrived"],observations=rows,
                totals={c:aggregate([x for x in rows if x["coin"]==c]) for c in COINS})


def run():
    report=replay(load(DATA))
    require(canonical(report)==canonical(json.loads(REPORT.read_text())),
            "testnet quote report mismatch")
    print("Verified",report["paper"]["marks"],"paper observations and",
          len(report["observations"]),"testnet quote comparisons")
    print("Paper hours verified",round(report["paper"]["verified_ms"]/HOUR,4))
    for c,s in report["totals"].items():
        print(c, s["passed"], "of", s["windows"],"passed public checks",s["reasons"])
    return report


if __name__=="__main__":
    run()
