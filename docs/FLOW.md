# Intraday learning on BTC and ETH

**The observer has its first training hour.** The models need 72 valid hourly outcomes before scoring can start. The first record supplies two market moves and zero scored forecasts.

[Open the saved report](../reports/Flow.html) · [Open the latest report on this Mac](../Open%20intraday%20study.command) · [Inspect the receipt](../evidence/flow-opening.json) · [Download the replay data](../evidence/flow-opening.json.gz)

## First training example

The [published record](../evidence/first-hour.json) at 01:01:05.643 UTC on 21 December 2026 links the midnight inputs to the next hour’s 60 observations. The observer used the books immediately after the designated entry and exit references. A replay from the [archived extension](../evidence/first-hour.json.gz) verifies the paper ledger against the opening record, the new inputs and the two publication times.

| Market | Midpoint at 00:05:18.574 UTC | Midpoint at 00:50:27.591 UTC | Move in basis points |
| --- | ---: | ---: | ---: |
| BTC | $46,414.50 | $46,087.50 | −70.45 |
| ETH | $1,541.95 | $1,527.35 | −94.69 |

These price changes are training targets. They include no execution assumptions, fees or funding. This observer opened no position and credited no hours to the trial.

## What happened at midnight

At 00:01:05.666 UTC on 21 December 2026 the observer published the inputs from the hour ending at midnight. It met the 00:03 UTC deadline. The opening record contains 60 paired observations and zero known outcomes. The subsequent books became available only after publication.

A separate comparison of ten paper accounts also began at midnight. The last common mark came at 23:59:17.538 UTC on 20 December, 42.462 seconds before the boundary. BTC was $46,423.00 and ETH was $1,540.50. The paper worker first crossed the boundary at 00:00:18.984 UTC. This later observation confirms the cutoff. It does not contribute to the opening prices.

The [replay](../research/flow/flow_opening.py) uses a copy taken at 00:01:32.425 UTC. The ledger contained 381 paper marks through 00:01:18.128 UTC, including 140 observations with archived two-sided books. The paper clock had verified 6.25 of 720 hours at that point.

### Opening paper accounts

Each account starts the comparison at its own equity. The balances include prior gains and losses from different start times. No full comparison day has elapsed, so these differences cannot rank the strategies. Nine accounts held a total of 15 positions. A minus sign indicates a short. Gross exposure adds the absolute dollar value of both positions.


| Account | Opening equity | BTC units | ETH units | Gross exposure |
| --- | ---: | ---: | ---: | ---: |
| Adaptive trend | $10,009.74 | -0.02137 | -0.3226 | $1,489.02 |
| Relative value | $10,005.35 | -0.01603 | 0 | $744.16 |
| Carry blend | $10,007.96 | -0.01603 | -0.3226 | $1,241.13 |
| Ridge blend | $10,005.35 | -0.01603 | 0 | $744.16 |
| Balanced | $10,008.44 | -0.02137 | -0.1613 | $1,240.54 |
| Trend consensus | $10,005.35 | -0.01603 | 0 | $744.16 |
| Adaptive breakout | $10,004.55 | -0.01606 | -0.3239 | $1,244.52 |
| Discovery | $10,000.00 | 0 | 0 | $0.00 |
| 20/60 trend | $10,024.66 | -0.04275 | -1.2907 | $3,972.91 |
| Capped long | $9,978.03 | +0.04277 | +1.2948 | $3,980.15 |

## What the trial asks

Can information beyond recent prices improve 45-minute forecasts and pay for taking liquidity? **Market ridge** sees the order book, open interest, 24-hour turnover, mark and oracle prices, funding rates, and optional liquidation totals. **Price ridge** sees the same price and volatility history. Both models use the same forecasting method, entry threshold, cost assumptions and risk controls.

This study measures the value of the additional inputs together. It cannot isolate a causal effect of market depth alone. Both learners use BTC and ETH, so their errors can be highly correlated. The [registered ten-account comparison](FORWARD.md) separately tests longer-horizon policies. Neither study can promote a model.

