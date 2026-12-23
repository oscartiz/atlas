# Supervised testnet rehearsal

The paper engine has no dependency on this module. The separate `Gateway` class can place **signed testnet orders** for an explicitly authorized rehearsal. It has no mainnet mode, CLI, background task or automatic strategy connection. This build has passed simulated transport tests only. No exchange account was accessed to validate order placement.

## Holding and exit checks

[Review the 13 simulated sessions](../reports/Hold.html) or inspect the [polls, fills and closing balances](../evidence/hold-drill.json). Each exercise starts with 500 simulated USDC, opens one BTC position and runs the supervised controller against an isolated exchange double. All 13 ended with confirmed zero inventory. Twelve reconciled with no unexplained cash difference. One required accounting review.

**A hold needs current authorization.** A quote request can outlast the observation that allowed the last decision. The controller now rechecks stop files, supervision when present, the holding deadline, the paper account and snapshot ages after the quote arrives. The model, direction, fraction and trial must still match. The book and paper timestamps cannot move backward from the opening or a prior hold. The latest ask must keep exposure within both 20 USDC and 5% of observed equity.

The supervisor shortens its normal five-second wait after an opening fill or a hold when a deadline is nearer. A paper signal can be 90 seconds old, inclusive. The next [hourly funding boundary](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding) requires an updated paper observation. The controller also checks the 15-minute holding limit, its elapsed session timer and the age of both account and book data. A request in progress can still delay a response.

| Incident | Recorded behavior |
| --- | --- |
| Operator or paper stop during a quote | The same poll attempted a [reduce-only order](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/exchange-endpoint). A halt written only to the paper ledger also prevented holding. |
| Quote timeout with a stop | The local journal retained the stop after removal of the marker. Two simulated seconds later the worker reconnected and reduced the confirmed inventory once. |
| Supervisor lost, elapsed time exhausted, account too old or book clock reversed | Each event triggered an exit in the affected poll. |
| Stop during a journal write | Two evaluations passed, but only the first returned a hold. The controller caught the stop after saving the second evaluation. |
| Partial exit | The first reduction sold 0.00010 BTC. A second sold only the remaining 0.00025 BTC. |
| Signal expired | The supervisor started the exit at age 90,001 ms. |
| Hour changed before the next regular poll | The supervisor woke two seconds into the session. In the delayed-payment variant, the payment timestamp fell 30 ms after the exit fill. Flat inventory was confirmed, but the order of funding and fills needed review. |

For an already bound session with outstanding exposure, the controller checks both stop markers before connecting and again on failure. It retains the first observed stop. Keep an emergency marker in place until the stop is recorded. A marker created and removed entirely between checks may go unseen. A local stop cannot close a position without venue access, reliable inventory and executable liquidity. Independently verify open orders, inventory and balances during any outage.

The journal records a positive evaluation as `hold_check`. An offline replay reports `hold_checks` and checks each event against the previous account poll, confirmed position, opening plan, price levels, exposure limits and recorded timestamps. An event can still be followed immediately by a stop. The count does not prove an uninterrupted hold or establish that an old journal recorded every evaluation. Use `--check-guard` on the original host to check the journal against the separate owner index.

Run `python3 -B core/hold_drill.py` to repeat the exercise offline and compare it with the saved report. Run `python3 -B -m unittest tests.test_hold_guard tests.test_hold_recovery tests.test_hold_audit tests.test_hold_drill` for timing, reconnection and tampering checks. The exercise assumes a 20 ms fill delay. It provides no measurement of real latency, execution quality, strategy returns or paper uptime.

## Final dispatch and recovery

[Open the incident viewer](../reports/Dispatch.html) to compare each controller’s saved decisions with the simulated venue’s request log. Select a case to see which orders remained pending, whether a second worker ran and how the account reconciled.

**A saved order can still be stopped before HTTP handoff.** In the [14 simulated incidents](../evidence/dispatch-drill.json), all six opening vetoes held. Eight other runs interrupted the worker. Seven recovered to a verified flat account. One had no confirmed order or cancellation, so the new worker kept the original reference pending and refused to replace it.

### At the last local check

The [transport guard](../core/testnet_wire.py) sits between the pinned SDK and its HTTP session. Each permission covers one request to the testnet exchange endpoint. After the SDK prepares the request, the guard reconstructs the permitted [order or cancellation](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/exchange-endpoint) from the committed plan. It checks the asset ID, side, exact quantity, price, immediate-or-cancel instruction, reduce-only flag, client order ID, grouping and expiration. It refuses extra actions, a vault address or any builder instruction. A cancellation must name the original asset and client ID.

The journal reserves the SDK timestamp before a request can leave. The timestamp must increase across requests in that journal, including after restart. This check cannot coordinate other journals, hosts or signers. Use one dedicated agent per process as described in the [official nonce guidance](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/nonces-and-api-wallets). Atlas stores the reservation metadata without the signature. A reservation alone proves neither delivery nor execution.

For a monitored entry, a further heartbeat checks that the parent is still present. This second check cannot authorize a fresh entry. After it returns the controller rereads the committed journal and paper signal. It checks the operator marker, approval, instrument mapping and remaining quote lifetime. At handoff, the paper observation must still fall within 90 seconds and belong to the current funding hour. The local wall clock and elapsed time must both allow at least 500 ms before an opening expires. A stop that arrives after the last local check can race with the actual request. Always inspect the venue during an emergency.

