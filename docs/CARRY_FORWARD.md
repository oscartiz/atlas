# Can a shorter expected holding period improve funding returns?

**Execution caveat.** The [historical order review](HEDGE_COST.md) identified a gap in the underlying hedge simulator for increases to existing positions and small spot reductions. This experiment retains the original registered rules. Compare its intended orders with applicable size, fee and inventory checks before considering deployment.

**Registered for research on 20 December 2026.** The observer recorded the first set of forecasts on 21 December. It has no exchange account or order path. It never changes the 13 paper accounts, contributes paper hours or promotes a model.

[Local dashboard](http://127.0.0.1:8779/) · [Earlier results](CARRY.md) · [Registered schedule](../evidence/carry-schedule.json) · [Enrollment record](../evidence/carry-enrollment.json)

## First published forecasts

The scheduled worker issued [all twelve forecasts](../evidence/carry-first.json) at 01:05:21.510 UTC on 21 December 2026. The [saved inputs](../evidence/carry-first.json.gz) extend the histories through midnight with 72 closed four-hour candles and 144 hourly funding rates. Each fit used 272 settled training examples. The model estimates gross funding plus a basis adjustment. It compares the resulting signal with 43.75 basis points, 1.25 times the modeled round-trip cost. The table assumes a flat account and shows both signals before expenses.

| Pair | Expected days | Original signal in bp | Adjusted signal in bp | Eligible under |
| --- | ---: | ---: | ---: | --- |
| BTC | 24.22 | 52.11 | 45.07 | Both rules |
| ETH | 24.22 | 47.08 | 40.72 | Original only |
| SOL | 13.99 | 36.82 | 18.39 | Neither |
| PUMP | 3.92 | 87.41 | 12.22 | Neither |
| ENA | 1.17 | 62.80 | 2.62 | Neither |
| XPL | 1.50 | 81.20 | 4.35 | Neither |

ETH was the only changed decision. SOL fell short of the threshold even before adjustment. For PUMP, ENA and XPL the smaller of the estimated daily spot and perpetual turnovers was below the $2 million minimum. A large original signal could not override that requirement.

At publication there were no book samples, filled orders or scored days. The first public depth window runs from 04:01 to before 04:16 UTC. These forecasts cannot tell us whether declining the ETH hedge helped.

## Why this test

The earlier model forecast 28 days of funding. In the new-market group, 19 of 30 hedges lasted one day. Fees and slippage consumed more than the funding received. The proposed rule reduces the entry signal when a market has often become ineligible soon after it qualified. In an exploratory replay it avoided every entry in that group. There is no estimate of return per trade from that result.

I fixed the universe to the six pairs with complete history in the [transfer study](CARRY.md). BTC, ETH, SOL, PUMP, ENA and XPL each have a corresponding Unit spot market. WLD lacked spot history. This selection favors instruments with historical coverage. It stays fixed even if a market later becomes unavailable.

Each forecast refits the original funding model using only settled training labels. The challenger uses the previous 90 daily observations to count how often an eligible market stayed eligible the next day. Adding one persistence and one failure gives a smoothed persistence estimate *p*. The adjusted signal is the original edge multiplied by (1 + *p* + … + *p*²⁷) / 28. This assumes roughly even accrual and stable persistence. The exit rule is unchanged. A dashboard entry signal assumes a flat account and remains subject to contemporaneous risk checks.

## What happens each day

The worker checks the clock every five minutes. All times are UTC. Window closing times are exclusive.

| Time | Required observation |
| --- | --- |
| 01:00 to 03:45 | Collect the previous day's six four-hour bars per leg and 24 hourly funding rates per market. Verify the grids and save both forecasts for all six markets. |
| 04:00 | Use the opening prices of this four-hour bar as the later simulation's daily decision reference. Only forecasts already recorded are eligible. |
| 04:01 to 04:16 | Attempt one public book observation per pair. Record the perpetual, spot and delayed perpetual quotes. |
| 19 June 2027, 01:00 to 24:00 | Collect the last day of outcomes and close the comparison. No further forecast is issued. |

The 180 forecast days run from 21 December 2026 through 18 June 2027. The first 30 and 90 days are reviewed after the next daily data collection on **20 January** and **21 March 2027**. Only the **19 June 2027** review can pass the statistical screen. Each review replays the entire prefix with one final liquidation at that horizon. Interim liquidations do not reset the next comparison. The separate [paper trial](FORWARD.md) has its own 30-day operating goal and research calendar.

The [public information endpoint](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) supplies the observations. A forecast download can retry while its window remains open. After a missed window the worker can recover historical inputs for later forecasts. A late forecast, missing observation or interrupted publication invalidates the affected comparison. A book attempt is recorded before the first request and cannot be repeated to replace unfavorable quotes. A failed book request vetoes a pass.

## How to interpret returns

The only candidate is the adjusted rule. The four references are the original rule, a continuous hedge, the trailing seven-day funding sign and cash. Each policy gets six independent simulated accounts of $10,000 each, with no transfers. Returns use the sum of daily account equity. All 60 paths include separate runs at normal and doubled fees and slippage.

- The simulation assumes taker fees of 7 basis points on spot and 4.5 on perpetuals, plus 4 and 2 basis points of slippage respectively. A round trip costs about 35 basis points of a single leg's notional before changes in prices. The funding notional uses the spot open for the first three hourly settlements of a bar and the close for the last. This approximates the funding price.
- Book samples check whether around $1,700 per leg could be quoted in both directions within 12 basis points of the initial midpoints, including another perpetual snapshot after a two-second wait. Thin or stale books are reported as unusable. The simulation keeps its fixed costs. Later quotes cannot establish a fill at 04:00. The review counts adjustments without a usable sample for that decision bar, including off-cycle exits. Even a statistical pass could be impractical to execute.
- A second accounting routine checks positions, funding, fees and slippage. A separate replay checks decisions against observations, sampled exposure, collateral and volume. Intrabar losses, real latency, margin liquidation and partial execution remain unresolved.

To pass, the adjusted rule needs at least 20 closed hedges, positive net expectancy per hedge, positive net return at double costs, gains on at least two markets and a positive total after removing its best market. Its daily Sharpe must be positive and exceed each trading benchmark. An undefined trading benchmark Sharpe prevents a pass. All policies must clear exposure, halt, collateral and volume checks at both costs.

The paired mean daily return advantage over **each** reference must have a positive one-sided lower bound. The calculation uses 12,000 circular resamples in 28-day blocks with a 5% tail probability divided across four comparisons. There are few independent blocks in 180 days. These bounds are approximate and conditional on the observed regimes. They do not account for the entire research program's earlier hypothesis selection.

## Operator checks

Run these commands from the registered source on the installed Mac.

```sh
python3 -B research/carry/carry_core/service.py show
python3 -B research/carry/carry_core/service.py check
python3 -B research/carry/carry_core/forward.py verify
```

The login job is `local.atlas.hyperliquid.carry-research`. It normally exits between checks. A last exit code of zero and an advancing timestamp in `carry-state/latest.json` indicate normal polling. The displayed phase becomes stale after 15 minutes without an update or when a deadline passes without publication. The dashboard shows a compact summary. Full verification reconstructs forecasts from each historical prefix, recalculates mature reviews and exits unsuccessfully on missing observations or book request failures. A verification command cannot create a missing record.

Keep this Mac awake, online and logged in during observation windows. The private worker and state directories are `carry-worker` and `carry-state` under `~/Library/Application Support/AtlasPaper/`. The state includes event files, publication receipts, reviews, the latest summary and error logs. Preserve them together. Local clock checks and linked hashes help detect corruption. They provide no independent timestamp or protection against a full rewrite.

Use `python3 research/carry/carry_core/service.py disable` to stop only this observer and `python3 research/carry/carry_core/service.py start` to re-enable its retained installation. Missed windows remain missed. To stop paper positions, use the [13-account emergency procedure](STOP.md).

## Offline checks

```sh
python3 -B research/carry/carry_proof.py
python3 -B research/carry/carry_core/rehearsal.py
python3 -B research/carry/carry_first.py
```

The first command verifies the 24 locked files, schedule, empty enrollment and saved checks. A [public-feed preflight](../evidence/carry-feed-check.json) matched 72 candles and 144 hourly funding rates for 19 December 2026 against previously archived data. The second command runs a [synthetic rehearsal](../evidence/carry-rehearsal.json) in a temporary directory through 361 scheduled events and three reviews. It deliberately supplies thin ENA quotes. The rehearsal checks replay consistency and rejection of an unqualified model. Both exercises earn zero paper hours and supply no future returns.

The third command reconstructs the first issued forecasts from the enrollment and archived prices, checks the publication receipt and compares each decision with the saved report.