| UTC time | What happens |
| --- | --- |
| 21 December 2026, 00:00 | Record the first input hour. Begin a 72-hour training period. |
| 24 December 2026, 00:00 | Begin the 90-day comparison if enough labels have matured. The scoring dates never shift. |
| 23 January 2027, 00:00 | Freeze the first 30 days for inspection. No early statistical decision. |
| 24 March 2027, 00:00 | Reconstruct the final 90 days, including the last hour’s outcomes, then evaluate the research criteria. |

The [recorded design](../evidence/flow-plan.json) specifies the universe, code fingerprints, learning window, features, thresholds, benchmarks and tests. The [enrollment receipt](../evidence/flow-enrollment.json) binds the observer to the installed primary trial. The clock and hashes are local evidence. They cannot provide a third-party timestamp.

## How one hour works

All times below are offsets from the start of each UTC hour. Quotes come exclusively from the paper worker’s existing [local market-input archive](DECISIONS.md). This adds no network requests. The observer reads the BTC and ETH paper ledger and both sides of each saved book through read-only SQLite connections. It cannot write to the ledger or submit orders.

| Minute | Evidence and action |
| --- | --- |
| 00 to before 03 | Wait for the first committed mark across the boundary. Use only the prior hour’s observations to form inputs and settle the preceding experiment. Fit both models from available labels. Commit the forecast, then record a separate publication receipt. |
| 04 or later | The first mark from this minute supplies an entry reference. Check the market, quantity, spread and displayed depth. Simulate the requested order on the next book. |
| 49 or later | Begin closing any confirmed position, unless an independent risk check called for an earlier exit. Use the following observation for each attempted execution. |
| Next hour | Independently calculate the realized midpoint move for both markets even if no policy traded. Store the observations, results and updated model record together. |

The study publishes forecasts on the clock. It reconstructs hypothetical orders after each hour closes, so an observed execution is a simulation. The midpoint label uses the two later books associated with the designated entry and exit times, regardless of the model’s actual action or an earlier risk exit. The elapsed time can vary with sampling. A later exchange timestamp must strictly exceed the earlier local reference time and the earlier exchange timestamp. Repeated quotes cannot train the model.

The source reader requires the same trial, book enrollment and registered paper policy. It checks sequence, linked checksums, matching paper marks, quote fields and the records at both ends of the hour. Every hour needs at least 30 marks. The gap between observations cannot exceed three minutes. Missing liquidation data stays marked as missing. An error, control incident, gap, degraded feed, unsettled funding or a halted primary account can invalidate the observation. An unrelated benchmark’s halt alone does not stop this study.

## How the models learn

After collecting 72 valid hourly outcomes for each market, the models refit every hour on the last 14 clock days. Both pool BTC and ETH, with an asset indicator. Each input coordinate is scaled using fixed constants and clipped to ±4. The training target is the realized percentage change between reference midpoints expressed in basis points, clipped to ±300 for fitting. Forecast accuracy uses the original unclipped outcome.

- The **price inputs** are a constant, market indicator, recent midpoint changes over roughly 5, 15 and 60 minutes, relative hourly movement and realized variation.
- The **additional inputs** are current and recent top-five book imbalance by displayed dollar value, spread, change in open interest, change in reported 24-hour turnover, mark to oracle spread, funding, and log-scaled liquidation imbalance with a missing-data flag. The liquidation feed is an optional external aggregate and can be incomplete.
- Ridge regression adds 32 to each diagonal of the feature cross-product matrix. For a new feature vector, the model multiplies its training residual root mean square by the square root of its leverage against this penalized matrix. That width is a heuristic for estimation uncertainty. Treat the width as a relative margin, without a probability interpretation.
- Subtract 15 basis points and half the estimated width from the magnitude of the forecast. A positive margin is required. Select at most one eligible market, choosing the largest remaining margin. Stay flat if none qualifies.

The other controls follow the strongest hourly price move, reverse that move, follow the strongest average imbalance of the last five books, or stay in cash. Directional controls use the same volatility sizing and execution checks. They do not apply a learned cost threshold.

## Execution and risk

Each independent simulation starts with $10,000. The sizing rule targets about $2 of movement at the previous hour’s measured variation. It floors variation at 20 basis points, caps the target at $500 and rounds down in $25 increments. Targets below $100 are skipped. Realized losses can exceed that $2 target. Market moves can change actual exposure.