| Observation in the journal | Interpretation |
| --- | --- |
| `sdk_reservation` | The nonce is consumed locally. The request might still be vetoed or interrupted. |
| `rejected` with reason `testnet transport veto` | The guard withheld this order before handing it to the HTTP client. The recorded stage identifies the failing check. The intent remains consumed. |
| `uncertain` with reason `testnet cancel veto` | The guard withheld the cancellation. The original order may still be open. |
| Lost response or interrupted process | Reconcile the same client ID and verified inventory. Never submit a replacement opening based on silence. |

### Account snapshots after restart

The controller compares the exchange timestamp of each new account sample with the greatest accepted timestamp in that approval’s ledger. A regressed sample triggers a persistent stop and an `account_regression` record. The controller discards the sample and preserves any earlier stop. It cannot use that balance to hold, place a reduction or confirm a flat account. A subsequent consistent observation can support an authorized protective exit. Equal timestamps are allowed when the other checks pass.

An order reported as created before its preflight account snapshot stays unconfirmed. The gateway excludes that order identity from subsequent cancellation decisions. The [offline audit](../core/execution_audit.py) also checks account chronology, rejected sample times, SDK reservations and order times against the original intent.

Inspect the `transport` section of the audit for the count of nonce reservations, withheld actions and rejected snapshots. A withheld action identifies its original reference and the check that failed. The four stages cover request contents, reservation, authority and deadline. For example, a 200 ms heartbeat that begins 100 ms before the next funding hour can invalidate an otherwise fresh approval. The boundary tests also cover a halt during that wait and expiry between the final read and HTTP handoff.

### Reproduce the incidents

These cases use the official Python SDK 0.24.1 serializer, a stub signer, simulated account data and an intercepted HTTP client. The parent starts real child processes in temporary directories. The worker has no access to a wallet or network in this exercise. A flat result includes an independent balance check. The exercise supplies no live execution, paper hours or return evidence.

| Simulated incident | Cases | Result |
| --- | ---: | --- |
| Testnet stop, paper stop or loss of supervision during dispatch | 3 | No opening reached the simulated venue. |
| Stalled clock, altered size or extended expiration | 3 | No opening reached the simulated venue. |
| Process exit after nonce reservation, before HTTP | 1 | The recovery worker made no order request and could not confirm flat. Manual review remained necessary. |
| Lost response after a full fill, partial fill or open order | 3 | The second process closed the verified size or canceled by the original ID. |
| Older balance during exposure or after exit | 2 | Each recovery discarded one stale sample. Both waited for current data. |
| Changed reduce-only flag or changed cancellation target | 2 | The guard withheld the altered request. The controller rechecked state before a valid protective action. |

