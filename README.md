# Atlas · Hyperliquid paper trading

Atlas is running a **paper-only** BTC and ETH perpetuals trial on this Mac. The first paper observation was **20 December 2026 at 17:46 UTC**. Each model has its own $10,000 simulated account. The deployed worker cannot sign an order. It has no wallet, exchange account, capital allocation or mainnet order endpoint.

[Open the local dashboard](http://127.0.0.1:8779/) · [Open the saved snapshot](Snapshot.html) · [Read the evaluation](RESULTS.md) · [Forward protocol](FORWARD.md) · [HYPE funding study](HEDGE.md)

**The current strategy failed its release checks.** Both corrected BTC/ETH simulations trailed the moving-average benchmark and hit the drawdown stop under doubled costs. The paper run is an experiment. The benchmark and the candidates are unapproved for real funds.

### Can the hedge trade in legal sizes?

The [cost and inventory replay](HedgeCosts.html) explains two ETH increases below the forecast entry threshold and three modeled spot sales below the order minimum. The HYPE paper observer now checks both emergency markers, requires every increase to pass the entry checks and prevents undersized spot sales. The [study](HEDGE_COST.md) also measures the impact of withholding a fee in the purchased token. That fee assumption remains a separate simulation.

### Can a stop survive a disconnect?

The [exit replay](Hold.html) follows a simulated BTC position through a quote timeout, a lost supervisor, a partial fill and other incidents. All 13 simulations ended flat. One funding record still needed review. The [controller guide](TESTNET.md#holding-and-exit-checks) explains when Atlas can hold, when it attempts a reduction and what the records can establish.

### Does waiting for a passive fill reduce costs?

The [execution replay](Queue.html) compares immediate crossing with three ways to estimate passive fills using public BTC and ETH quotes and trades. Waiting saved an estimated 0.309 basis points on 184 matched completions but missed six orders that could have completed immediately. The [study](QUEUE.md) explains the missed fills, fees and independent quote comparison. The operating accounts keep their existing execution rules.

### Did the model identify dangerous shorts?

The [weekly replay](Squeeze.html) shows why none of the 52 proposed baskets qualified. The fourth contract fell short of the minimum turnover in every week. The [research note](SQUEEZE.md) separates the empty trading test from a later check of 408 forecasts, where the rolling rally rate was more accurate than the model. No account adopted this candidate.

### Exit liquidity between paper observations

The [live quote monitor](http://127.0.0.1:8783/) follows the primary account’s exposure between minute checks. It uses a separate read-only WebSocket service on this Mac. In the [recorded drill](Quotes.html), 68 of 677 observations lacked enough displayed size to close both positions at the best prices. The [exit replay](Delay.html) compares two order limits across three delays. The [study and operator guide](QUOTES.md) covers the two interruptions, costs and remaining exposure.

### Does a Bitcoin hedge improve the short basket?

The [interactive comparison](Factor.html) follows the same target shorts with and without a rolling Bitcoin hedge. Pick a week to inspect votes, targets and profit by leg. **Execution** shows why the spread on kBONK blocked all 384 entry checks. The [study notes](FACTOR.md) explain how lower drawdown came at the expense of returns, why statistical inference was withheld and why the strategy stays outside the running accounts.

### Hourly market forecasts

The [intraday observer](FLOW.md) compares two models with identical trading rules. One adds book imbalance, open interest, turnover, mark to oracle spread, funding and liquidations to the price inputs. It runs separately on the existing BTC and ETH archive. The 72-hour learning period began at 00:00 UTC on 21 December 2026. The 90-day evaluation begins on 24 December. The observer only writes research records.

On the installed Mac, [open the latest report](Open%20intraday%20study.command). The [archived opening](Flow.html) and [ten starting balances](evidence/flow-opening.json) reproduce the first boundary offline. The [first training example](FLOW.md#first-training-example) links the inputs to two subsequent market moves.

### Can a complete basket trade?

The [order replay](Execution.html) fixes prices on one public observation and simulates fills on the next. Checking every leg before entry avoided 68 incomplete baskets in 350 trials at displayed depth. Ten baskets still filled only partly when later depth fell to 10%. The [execution study](EXECUTION.md) follows the residual quantities through each attempted buyback. It used no account or exchange orders.

### When most markets fall

The [weekly replay](Breadth.html) compares a short basket against nine alternatives on eight reserved markets. The strategy earned 9.29% after costs in simulation. Equal weights earned 11.30% with a higher Sharpe ratio. The [study](BREADTH.md) explains the funding discrepancies and why only 69 of 150 order book checks passed for a full basket. This rule remains outside the paper accounts.

### Comparing the ten paper accounts

The [matched review](FORWARD.md#audit) began on 21 December 2026 at 00:00 UTC. The dashboard shows the baseline first. After the first completed day, choose **Returns** or **Costs** to compare the same dates. **Lower bounds** appears at the final 90-day review. A second calculation checks each closing balance from inventory, fills and funding and tests the registered statistics. The service withholds results when it cannot verify the evidence. A forecast outage disqualifies the affected model even if its fallback stayed flat.

### Can an emergency stop prevent dispatch?

The separate [testnet controller](TESTNET.md#final-dispatch-and-recovery) rechecks the exact request, deadline and emergency controls after the SDK prepares an order. It discards account snapshots older than an already accepted balance, even after restart. The [interactive review](Dispatch.html) opens on the one unresolved case among 14 simulations. The controller kept the original order pending and blocked a replacement. The paper worker has no connection to this order path.

### Testnet margin controls

The [testnet controller](TESTNET.md#margin-and-execution-checks) requires 1× cross margin on the dedicated asset and checks exposure against the venue mark as well as the book. At settlement and each holding check, missing or inconsistent margin data triggers a persistent stop. Verified reductions do not depend on the opening margin request. The [ten simulated incidents](evidence/margin-drill.json) include two crashes and one unresolved fractional lot. No exchange account was accessed.

### Automatic recovery of a testnet controller

The [process monitor](TESTNET.md#process-monitor) can recover one interrupted testnet worker with an exit-only worker. It requires separate explicit authorization and stays outside the installed paper services. In [ten isolated simulations](evidence/watched-recovery.json) it never repeated an opening. The recovery process closed the verified residual after a partial exit. A second process failure required a separate check. When the exchange could not confirm an order, the controller preserved the uncertainty and refused replacement.

### Learning the weekly allocation

The [weekly replay](Mix.html) compares a learned mix of four strategies with eleven benchmarks. The model lost $40.82 per simulated $10,000 under the base assumptions. Only 12 of 78 weeks passed the volume filter. The [study](MIX.md) explains why two historical funding conflicts disqualified both evaluation periods and how the 16 sensitivity cases affected the result. This research has no access to the paper workers.

### Testnet order book replay

The [interactive replay](Testnet.html) shows why the best bid alone overstated available liquidity in one ETH sample. It covers 24 comparisons with public testnet quotes, eight paper vetoes and two later checks at unchanged prices and sizes. The [study](TESTNET.md#public-quote-study) explains the new entry deadline and the limits of these data. The optional controller stays separate from paper trading.

### Decision replay

The **Decision replay** panel explains how each weighted signal contributed to the primary BTC/ETH position targets. Choose **Accounts** to see how many contract checks led to logged decisions, risk interventions and orders in each of the ten simulated accounts. The timestamp is the last observation actually checked. An earlier replay can trail the current market display.

Run `python3 decision_audit.py` from the installed source to audit the latest consistent ledger copy. The separate command `python3 decision_snapshot.py` reproduces the [saved replay](DECISIONS.md) without a network connection or running service. The latter uses the public bars and paper records bundled in this folder.

### Position P&L

Open **Net by position** under Market signals for the primary BTC/ETH paper account. The Open and Closed tabs follow each position from its first fill until the quantity returns to zero. The table shows up to 20 recent closures. The totals include all positions. Price P&L uses reference prices for all entries and reductions and the latest mark for open inventory. Funding adds to or subtracts from this result. Fees and slippage are deducted once. Open trades exclude future exit costs. Rounding can cause a one-cent difference.

The dashboard flags outstanding funding as pending and labels totals provisional. It credits a late payment to the position held at the scheduled hour, even if that position has since closed. A failed reconciliation hides the breakdown. From the installed source directory, run `python3 position_report.py` to verify the ledger, replay executions and print all open and closed positions from the same read-only snapshot. The separate HYPE accounts and shadow strategies are excluded.

### Separate hedged study

The same dashboard also shows three HYPE spot and perpetual simulations in an independent section. The forecast earned 2.33% on the historical test and trailed a continuous hedge at 2.37%. The paper observer is separate from the registered ten-account comparison and records no progress toward its gates. See [the HYPE study and controls](HEDGE.md) for costs, leg risk, current book measurements and service commands.

### Funding across seven markets

The [interactive carry replay](Carry.html) compares forecast, continuous and trailing hedges under base and double costs. The four new markets lost $129.87 on $40,000, with one account held in cash for missing spot history. The three previously studied underlyings earned $109.77 on $30,000 over eight completed hedges. Neither group passed validation. The [study notes](CARRY.md) explain the distinction between the two groups, the order-book checks and an exploratory holding-time rule that stayed in cash on the new markets. No worker changed strategies.

The [six-market forward test](CARRY_FORWARD.md) published its first forecasts on 21 December 2026. Adjusting for likely early exits removed ETH from consideration and kept BTC eligible. The dashboard reports forecast and book coverage. The 180-day research calendar adds no paper hours.

### Weekly relative value study

Use the [interactive historical replay](Basket.html) to inspect weekly forecasts across eight additional markets. Select a benchmark, switch between return and drawdown, and use the weekly slider to compare model scores with subsequent returns. The [study notes](BASKET.md) describe the sample, assumptions and validation results. This research runs offline and has no effect on the operating accounts.

### Weekly trend study

The [trend replay](Trend.html) compares the strategy selected from 16 alternatives with ten benchmarks across eight reserved markets. Inspect the 104 weekly decisions, position sizes, funding and costs. Switch to the development sample to see how well the initial results transferred. The [evaluation](TREND.md) describes the decision, uncertainty and execution limitations. Only the instruments were held out. Both groups share dates and the BTC liquidity check.

### Earlier funding-spread test

The seven-day funding spread led the later trend comparison. On [39 earlier weeks](Spread.html) it lost **7.33%** and hit the drawdown halt. The replay opens at the largest weekly loss. Inspect the trade direction, profit and funding for each market or compare double costs and later entry. The [study notes](SPREAD.md) explain why the reversed signal also lacks reliable evidence.

### Position loss study

The [position loss replay](LegRisk.html) compares closing a weekly spread after a $50 loss on one position with keeping the original targets or halving them. Select a loss to see its trigger, actual exit and other positions closed at the same time. See the [registered test and limitations](LEG_RISK.md). The additional stop is research only.

### Signal reliability

The [confidence study](CONFIDENCE.md) compares predicted and observed chances of a profitable 24-hour trade. The probability filter lost 5.20% on BTC/ETH and 0.85% on SOL/XRP. It is excluded from trading. The installed dashboard tracks a separate 90-day observation schedule beginning on 21 December at 04:00 UTC. The observer reads the paper ledger and writes only research files.

## Operator controls

To request an emergency stop across **all 13 paper accounts**, open **Halt paper trading.command** on the host Mac or run `python3 emergency.py halt` from the original Atlas source folder. The command writes separate stop markers before waiting for either ledger. Each worker checks its marker again after collecting quotes. The shortcut then runs `python3 emergency.py wait`. It checks for flat accounts every ten seconds for up to two minutes. A full replay that has started can take longer. The dashboard is read-only.

**Keep both workers running until the exit is verified.** A successful request can still leave inventory open. Stale quotes, outages and thin books can delay reductions. The hedge experiment has no resume command. None of these controls connect to an external account.

Use these read-only checks after the next observation.

```sh
python3 emergency.py status
python3 emergency.py verify
```

`status` lists each position and counts both legs of a hedge separately. Use `verify` for a single full replay or `wait` for automatic polling. Both commands are read-only and require the same proof before returning `verified_stopped_and_flat` as true. Every account needs a fresh, settled observation after the stop, no outstanding exposure or pending instructions, both stop markers and both ledger stops. A nonzero exit means the stop remains unconfirmed. Inspect any reported error, missing copy or open leg and repeat verification.

The [shutdown verification guide](STOP.md) explains how Atlas checks observations written during the replay. If a worker records a new stopped observation, Atlas checks the earlier history again and validates every new row against the recovery copy. A pending hedge, an order, a release, an error or an unmatched update prevents confirmation.

If the combined command is unavailable, issue `python3 atlas.py halt` and `python3 pair_forward.py halt` separately from the registered source. Check both results. A primary halt can also trigger the hedge worker's risk veto.

| Command | Effect |
| --- | --- |
| `python3 atlas.py resume` | Releases only a BTC/ETH operator halt after all ten accounts have exited and passed the checks below. The next forecast governs re-entry. HYPE remains halted. |
| `python3 service.py show` | Displays this user's macOS LaunchAgent and process state. |
| `python3 service.py restart` | Restarts the paper worker against its existing ledger. |
| `python3 service.py stop` | Unloads the worker until login or manual start. It does not close simulated positions. |
| `python3 service.py disable` | Stops the worker and disables automatic start. Keeps the data and agent definition. |
| `python3 service.py start` | Re-enables and starts the installed worker after a stop. |
| `python3 atlas.py matched` | Shows the registered calendar and verified comparison of the same days for the eight policies and two controls. |
| `python3 matched_review.py` | Independently replays the installed paper trial on a read-only snapshot. Before the start it checks the source data and decision history. Afterward it checks the daily score and each reached checkpoint. |
| `python3 matched_drill.py` | Simulates a UTC rollover and one matched day in temporary storage. Use `--days 90` for the full offline rehearsal. |
| `python3 atlas.py review` | Compares simultaneous paper accounts, including realized fees and funding. |
| `python3 paper_audit.py` | Independently checks the running BTC/ETH ledger against stored decisions, market depth and hourly inventory. Opens the installed database read-only. |
| `python3 margin_drill.py` | Reproduce ten simulated margin and lot-size checks, including two process restarts. |
| `python3 quote_study.py` | Verify the 96 public testnet books, recorded paper inputs and quote comparisons offline. Use `python3 quote_page.py` to rebuild the interactive viewer. |
| `python3 atlas.py uptime` | Run both replays on a temporary copy. Report the primary account’s verified milliseconds, excluded intervals by cause, trailing coverage and current eligibility. |
| `python3 atlas.py milestone` | After the first pass, replay the original 720-hour assessment against the corresponding part of the installed ledger. A missing or invalid assessment fails this check. |
| `python3 milestone_drill.py` | Exercise the milestone with 30 days of synthetic updates, concurrent observation and an independent stop in a disposable trial. Allow several minutes. |
| `python3 continuity.py status` | Compare each installed recovery copy with its source. Shows the latest saved row and any backlog. |
| `python3 continuity.py drill` | Restore the installed copies into temporary databases and verify event history and accounting. Leaves both trials intact. |
| `python3 recovery_replay.py` | Rebuild and recheck both saved recovery histories offline, including the funding boundary and service reload. |
| `python3 uptime_replay.py` | Reproduce the [3.17-hour operating check](evidence/operating-audit.json) entirely in memory from the bundled records. |
| `python3 emergency_drill.py` | Reproduce the 13-account shutdown on disposable copies of the bundled histories. Uses synthetic exit quotes and never contacts the installed workers. |
| `python3 stop_stress.py` | Simulate 30 days of observations, close all 21 legs and record another observation during verification. Uses temporary local databases. Allow several minutes. |
| `python3 execution_drill.py` | Interrupt six disposable controller processes and verify restart behavior with a simulated exchange. No credentials or network access required. |
| `python3 watch_drill.py` | Exercise ten monitored testnet scenarios offline, including a frozen process and interrupted exits. The parent checks the worker’s result against the journal and host index. |
| `python3 confidence_forward.py` | Verify prospective probability estimates and their 24-hour outcomes from recorded market observations on the installed Mac. |
| `python3 carry_service.py check` | Compare the public-data observer with its registered schedule and source files. |
| `python3 -B touch_service.py check` | Check recent public quote pairs and whether the primary paper account is available. |
| `python3 -B touch_service.py verify` | Verify the installed observer, schedule and retained archive. |
| `python3 carry_forward.py verify` | Replay saved funding forecasts, check publication times and recompute the available reviews on the installed Mac. |
| `python3 paper_snapshot.py` | Verifies the saved initial records for both studies entirely in memory. Works in the extracted package. |
| `python3 forward.py` | Reconciles closed trade results, delayed funding and paired daily returns. Confidence intervals require 30 well-observed full UTC days. |
| `python3 atlas.py discovery` | Shows the weekly search, all fold scores, selected spec, stress case and validation controls. |
| `python3 atlas.py export` | Regenerates Snapshot.html from the current local state. |

Use the installed Homebrew Python 3.14 for the commands. The running service and dashboard require this Mac to be awake, connected and logged in. The login agent restarts after exit. It does not change sleep settings or start a cloud service. The dashboard binds to IPv4 loopback only. It is read-only and accessible to local processes. No port should be exposed publicly.

### Recovery and audit

The source copy in this directory and the running copy are separate. The service reads its private copy under `~/Library/Application Support/AtlasPaper/app`. The agent is `~/Library/LaunchAgents/local.atlas.hyperliquid.paper.plist`. Its definition names the interpreter used for installation. The source directory is registered during installation, allowing its CLI to operate the same account. A moved or extracted folder can point at a different local paper account. Use the original installation for controls.

- `~/Library/Application Support/AtlasPaper/state/paper.sqlite3` is the live paper ledger. The SQLite write-ahead log may contain recent commits. Use the SQLite backup API to make a consistent copy. The earlier bootstrap files under the workspace work directory are inactive.
- Each successful cycle atomically commits fills, cancellations, funding, risk state, model identifiers, market observations and coverage. A process lock limits paper execution to one writer. The database transaction reads the stop after network collection. Hash links and checkpoint digests detect inconsistent edits. They cannot protect against an attacker rewriting the full history.
- `verify` checks continuity, recalculates every paper account’s balances and equity from the recorded fills and funding, and compares the equity and coverage index with the recorded marks. A failed verification prevents startup. Preserve the suspect files. Reconcile the latest verified backup and any later observations before resuming. The service does not silently revert to an earlier account.
- A background thread after the first successful cycle of each UTC day writes a verified rolling backup called `daily.sqlite3` and a `daily-performance.json` summary. Inspect `stdout.log` and `stderr.log` beside it for startup problems. In-cycle errors and recovery events appear in the ledger. Automatic retry uses bounded backoff. A clock reversal or non-finite quote cannot create a new fill.

### How the 30-day check works

The primary BTC/ETH trial needs **720 verified hours**, at least **99% coverage in the most recent 30 days**, a fresh observation and clear risk controls. A daily backup runs the accounting and execution checks independently. Atlas also schedules a replay when enough hours could qualify and retries failed execution checks hourly. A failed audit prevents a pass.

An interval earns time only when its two observations are healthy, no more than 180 seconds apart and credited by the original worker. A healthy decision to stay flat counts. A long gap, operator halt, loss stop, forecast or feed failure, or outstanding funding payment removes the affected interval. A first good quote after a disruption establishes a new starting point. Coverage at the trailing boundary counts only the milliseconds inside the window.

The dashboard separates the latest verified hours from an estimate since that audit. An incident freezes the estimate until another replay. In `atlas.py uptime`, divide `credited_ms` by 3,600,000 for the verified hours. The original worker counter, `worker_ms`, is an upper bound. The decision uses the stricter replay. The common start of the ten-account research comparison is independent of this operating check.

The first successful assessment creates `paper-720h.json` beside the database. Keep both files. Its saved checkpoint identifies the end of the original assessment, so `atlas.py milestone` can recheck it after more trades. This checks the ledger, execution and time calculation. It does not independently reproduce every research panel in the saved report. A subsequent outage can close the current dashboard gate without changing the original receipt. Neither the receipt nor the dashboard permits real trading.

### Recovery copies and emergency stops

The installed workers use separate SQLite files in `~/Library/Application Support/AtlasPaper/recovery`. Following a commit, each worker copies new records and the matching state to its recovery database in one transaction. The BTC/ETH copy includes the equity and coverage index. The HYPE worker copies intermediate spot fills before requesting its delayed hedge quote. Both verify the stored history again before the next poll. The dashboard shows the source and copy record numbers, timestamp and latest hash prefix. A pending copy may be transient while a transaction finishes.

The two databases are separate on the **same disk**. Losing the Mac or its storage could destroy both. Source and replica commits are separate transactions, so abrupt failure can leave the last records unreplicated. The next poll retries from the last shared record. The dashboard checks recent records and continuity anchors. A full drill reads and replays the entire copied history. Keep an independent off-device backup before relying on a long trial. No data has been sent to a backup service.

- Installed services refuse to create a missing active database on startup. They compare the current ledger with a separate saved record ID and hash. A conflicting or rolled-back history blocks the normal poll. Keep both sets of files and investigate which records are missing. Never substitute a stale copy while the worker is running.
- If a recovery file becomes inaccessible and the last saved anchor and active history can be verified, the worker takes the protective path. It suppresses new entries and attempts reductions using fresh books. This can flatten positions or latch a stop. The outage can disrupt the registered comparison. If no history is trustworthy, the worker cannot infer safe positions.
- Each halt writes an independent `operator-stop` marker and a ledger event. A failed copy is reported even if the local stop was saved. Check both ledgers after a fault. A BTC/ETH release requires all ten accounts to have zero quantities, targets and exit instructions, settled funding and a healthy observation within 180 seconds after the latest stop. An independent replay checks the primary daily loss and persistent drawdown limits. The operator cannot reset a risk halt. Atlas checks the recovery history before release and again before clearing the marker. If the copy or marker update fails, Atlas attempts to re-latch the stop. Confirm the stop after any error.

The [offline emergency rehearsal](evidence/emergency-drill.json) starts with the saved paper histories from 20 December 2026 at 19:04 UTC. All 21 open legs remained open after a simulated thin book partially reduced every position. A second simulated observation closed the remaining quantities. The verifier rejected the first three states and confirmed the fourth after replaying both groups. These invented prices and times provide a control test only. They earn no paper hours and provide no evidence of live execution quality.
- Each daily BTC/ETH backup includes an additional `daily-execution.json` audit beside it. Its hash identifies the matching ledger. If the independent audit disagrees with the standard replay, its error is recorded for investigation. A failed execution audit is not acceptable evidence for deployment.

Use `python3 continuity.py status` followed by `python3 continuity.py drill` on the installed Mac. A drill builds throwaway copies, checks SQLite integrity, replays balances and probes rollback. It neither changes running balances nor installs a restored database. The [recorded restore rehearsal](evidence/recovery-proof.json) can also be reproduced in the offline package.

### Market input archive

Since 20 December 2026 at 21:42 UTC the primary worker has stored both sides of the exact normalized quote it used for each successful cycle. This adds no exchange requests. It writes after the paper transaction and its recovery copy. An archive failure can leave a gap. Trading and protective exits continue while the dashboard reports the issue.

The `book-tape` directory under the primary state directory contains `books.sqlite3` and `receipt.sqlite3`. Keep the pair together. Each row is linked to the paper mark and the preceding book record. The receipt checks enrollment and the latest capture. Coordinated deletion or rollback on the same disk can defeat local checks. This archive contains public market inputs and is separate from the financial recovery databases.

The background observer checks the first three captures and then repeats at six-hour intervals or after a primary model change. `decision-review.json` holds the latest successful review. A newer `decision-review-error.json` takes precedence. A mismatch is a reason to investigate and withhold promotion. The observer has no authority to alter a position, promote a model or award paper hours.

### Independent execution checks

The on-demand and daily execution audit reconstructs each account from cash flows using decimal arithmetic. It walks the recorded side of the order book, checks quantities against [size precision](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size), and requires a decision, matching order, fill or rejection and any residual cancellation. It checks the position held into every funding hour, including payments received after an exit. Fees reduce cash. Execution cost is measured against midpoint and is already reflected in the trade prices.

The audit uses the [perpetual metadata](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals) observed on 20 December 2026, with five size decimals for BTC and four for ETH. It flags settlement quotes dated before the funding hour, even when the worker's general quote-age check accepts them. Investigate missing or ambiguous evidence before relying on reported performance. The audit cannot verify the external origin of stored quotes, actual matching priority or the exact exchange settlement oracle. It runs separately from the registered experiment and cannot submit orders or change its outcome.

## Decision loop

1. Read the [public Hyperliquid perpetuals API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals) and [order books and candles](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint). Validate instruments, timestamps, price and size, bar continuity and hourly settlement coverage.
2. Build a daily forecast from data through 00:00 UTC. Use it from 04:00 UTC, with one closed four-hour candle of separation. The initial launch may join mid-session. Compute scaled trend, relative strength, carry, pullback and learned return signals. The ridge regression uses 180 days of fully matured three-day labels from both markets. A rolling 89-day net reward tilts the expert weights. The selected family has a carry prior.
3. Suppress weak scores, size with recent volatility and round exposures in 2.5% steps. Signal strength is the absolute combined score. It is not a calibrated win probability. The model can abstain entirely. No LLM, external model service or secret is required.
4. Refresh market context and the top of the book about once a minute. Watch spread, top-five depth imbalance, mark/oracle divergence, funding, turnover and sudden changes in open interest and price. The [Hyperliquid Watch hourly summary](https://hyperliquidwatch.com/developers) supplies optional recorded liquidation totals every ten minutes. The worker stores only totals for BTC and ETH. This third-party feed can be incomplete. When unavailable the dashboard shows missing totals and the OI/price stress indicator remains available.
5. Apply portfolio controls independently. Wide spreads, adverse imbalance and thin books inhibit entries. Extreme funding, oracle divergence or a severe liquidation/price shock trigger reduction. Orders consume visible depth within a price collar. The remainder of a partial order expires and is reassessed with a fresh book. Position reversals close first. An incomplete history refresh cannot commit a single market or keep a fresh-book risk exit from being attempted.
6. Charge [base taker costs](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) and [hourly funding](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding). Positive funding debits a long and credits a short. The first observed post-boundary oracle approximates the settlement oracle. After an outage, multiple missed events may share a reconnect price. The ledger records inventory and oracle observation time. Missing rates produce pending obligations and reduce-only behavior. No fills are invented during downtime.

### Paper limits

| Control | Setting |
| --- | --- |
| Starting balance per account | $10,000 simulated |
| Gross exposure | Lower of $4,600 or 0.50× equity, with sizing headroom |
| Per symbol | 25% of equity, model target at most 20% |
| Per order | $2,400 maximum, $12 minimum for new exposures |
| Daily loss | 2% of UTC opening equity, reduce until flat, no new exposure that day |
| Peak-to-trough drawdown | 8% persistent halt, no automatic reset |
| Quote age and entry spread | 30 seconds maximum and 5 basis points |
| Fill collar | 12 basis points from mid, including 1 basis point beyond displayed prices |

Limits bound intended orders. Price gaps, changing marks, missed observations, size rounding and execution costs can carry losses past a threshold. The simulation omits queue priority, network latency after a quote, exchange-specific margin liquidation and exchange outages during a live order. All sizing defaults are research assumptions.

## Research and release

The plain Python worker has no third-party dependencies. Reproduce the saved experiments offline from this directory.

```sh
python3 -m unittest discover -v
python3 paper_snapshot.py
python3 recovery_replay.py
python3 execution_drill.py
python3 margin_drill.py
python3 watch_drill.py
python3 atlas.py research
python3 attribution.py
python3 replication.py
python3 confidence_study.py
python3 blind.py
python3 early_data.py
python3 pair_study.py
python3 pair_stress.py
python3 pair_depth.py
python3 unit_data.py
python3 unit_study.py
python3 unit_depth.py
python3 carry_horizon.py
python3 carry_proof.py
python3 -B carry_first.py
python3 carry_page.py
python3 basket_data.py
python3 basket_study.py
python3 basket_diagnostics.py
python3 funding_concentration.py
python3 funding_transfer.py
python3 basket_page.py
python3 residual_search.py
python3 residual_transfer.py
python3 residual_score.py development
python3 residual_score.py
python3 residual_attribution.py
python3 residual_depth.py
python3 residual_sensitivity.py
python3 residual_page.py
python3 mix_quarantine.py
python3 mix_score.py known
python3 mix_score.py
python3 mix_timing.py
python3 mix_view.py
python3 breadth_view.py check
python3 -B squeeze_data.py
python3 -B squeeze_score.py
python3 -B squeeze_audit.py
python3 -B squeeze_diagnostic.py
python3 -B squeeze_view.py check
python3 -B queue_capture.py
python3 -B queue_score.py
python3 -B queue_match.py
python3 -B queue_view.py check
python3 ioc_view.py
python3 -B touch_proof.py
python3 -B touch_view.py check
python3 -B touch_delay.py
python3 -B touch_cost.py
python3 -B delay_view.py
python3 flow_opening.py
python3 -B first_hour.py
python3 -B touch_hour.py
python3 flow_rehearsal.py
python3 soak.py
```

The soak test uses a temporary synthetic account, discards it, and cannot advance the actual trial. The first research command replays the original, corrected and hourly runs in order. The first result is retained for audit only. Data, parameters, policy and results have integrity checks. The hourly and transfer runs use an explicit one-hour accounting grid. See [RESULTS.md](RESULTS.md) for the interpretation of each.

[The forward comparison](FORWARD.md) has ten paper accounts. Eight evaluated policies run alongside the 20/60 trend and capped long-only controls. Their common scoring clock starts on 21 December at 00:00 UTC. Lifetime results have different start times. The 30-day operating milestone and the additional matched 90-day research screen are tracked separately.

The primary family stays fixed. Its forecast refits each day. Other paper accounts compare the alternative learned priors, a trend control, a trend consensus, a weekly selection and Adaptive breakout. The latter joined after launch with its own uptime clock. The extra historical study and its missing-data amendment are described in [the validation report](RESULTS.md). Every Monday the weekly process ranks 15 family/abstention variants on three prior 60-day periods, then checks the winner over a separate 60-day interval. It requires at least five completed trades, positive base and stressed net returns, no drawdown halt and better Sharpe than all controls. A halted parent or negative parent paper performance after ten closed trades vetoes entry. Failure leaves the discovery account flat. These rolling windows overlap across weeks and are for screening. A new hypothesis requires independent future evidence.

No automatic production promotion is possible. A release requires a fresh successful evaluation, a reconciled 30-day paper record, demonstrated exchange recovery and explicit account and capital authorization.

The [order recovery drill](TESTNET.md#abrupt-process-exits) tested six abrupt process exits. All five cases involving a simulated execution returned to flat and reconciled cash. The case with no exchange evidence stayed blocked for review. A separate local record detects a replaced or rolled-back controller journal. These checks add no authority to the running paper services.

The [supervised testnet limits](TESTNET.md#limits-across-approvals) apply across controller approvals for one owner on this host. Three attempts in a rolling day or a $2 decline from the highest opening balance in that window block new exposure. The supervisor also checks the balance seen at settlement and requires its closing cash reconciliation to be saved before another entry. These safeguards have been tested with simulated exchange responses only.

The optional [testnet rehearsal module](TESTNET.md) is excluded from the installed worker. A separately authorized single-signal controller can coordinate one supervised testnet rehearsal. Its closing audit checks recorded orders, fills, funding, other ledger activity and the exact change in flat account equity. [Offline review](TESTNET.md#offline-audit-and-transport-verification) is available without credentials. The official SDK was checked on public data and with a mocked order transport. No signed behavior has been verified. Any signed integration still needs its own operational review and exchange rehearsal. Secrets belong only in macOS Keychain. No secrets are required for the current deployment.