The entry screen requires a spread within five basis points and enough displayed depth for the entire size in both directions. Each price limit is ten basis points from the initial midpoint, rounded inward to a [legal tick](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size). Subsequent [immediate-or-cancel orders](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/exchange-endpoint) consume displayed levels within the fixed limit. The remaining quantity expires. There is no second entry. A simulated exit can retry up to two more times with fresh limits and only the outstanding quantity.

The model charges [4.5 basis points per taker fill](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees). Execution shortfall is the signed difference from that order’s decision midpoint and is already reflected in cash. The stress result deducts another copy of fees and positive shortfall on unchanged fills. The strategy targets a flat position before [hourly funding](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding). There is no modeled payment within a completed same-hour position. An unclosed position blocks subsequent entries in that simulation, leaves its return unknown and prevents a successful comparison.

The simulation checks a 2% daily loss stop and persistent 8% peak drawdown stop against observed marks and closing balances. Severe liquidity events, oracle dislocations or extreme funding can trigger an earlier exit. Existing paper controls continue independently. The observer’s risk calculations are research checks and offer no protection for a real account.

## What would qualify

All hourly records must be present, timely, valid and reconciled. Cash and inventory are recomputed from order quantities, prices and fees. The research review requires all of the following.

- At least 20 completed trades, positive mean net profit per trade, positive total net profit and positive stressed profit.
- Lower mean absolute error on both markets pooled than the price-only model.
- No daily or drawdown stop in the comparison. Positive annualized Sharpe above every trading control. Undefined control Sharpe prevents a pass.
- A positive lower bound on average daily excess return versus each of the five alternatives, including cash. Each comparison uses 12,000 paired circular resamples in seven-day blocks with a fixed seed. The one-sided 5% allowance is divided across five comparisons.

The 90 days span few independent blocks. These bounds do not correct for selection across the entire research program or prove durability across regimes. Observed depth does not establish real matching priority, impact or latency. The study can reject an approach, but cannot authorize trading or add time to the 720-hour paper milestone.

## Operator checks

On the installed Mac, open [the current observer report](../Open%20intraday%20study.command) to check the installed files and view the last saved report. Reopen it for the newest publication. The [saved copy](../reports/Flow.html) is fixed at the opening record. The observer is separate from the [running paper dashboard](http://127.0.0.1:8779/).

From the installed source directory, run these read-only checks with the Homebrew Python installation.

```sh
python3 -B research/flow/flow_core/service.py show
python3 -B research/flow/flow_core/service.py check
python3 -B research/flow/flow_study.py verify
```

The macOS login job is `local.atlas.hyperliquid.intraday`. It exits between scheduled checks. The last exit code should be zero. It wakes on login and at minutes 0, 1, 2 and 4 of each quarter hour to accommodate time zones. Only one forecast record is permitted per UTC hour. The report may be pending for the first three minutes after the boundary. A full verification requires all records due at the moment it starts. It can take several minutes after a long run.

The private directories are `flow-worker` and `flow-state` under `~/Library/Application Support/AtlasPaper/`. Keep the hourly records, publication receipts, enrollment, latest report, fixed reviews and primary book archive together. An interrupted publication can be recognized on restart. The observer cannot replace it with a new timely forecast. Missed deadlines remain missed. The observer continues collecting later diagnostics but cannot pass a compromised trial.

Use `python3 -B research/flow/flow_core/service.py disable` to suspend only this research observer. Use `python3 -B research/flow/flow_core/service.py start` to resume its existing installation. Neither command stops the paper accounts. The [paper emergency procedure](STOP.md) remains separate. The Mac must stay awake and logged in, with connectivity for the paper worker.

### Offline verification

```sh
python3 -B research/flow/flow_opening.py
python3 -B core/first_hour.py
python3 -B research/flow/flow_core/rehearsal.py
python3 -B research/flow/flow_core/rehearsal.py full
python3 -B -m unittest discover -p 'test_flow*.py'
```

The opening check rebuilds the archived paper ledger and book tape in a temporary directory and recomputes the first observed input, the daily operating audit and the opening balances. The [full synthetic exercise](../evidence/flow-rehearsal.json) replays 2,233 timestamped records, 4,320 paired predictions, 15,763 simulated fills and 143 cases requiring another exit attempt. It reopens the ledger and checks both fixed reviews. All prices in this exercise are invented. No synthetic return or hour enters the forward evidence.