Use the optional environment described in [Before connecting](#before-connecting). Both commands run offline. The second compares every case against the saved results.

```sh
python3 -B -m unittest tests.test_account_clock tests.test_order_identity tests.test_dispatch_evidence tests.test_last_dispatch tests.test_dispatch_boundary tests.test_process_sdk
python3 -B core/dispatch_drill.py
```

## Margin and execution checks

**One testnet entry requires the selected asset to show 1× cross margin in the dedicated account.** This is a local test policy. Atlas never changes leverage, moves collateral or switches the account mode. The venue’s [margining guide](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/margining) explains how the leverage setting affects initial margin. Cross margin can expose other collateral in the same account. A $20 exposure cap and a $1 loss stop cannot guarantee a maximum loss.

### Before opening

1. Check for an empty standard perps account and compare its balance with the earlier sizing observation. Save the new supervised equity reading and any resulting stop before requesting another quote. A later data outage or rebound cannot clear an observed loss stop.
2. Request [active asset data](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals) for that owner and contract. Require the returned user, coin and integer leverage to match. Block missing, malformed or unavailable data. Reject a limit more than 2% away from the venue mark. The separate check against the paper mark still applies.
3. Multiply the order quantity by the largest of the mark, ask and limit. Both entries in `maxTradeSzs` must cover the quantity. At 1×, both entries in `availableToTrade` must cover that entire exposure. This conservative check avoids relying on an assumed ordering of the two values. There is no guarantee of liquidity or execution.
4. Enforce the [gateway limits](#programmatic-interface) and the stricter [supervised limits](#limits-and-outcomes). For example, a $354 account with a 5% cap can take at most $17.70. A purchase of 0.00035 BTC has $17.5175 of exposure at a $50,050 limit. A $50,700 mark raises that to $17.745 and blocks the order.
5. Apply the [order deadline](#quote-checks-before-a-testnet-order) inside the database transaction and again before dispatch. The margin reply has no independent exchange timestamp in the documented example. The five-second bound starts at the local request. The UTC clock and elapsed time must both allow the minimum send interval. They cannot establish when the venue last updated the underlying setting.

### After a fill

At settlement and at every supervised holding poll, Atlas verifies signed inventory and reads the [perpetuals account summary](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals). It checks the position’s leverage, `positionValue` and the account’s `totalNtlPos`. The two notionals must agree for the single held contract. Missing or conflicting fields, a leverage change, or marked exposure above the smaller of $20 and 5% of equity sets a persistent stop. The book-based exposure check also remains in force. Equity evidence and any stop commit in the same transaction before settlement completes.

A verified residual can be reduced without the active asset request. The system still requires a usable book, verified inventory, an intact journal and the [original risk limits](#limits-and-outcomes). An unknown or contradictory size keeps execution blocked. Inspect the venue directly if that happens.

The [lot rules](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size) apply to the starting position, order, each fill and order remainder. Several off-lot fills cannot validate one another by adding to a legal total. A malformed fill leaves the order unresolved until consistent venue evidence becomes available. The controller never rounds a sub-lot position into a flat confirmation.

The [offline audit](#offline-audit-and-transport-verification) reports the entry mark, leverage, exposure and margin request duration under `margin.opening`. It checks the reservation clocks and associates the settlement sample with the confirmed position. `margin.breaches` preserves the stage, exchange account time, recorded values, applicable cap and reason. The cash reconciliation is a separate check. Preserve older journals intact. Records without these new fields cannot prove compliance with this policy.

### Simulated margin incidents

The [ten-case report](../evidence/margin-drill.json) uses invented balances, quotes, settings and orders. No account reads, signatures or exchange traffic occurred. All cases start with separate temporary journals. The two crash cases end a child process after its stop commits and before the fill becomes terminal. The original violation disappears from the simulated venue after restart.

| Test | Result |
| --- | --- |
| 20× leverage, insufficient capacity, excessive marked exposure, or unavailable asset data | Four blocked entries with zero orders. These runs make no claim of a confirmed closing balance. |
| Excessive notional or 20× leverage seen only at settlement | Both restarts recovered the existing order, preserved the stop and closed once. |
| $19.95 at the ask and $20.30 on the account | The marked exposure triggered an exit. In the partial-fill case the second order requested only the remaining 0.00025 BTC. |
| A reported 0.000005 BTC fill | The order remained pending for direct review. No replacement order or false flat confirmation occurred. |
| Healthy position followed by an operator stop | No spurious margin breach. The simulated position closed and cash reconciled. |

Run `python3 -B core/margin_drill.py` and `python3 -B -m unittest tests.test_margin_entry tests.test_margin_hold tests.test_margin_audit` from the source directory. The optional SDK tests in `tests.test_sdk_roundtrip` also exercise the request format, pre-signing vetoes and exit recovery with local transport doubles.

## Process monitor

The optional [foreground monitor](../core/process_guard.py) runs the supervised controller in a separate Python process. The only eligible environment is testnet. The monitor is absent from the installed paper services. All process and SDK evidence below comes from isolated simulations. **No rehearsal with an actual signed order has been performed.**

### Operator scope

Use only with explicit approval for one dedicated testnet owner, the exact paper signal, model, direction, deadline, cancellation, protective reductions, account history and one automatic recovery attempt. All [account preparations](#before-connecting) and [single-signal limits](#single-signal-controller) apply. Keep the exchange UI open. The local monitor cannot guarantee an exit.

The programmatic entry point is `process_guard.run(permit, paper_db, testnet_db, *, consent, supervisor_consent, controller_consent, gateway_consent)`. Its four acknowledgements correspond to the separate constants in `process_guard`, `supervisor`, `rehearsal` and `gateway`. They express the caller’s scope. They cannot authenticate human authorization. Use a trusted standalone Python program with an import-safe main guard because Python [spawns a new interpreter](https://docs.python.org/3/library/multiprocessing.html#the-spawn-and-forkserver-start-methods). Keep wallet material solely in Keychain. The worker looks up its own agent under the authorized owner. The parent receives no key or signed request.

Start with a new, absent journal file inside a private directory. Before the first worker starts, the monitor consumes that opportunity in a locked receipt beside the journal, ending in `.watch`, and a matching record under `~/Library/Application Support/AtlasPaper/testnet-watches/`. Preserve them with all existing journal and owner records. Reuse the original paths and approval for recovery. Changing paths cannot grant a fresh entry after a failed start. Deletion or coordinated rollback of all local records, a different host or an external writer can defeat these protections.

### How recovery works

1. The worker checks in before connection, at every poll and once more after the opening intent commits. A dedicated exchange order ID is recorded when the venue reports one. The monitor permits only one opening handshake. It never extends an order expiry or approval.
2. If the worker exits without a valid result or stops responding, the monitor must confirm the old process has exited before starting another. The second worker requires a committed supervised opening in the original journal. A durable stop is written before connection. Recovery can reconcile a pending order, cancel a confirmed open order by its original client ID, or place [reduce-only orders](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/exchange-endpoint) against verified inventory. It can never initiate or replace an entry. The six-reduction ceiling survives restarts.
3. A valid review request ends automation. Unknown orders, changed fills and missing receipts require venue inspection. A second process failure ends the invocation. A subsequent authorized call with the same records is exit-only. Do not start a new session to bypass a failed or incomplete one.
4. The foreground monitor checks a reported flat result against the local journal and matching owner index. A reconciled result must have the matching saved closing audit. The returned `attempts` lists the worker modes and how they ended. A returned worker can report an unresolved position. Read `flat_confirmed` and `accounting` separately and confirm directly on the exchange.

The setup allowance is 65 seconds. After setup a 45-second silence triggers timeout. The one-second heartbeat reply limit protects the worker if it loses the parent. These are engineering defaults. The original 15-minute holding limit and two-minute recovery limits still apply. Process startup, blocked operating-system calls and network latency can extend wall time.

For an emergency, create `STOP_TESTNET` beside the journal and monitor positions and open orders on the venue immediately. Any marker, including a dangling link or an inspection error, blocks entry. A direct `rehearsal.step(..., flatten=True)` on a watched session can record a stop but refuses order dispatch. Keep using the monitored path. Loss of the parent connection causes a responsive worker to latch an exit. If a receipt changes, the parent withdraws permission and allows a responsive worker a bounded interval to reduce, then reports a conflict for review. An interrupt can occur after the last check. If the whole Mac stops, both processes fail, the network is unreachable or the journal cannot establish inventory, local code may be unable to close the position.

### Offline process evidence

Run `python3 -B core/watch_drill.py` to reproduce the [ten cases](../evidence/watched-recovery.json). All use disposable journals and a simulated exchange stored independently of the worker. The freeze exercise shortens the silence threshold to 1.5 seconds. The tests send no signed orders and credit no paper time.

| Simulated event | Observed result |
| --- | --- |
| Normal run | One opening, one reduction and reconciled flat balance |
| Exit before an intent | Review required. Neither the original path nor a fresh path could retry the entry. |
| Intent committed, exchange has no record | Review required with no replacement order |
| Lost opening reply, failure during account read, exit while holding, or frozen worker | Each of the four recovered with one reduction and a reconciled flat balance |
| Lost partial exit reply | A second reduction closed only the remaining position |
| Lost final exit reply | Flat after reconciliation, with no further order |
| Recovery process also died | Review required. A subsequent exit-only check verified the existing close without another order. |

Run `python3 -B -m unittest tests.test_process_guard tests.test_fill_evidence tests.test_process_sdk` for the separate regression tests. With the pinned SDK installed, the tests run its order serializer through a process exit, with signing stubbed and HTTP intercepted locally. They check a partial entry, cancellation of a confirmed open order and a substituted trade ID. The conflicting ID left simulated inventory open for direct review. Without the SDK, the three transport cases are skipped.

## Public quote study

The [interactive replay](../reports/Testnet.html) opens on a proposed ETH sale at 21:52:20 UTC on 20 December 2026. It required **0.0114 ETH** at $1,547.60 or better. At the first observation the best bid of $1,549.10 provided 0.0077 ETH. The second bid of $1,548.30 covered the rest. After 5.327 seconds the best price and its size were unchanged, but the second bid was $1,547.30. Only 68% of the proposed sale remained visible within the limit.

The collector read testnet [public metadata and books](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) from 21:51:50 to 21:54:42 UTC. Twelve windows spaced 15 seconds apart produced 96 books. Each BTC and ETH observation used one sizing book, a second book for the limit and two later books for comparison. The proposed quantities and limits were frozen before looking at the later books. The delays start after receiving both preflight replies. The viewer shows actual differences between book timestamps.

| Public check | BTC | ETH |
| --- | ---: | ---: |
| Both entry and reverse size displayed initially | 12/12 | 12/12 |
| Passed public checks with the paper signal | 8/12 | 8/12 |
| Full proposed sale still displayed around one second later, among passes | 8/8 | 8/8 |
| Full proposed sale still displayed around five seconds later, among passes | 8/8 | 7/8 |
| Median immediate round-trip cost across all books, in basis points | 17.20 | 16.09 |

The archived quote study predates the account margin checks. The sample contains no actual account settings or asset capacity responses. The eight vetoes came from two adverse order book signals on the paper feed. The windows share four paper checkpoints. They cannot support independent fill-rate or profitability estimates. Each hypothetical order uses $500 of simulated equity in isolation. There were no balance queries, actual orders, fees or fills. The cost estimate walks both sides of the same book and applies an assumed 4.5 basis points to each side. There is no holding time, funding or model of how trading changes the book. Actual queue priority, competing orders and network delays remain unknown.

Run `python3 -B research/quote/quote_study.py` to check the [saved public responses and paper records](../evidence/testnet-windows.json.gz) against the [report](../evidence/testnet-quotes.json). Run `python3 -B research/quote/quote_page.py` to regenerate the page. Both commands work offline. With the optional SDK installed, `python3 -B -m unittest tests.test_public_quotes tests.test_quote_math tests.test_depth_recovery tests.test_ioc_liquidity` also checks serialized order and cancellation data. The test replaces signing and HTTP transport with local doubles. It exercises all 24 books in isolation, including quotes the paper guard vetoed.

## Quote checks before a testnet order

The connection reads the unfiltered default perpetuals universe from the [testnet information endpoint](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api). Hyperliquid defines a perpetual [asset ID](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/asset-ids) as its index in that response. BTC was 3 and ETH was 4 during collection. The gateway resolves these at connection time, verifies the SDK mapping, checks quantity precision and records the instrument with the intent. It rejects changed mappings on dispatch and cancellation. The supervisor also checks the original instrument before reducing.

The entry guard validates the full received ladder, checks ticks, lot sizes and the spread, then walks both sides. It requires the full proposed size to be visible within the rounded entry limit and within an equivalent reverse limit. This checks current liquidity only. A protective reduction still attempts the requested size against a valid thin book. An invalid book, inconsistent instrument or unavailable metadata may prevent action. Inspect the venue directly in that case.

The two-second opening limit is a conservative engineering choice made after observing the sample. It has no statistical calibration. The [exchange expiry](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/exchange-endpoint) is the earliest of the approval deadline, five seconds from the margin request, two seconds from the exchange book time and two seconds from local receipt of that book. Atlas requires at least 500 milliseconds remaining before reserving the intent and checks again before sending. A local rejection after reservation still consumes an attempt. Reductions keep their five-second maximum after preflight. A later quote cannot extend an earlier order.

The closing audit rechecks the sizing book, second book, contract, deadline and full limit calculations. For actual fills in a rehearsal journal, `additional_cost_vs_displayed` compares execution with the contemporaneous preflight ladder for the quantity traded. Positive values mean worse execution. This comparison excludes fees and is already reflected in execution prices. Do not subtract it again. The field is null for zero fills or when the recorded ladder cannot explain the full executed amount.

## Before connecting

1. Obtain separate authorization for the account, testnet use, session and limits. Use a dedicated, single-writer, standard USDC perps testnet account. Keep other strategies, spot, vaults, subaccounts, external orders and manual trades off that account. Verify that the approved asset already uses 1× cross margin. The gateway checks the reported settings and never changes exchange leverage.
2. In a separate virtual environment, install the pinned [official Python SDK](https://pypi.org/project/hyperliquid-python-sdk/0.24.1/) with `python -m pip install -r requirements-testnet.txt`. The paper environment can stay unchanged.
3. Use a dedicated testnet API wallet. In macOS Keychain Access create a generic password with item name `Atlas Hyperliquid testnet agent`, account set to the lower-case **owner** address, and password set to the hex **agent** private key. Keep secrets out of code, command lines, logs, environment variables and chat. Avoid debug logging. The gateway checks the agent's testnet [user role](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) against the owner. Revoke the agent when finished and follow Hyperliquid's [wallet and nonce guidance](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/nonces-and-api-wallets) on key reuse.
4. Use a private local directory with one durable journal path for the account. Keep it on the same local volume as the user's Application Support directory. Preserve the journal and its adjacent `.lock` file across runs. The database stores public order data, account equity and execution history. Never use a second copy to bypass unresolved state or limits.

## Programmatic interface

The following example defines a function only. It sends no order until called. The caller must independently approve each request, enforce its own loss and drawdown policy, and persist a unique decision reference before submission.

```python
from gateway import Gateway

def rehearse(owner, journal, ref, coin, signed_size, expiry_ms, *, closing=True):
    with Gateway(owner, journal, consent="ALLOW TESTNET IOC") as gateway:
        for pending_ref in gateway.pending():
            gateway.reconcile(pending_ref)
        if gateway.pending():
            raise RuntimeError("Reconcile outstanding orders with the exchange")
        return gateway.submit(
            ref, coin, signed_size,
            valid_until_ms=expiry_ms,
            reduce_only=closing,
        )
```

Use a string size in base units. A positive value buys and a negative value sells. The default is reduce-only. Opening requires an explicit `closing=False` and a flat account. Set an absolute decision expiry in Unix milliseconds at the decision source, within 30 seconds. The gateway sets an [exchange expiry](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/exchange-endpoint) no later than five seconds after preflight. Keep the Mac clock synchronized. Any failed preflight or dependency error should stop the caller.

- Only BTC and ETH perpetuals are eligible. Both sides use marketable immediate-or-cancel limits within 10 basis points of the observed touch, subject to [price and lot precision](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size). Spreads above 20 basis points, stale state over 10 seconds, empty books and existing open orders block dispatch.
- Entry requires the [account abstraction query](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) to return `disabled`. Atlas rejects even `default` because it wants explicit evidence that abstraction is off. [Unified and portfolio margin balances](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/account-abstraction-modes) require different accounting. The gateway checks for zero position notional, no margin in use and matching raw cash and equity at entry. It never changes account mode.
- The $25 gateway cap uses the largest of mark, ask and limit for entries and the larger of ask and limit for reductions. This preflight estimate can differ from actual fill value. Entries require at least $10, sufficient withdrawable balance and exposure no greater than 10% of account equity. Up to three opening intents are allowed per rolling 24 hours, including rejects. A $2 drop from the highest recorded opening equity in that window blocks entry. This sampled limit cannot detect all intraday losses, transfers or gaps.
- Create a file named `STOP_TESTNET` beside the journal to block new exposure. This leaves cancellation and valid reductions available. It does not cancel an order already in flight or close a position. A reduction must strictly shrink the existing position without reversing it. Freshness, price, outstanding-intent and $25 checks still apply. Monitor the account directly and use the exchange UI for emergency intervention if the gateway is unavailable.

## Recovery and sign-off

Each reference maps to a deterministic 128-bit client order ID within a randomly named, persistent journal. The same reference in a different rehearsal receives a different ID. Preserve the original journal throughout recovery. The intent and price bounds commit to SQLite before dispatch. Reusing a reference with the same side, quantity, symbol and reduction flag returns its recorded outcome or attempts reconciliation. It never resends. A changed request with the same reference fails.

The gateway stores the journal identifier in the lock file. It rejects a missing, empty or replaced registered journal and checks the open file's identity again before dispatch. The low-level gateway refuses a controller journal. Its own per-journal checks cannot coordinate separate journals or processes on other hosts. Use the supervised controller for the protections below.

- `filled` and `partial` carry the signed executed quantity, resulting position and raw matching fills. The IOC remainder expires. Verify fees and actual quantity against the exchange. Use a new reference only for a separately approved decision.
- `rejected` or `canceled` is terminal for that reference. Review the journal's `events` and `intents` tables before considering another decision.
- For `open`, use `gateway.cancel(ref)` to request cancellation by client order ID. The gateway checks order status again. A cancel reply alone does not release the lock on new orders.
- For `uncertain`, a crash or a timeout, reopen the same journal and call `gateway.reconcile(ref)` with backoff. The gateway checks order identity, order and settlement times, order type, direction, residual size, individual trade identities, starting inventory, fees and the resulting fresh account position. Unknown statuses remain unresolved. It checks for a matching open order again immediately before a cancellation. Missing IDs, truncated histories, delayed fills and mismatches can leave a durable block, even when a crash occurred before dispatch. If unresolved, freeze entries, verify the owner account directly and investigate. Never guess settlement or automatically replace an uncertain order.

Run `python3 -B -m unittest discover -s tests -p test_gateway.py -v` from this directory for offline checks. Before any later integration, record evidence from actual authorized testnet opens, partials, reductions, rejects, disconnects and restarts, and independently reconcile orders, positions and balances. The simplified gateway has no continuous account watchdog, unattended liquidation protection, mainnet signing path or automatic production promotion.

## Single-signal controller

`core/rehearsal.py` is an optional, supervised caller of the gateway. It is omitted from the paper service. No signed exchange behavior has been verified. The controller can issue **one testnet entry**, follow up on outstanding orders and send risk-reducing exits. It has no CLI, scheduler or production order route.

Use it only with separate authorization for the dedicated owner, instrument, paper trial, direction, model version, opening deadline, cancellations and protective exits. The calling operator is responsible for capturing that authorization. The code checks explicit consent strings and approved fields. It cannot authenticate a human decision.

1. Verify the paper ledger first. Use a dedicated testnet owner, the Keychain agent described above and a private, separate journal path. Start with a flat account. Reserve that account and journal for this one rehearsal. Preserve both across restarts. Do not mix direct gateway actions or other writers with the controller.
2. Construct `rehearsal.Approval(owner, started, model, coin, side, valid_until_ms)` using the lowercase testnet owner address, the paper trial's `started` epoch millisecond timestamp, the full 16-character model instance ID from `version` in the paper status, `BTC` or `ETH`, `long` or `short`, and a deadline within 30 seconds of dispatch. The operator must approve those exact values. A dashboard label or holdout result cannot grant permission.
3. The programmatic call is `rehearsal.step(permit, paper_db, testnet_db, consent=..., gateway_consent=..., flatten=False)`. Only supply the two consent values defined by the respective modules after the matching explicit approvals. The paper path must point to the trusted `paper.sqlite3` file. The testnet path must be a separate journal. Every call can interact with the exchange. Reuse the original approval, including its original deadline, even for recovery. The deadline limits new exposure. Cancellation and protective exit authority must cover the whole rehearsal.
4. Supervise the position continuously. Poll with the same approval while active. Request `flatten=True` to latch a stop and attempt to close. A `STOP_TESTNET` marker also latches on observation. Confirm a flat account and no open orders directly on testnet before ending supervision. Stop calls alone cannot close a position. Keep the exchange UI available if the controller, Mac or network is unavailable.

### Journal recovery and duplicate prevention

Each supervised approval is bound to the resolved paper source, order journal and dedicated owner. The controller stores a separate per-owner SQLite index in `~/Library/Application Support/AtlasPaper/testnet-guards/` and an owner registration receipt in `testnet-registrations/` beside that directory. These are created only for controller use. They hold local integrity and activity information. A new approval for the same owner cannot open a position while the previous entry awaits a flat observation. The same approval cannot be reused with a fresh path.

The controller checks the recorded digest of the approval, balances, stops, intents and events before connecting and before changing the journal. It commits each journal change with its new index digest using a [SQLite transaction across attached databases](https://www.sqlite.org/lang_attach.html). The controller requires local files with SQLite DELETE journal mode and full synchronous writes. Keep any SQLite recovery files in place following an interruption. Loss observations and their mandatory stops commit together.

If the journal, index or registration conflicts, **check positions and orders directly on the exchange immediately**. The controller can refuse to connect, including for a reduction, when it cannot identify its own inventory. Preserve all files and investigate the mismatch. A restored historical copy can be internally valid while omitting an attempted trade. The record is specific to one host and local user. Deletion of all evidence, a coordinated rollback or an external writer can defeat these checks. They cannot authenticate the exchange or prevent a separate wallet from trading.

### Limits across approvals

The supervised controller now counts openings across **every bound journal for the same owner on this Mac**. It applies these checks in the same database transaction that saves the opening intent. A crash after the reservation consumes a slot, even if the venue never received the order. Reopening the same approval reuses the recorded intent.

- Three opening attempts are allowed within 24 hours. A previous attempt expires only when a full day has passed on both the local and account clocks. A clock moving backward blocks entry.
- A balance at least $2 below the highest recorded opening equity still in that window blocks the next entry. This compares sampled equity. It cannot distinguish P&L from transfers and can miss losses between observations.
- The guard checks the sequence of opening records, their links to the owner index and the corresponding local receipt. If that history is missing or inconsistent, new openings fail. A reduction can still proceed with an intact order journal and matching session index. A corrupted or replaced session index can prevent all controller operations.
- When an opening originates in `supervisor.supervise`, seeing a flat position is only one part of closing the session. The host must also save a successful reconciliation against that exact journal version. An incomplete history, failed write or unexplained balance keeps new controller entries blocked for this owner. A later journal event invalidates the saved clearance. Resume the original supervised session with its original authorization to recheck it. Unresolved conflicts require direct venue review.

The low-level `Gateway` checks a single journal. A manual `rehearsal.step` opening uses the shared budget but has no automatic closing audit. Do not mix these interfaces, move between hosts, delete history or use a different directory to try to recover access. Older indexes without a complete owner budget cannot establish eligibility for a new entry.

Once a later opening has been committed for that owner, earlier opening journals are read-only. Use `core/execution_audit.py --check-guard` to inspect them. The controller checks this before connecting and inside every protected write. Reopening an old session could otherwise mix the next session’s fills into the first closing interval.

### Limits and outcomes

- The latest paper checkpoint must have a matching, filled primary signal, no outstanding risk veto, fresh hourly funding accounting and a successful observation within 90 seconds. The controller reads the paper database in read-only mode. For the installed primary paper ledger it also requires a current recovery copy and matching checkpoint receipt. The paper emergency marker beside the ledger is checked even before the paper worker records its stop. The signal is checked again after preflight and after the order intent commits. A change can still occur between the last read and execution.
- Opening size targets at most $18 with a pricing buffer. Estimated opening exposure cannot exceed the least of $20, 5% of testnet equity, and the paper model's target fraction of testnet equity. A limit price more than 2% from either the paper mark or the testnet mark blocks entry. The gateway's separate caps still apply. The testnet account may have a different price, fee tier and fill quality.
- A sampled $1 drop from initial equity, a $1.50 drop from the highest observed equity, excessive observed exposure, an operator stop, the 15-minute holding limit or a paper veto latches the exit. A new model, stale paper view or unavailable paper database also vetoes a held signal. Stops persist through restart. These are sampled controls, so losses can exceed the thresholds. A single step has no independent timer while the caller is absent. A requested exit is saved to the bound journal before the connection is opened, including when the exchange is unreachable.
- A change in flat cash during preflight vetoes entry. While holding, an unsupported mode or a failed mode read latches a protective exit. Reduce-only dispatch remains available without the mode endpoint. Review any actual mode change directly on the exchange.
- `holding` means the controller reconciled its position and made no new order. `flat` means no controller position remained at that poll. A gateway result such as `filled` may describe an entry or reduction. Inspect the reference, quantity and position. A partial entry is never topped up. Further polls may reduce a residual in bounded chunks after a stop. A rejected entry is final.
- After an interruption, the next call records a stop for an unconfirmed intent before reconciling it. It attempts cancellation of a confirmed open IOC. If a fill appears, it reduces the verified residual. If the outcome is uncertain, it blocks dispatch until resolved. An unexplained position, unrelated orders or an unavailable account requires direct exchange review. Never create a replacement journal to work around a blocked entry or unresolved intent.

The offline test command is `python3 -B -m unittest tests.test_rehearsal -v`. Tests use temporary paper and gateway databases and a fake exchange. No Keychain access is needed.

## Bounded supervised polling

The optional `supervisor.supervise` function drives the single-entry state machine in the foreground. The module has no CLI, login agent, automatic launch, or mainnet route. It is excluded from the running service. It may send signed testnet actions when explicitly called with authorization and valid Keychain credentials. No signed order was authorized or attempted during development.

The operator must authorize the exact owner, model, session, side and deadline, plus polling, cancellation and protective reduction. The function takes the original approval, trusted paper path and dedicated testnet journal path, with three separate keyword acknowledgements named `consent`, `controller_consent` and `gateway_consent`. Their expected values are defined by the supervisor, rehearsal controller and gateway respectively. These values document intent. They do not authenticate the operator or grant rights.

- It normally waits five seconds between checks. The [holding checks](#holding-and-exit-checks) can shorten this wait. Request latency adds to the interval. The 15-minute holding limit is measured from the durable order intent and persists on restart. A separate in-process timer bounds normal polling.
- A lost acknowledgement or an unexpectedly open IOC latches an exit. If the transport fails after an entry intent, the controller records a stop, reconnects with backoff and reconciles before permitting any reduction. Uncertain inventory never triggers a replacement entry. The gateway checks the stop again after the intent commit.
- Restarting the supervisor while an entry still awaits a flat observation also latches an exit, even when the previous order was fully confirmed. This covers a process that disappeared between position checks. A direct single-step call on a healthy, confirmed position can still return `holding`. The foreground supervisor needs to be relaunched with the original authorization after a process exit.
- Recovery uses a two-minute budget per invocation and caps reduce-only requests at six for the journal. Calls already in flight may outlast the time budget. A failed connection before the session is bound, missing journal, failure to save a stop, unknown order, inconsistent position or exhausted limit can require direct intervention.
- Only `flat_confirmed=True` reports a flat exchange observation at the last poll. A result of `review_required` leaves the last inventory unresolved. Check the testnet UI immediately. A keyboard interruption attempts to latch a local stop before propagating. A process kill cannot guarantee an exit. On restart reuse the original approval and journal. Keep monitoring the exchange until the inventory and open orders are reconciled.

## Lost replies and late fills

Atlas records the venue order ID and creation time from the first validated [order status](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) before requesting fills or balances. These observations survive failed reads, an unknown client ID on a later poll and a process restart. A different order ID or creation time, a backward status timestamp or an increase in remaining size leaves the intent unresolved. Atlas requires a consistent fresh status before cancellation. A terminal record must agree with the latest accepted observation.

After receiving individually validated fills, Atlas stores the sequence in `fills_seen` events before reading orders or balances again. A later page can supply more consistent fills. A shorter matching page cannot erase the recorded trades. A conflicting replacement creates a durable `fill_conflict` and prevents automatic settlement of that reference even if the original values reappear. The offline report lists affected references in `fill_conflicts`. Check the position and trade history directly on the venue. Unverified inventory may remain open. Older filled journals that lack this evidence cannot pass the updated offline audit. Preserve them intact for independent review.

The controller records the account equity used to verify settlement. If it breaches the loss limit, the equity sample and stop commit together before the intent becomes terminal. A price rebound by the next regular poll cannot erase that stop.

At the sixth exit request the supervisor can still reconcile and request cancellation of a confirmed open order. It can wait for a late fill within the recovery deadline. It cannot send a seventh reduction. A confirmed cancellation with inventory remaining requires direct review. Only a verified flat account with no unresolved order can be reported as flat.

## Closing balance reconciliation

The supervised poll reports position status and accounting separately. After a flat observation, the supervisor checks the owner's orders, individual fills, funding payments and other ledger changes. Authorize these reads as part of any rehearsal. The first flat equity sample and the closing sample define the interval using exchange time. The supervisor saves the history needed for offline replay in the dedicated journal. A direct `Gateway` or `rehearsal.step` call does not perform this closing audit.

| Observation | Meaning |
| --- | --- |
| `flat_confirmed=False` | Inventory or order uncertainty remains. Inspect the venue immediately. |
| `flat_confirmed=True` and `accounting.state=review_required` | The last position check was flat. The financial record still requires investigation. |
| `accounting.state=reconciled` and `round_trip=True` | A filled entry and its reductions reconcile to the recorded flat balance. |
| `accounting.state=reconciled` and `round_trip=False` | No executed round trip. This can occur after a cancellation or rejection. |

The audit independently sums sales proceeds less purchase costs across the flat-to-flat interval. This must equal gross realized P&L. It subtracts actual USDC fees once and adds signed cash from the [user's funding records](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals). The resulting net must exactly equal closing equity less opening equity. A nonzero `unexplained` residual requires review. Deposits, transfers and other non-funding updates disqualify the run even when they offset. The journal records their count without saving transfer counterparties.

Atlas checks [hourly funding](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding) against instrument, signed size, rate direction and the recorded inventory entering the hour. The audit requires a payment timestamp in the first minute of the hour and unambiguous fill ordering. This timing window is a conservative local rule. The amount comes from the account history. This check cannot independently verify the settlement oracle. Delayed data and rounding differences can trigger review.

For one small rehearsal, Atlas treats a time-range response of 500 or more rows, a history of 2,000 orders or a window longer than 499 hours as potentially incomplete. See the [API pagination and history limits](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint). A later authorized poll of the same journal may supply missing rows after a timeout. It cannot clear an observed transfer, conflicting history or an incompatible mode by omitting the earlier evidence. A failed or interrupted latest audit cannot borrow an earlier success. A read failure after a flat check never requests a replacement trade. The calls are separate snapshots and can miss external activity. Continue to reserve the dedicated account throughout review.

## Offline audit and transport verification

For a dedicated rehearsal created by this release, `execution_audit.replay(path)` opens the SQLite journal read-only. It checks the owner, approval binding, sampled equity peaks, preflight size and price limits, stop sequence, order IDs, fills and exact-decimal position transitions. The top-level fields report turnover, fees, gross closed P&L, realized cash after fees, and midpoint execution cost. That execution cost is already reflected in trade prices. Never deduct it twice. The top-level `other_equity_change` includes any funding. Only `accounting.funding` attributes payments to funding records. Historical observations cannot establish current account state.

Run this local report on the journal of a separately authorized rehearsal. It performs no Keychain lookup, network request or order action.

```sh
python3 -B core/execution_audit.py /path/to/dedicated-rehearsal.sqlite3
python3 -B core/execution_audit.py --check-guard /path/to/dedicated-rehearsal.sqlite3
```

The first command replays only the selected file. Use the second on the original host to verify its binding to the current owner index and inspect whether a flat observation is still outstanding. The supervisor requires this stronger check for its accounting report. The audit commands perform no writes. Neither can establish the current exchange position.

Exit code 0 requires a reconciled recorded round trip. Code 1 means the proof is incomplete, the account needs review or no round trip occurred. Code 2 indicates an invalid input or a failed journal replay. No exit code grants trading permission. Preserve the original journal, which contains sensitive account activity. The report cannot authenticate the exchange origin of editable local records.

The audit requires the journal identity, owner budget, venue observations and full fill metadata in this release. Do not rewrite an older journal to make it pass. Preserve its original records for independent reconciliation.

The report shows the owner's opening sequence number and how many previous attempts counted toward the cap. With `--check-guard`, `host_guard.closing_audit_committed` reports whether a supervised opening has a matching closing audit saved on this host. A false value keeps the exit code nonzero even if the financial calculation reproduces. A null value means that the session has no supervisor-originated opening. An offline copy alone cannot prove the completeness of the owner index.

The [official information endpoint](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) describes order status and unaggregated fills. The [exchange endpoint](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/exchange-endpoint) describes immediate-or-cancel orders and client IDs. The integration tests exercise the pinned SDK's actual serializer and information methods while replacing signing and network transport. They cover a partial entry, a reduce-only exit, delayed fills after a lost response, restart and cancellation. They do not prove venue acceptance or latency. Environments without the optional SDK skip these integration tests.

Run the offline execution tests with the optional SDK installed in the separate environment.

```sh
python3 -B -m unittest tests.test_gateway tests.test_rehearsal tests.test_reconciliation tests.test_supervisor tests.test_settlement tests.test_transport tests.test_sdk_roundtrip tests.test_execution_guard tests.test_supervised_interruptions
python3 -B -m unittest tests.test_order_identity tests.test_owner_limits tests.test_execution_limits
```

## Abrupt process exits

Run `python3 -B core/execution_drill.py` to repeat the [six saved cases](../evidence/execution-drill.json). Each uses a disposable child process, a simulated clock, an independent simulated exchange record and a fresh local order journal. The process terminates without running cleanup handlers. The parent restarts the supervisor with the same approval, checks the local index and audits the result. For settled cases it restarts a second time and checks that order counts and cash remain unchanged.

| Interruption | Result after restart | Total simulated orders |
| --- | --- | ---: |
| Intent committed, exchange has no record | Review required. The entry stays pending and blocks resubmission. | 0 |
| Filled entry before its acknowledgement | Confirmed flat and reconciled | 2 |
| Entry settlement transaction in progress | Confirmed flat and reconciled | 2 |
| Confirmed position between polls | Confirmed flat and reconciled | 2 |
| Partial exit before its acknowledgement | Confirmed flat after reducing only the remaining amount | 3 |
| Final exit before its acknowledgement | Confirmed flat without a second reduction | 2 |

There were no repeated openings. This exercise tests local process failure. It cannot establish behavior during actual venue outages, machine power failure or a signed exchange session. No API keys, wallet, network or paper hours are involved.
