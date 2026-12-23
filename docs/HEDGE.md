# HYPE spot and perpetual funding study

**Execution update, December 21.** The [later cost replay](HEDGE_COST.md) tests token fees and minimum trade sizes. It also documents the new stop and entry checks in the separate HYPE paper observer. The original historical results below remain unchanged.

**Keep this strategy in research.** A forecast-driven hedge earned a simulated $232.63 on $10,000 over 537 days. A continuously maintained hedge earned $236.53 with lower drawdown and a higher Sharpe ratio. The forecasts did not establish an advantage over simply holding the hedge. Each policy accumulated most of its return through funding, and the forecast policy completed only four position cycles.

The separate HYPE paper observer started on 20 December 2026 at 18:25:30 UTC. Its three accounts are visible on the [local Atlas dashboard](http://127.0.0.1:8779/). They are excluded from the ten-account [registered review](FORWARD.md). Nothing in this experiment places exchange orders.

## Setup and evidence

The hedge buys HYPE spot against USDC and shorts the same number of HYPE perpetual units. A common price move then approximately cancels across the legs. A change in the difference between the two prices still affects equity. Positive [Hyperliquid funding](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding) credits the short while negative funding debits it. A delayed or failed second fill leaves directional exposure.

I checked instrument identifiers, quantity precision, dates and sample counts using the [public information API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) and [spot metadata](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/spot). The USDC pair was @107. Both instruments use a quantity increment of 0.01 HYPE. HYPE was unused in prior strategy studies. The dates overlap previously studied crypto markets. I cached the inputs and locked the model and controls before evaluating returns. This is an instrument holdout within a known market period.

| Phase | Window, UTC end exclusive | Role |
| --- | --- | --- |
| Initialization | 1 January through 1 July 2025 | 181 days of initial observations |
| Sequential test | 1 July 2025 through 20 December 2026 | 537 daily decisions and 3,222 four-hour periods |
| Public order books | 20 December 2026 at 18:22:33 through 18:24:28 | Short check of current spread, depth and delay |

The full cache has 4,308 simultaneous four-hour bar pairs and all 17,232 hourly funding observations. The daily ridge regression forecasts the next 28 days of funding using prior funding, the basis, relative changes in funding, spot momentum and volatility. Training uses fully settled labels and never reads the execution bar. An estimate shrunk toward recent funding must clear a reserve of 1.25 times the estimated 35 basis points per round trip. A funding deterioration rule can close the position. All active policies share exposure buffers, daily stops and a persistent drawdown stop.

### Performance after costs

| Policy | Net return | Annualized Sharpe | Max sampled drawdown | Closed episodes |
| --- | ---: | ---: | ---: | ---: |
| Forecast carry | +2.326% | 5.68 | 0.196% | 4 |
| Continuous hedge | +2.365% | 5.76 | 0.171% | 3 |
| Trailing seven-day funding rule | +2.185% | 5.15 | 0.212% | 6 |
| Cash, zero interest assumption | 0.000% | 0 by convention | 0.000% | 0 |
| Forecast with doubled fees and slippage | +1.965% | 4.25 | 0.309% | 4 |

The forecast's annualized compound return was **1.58%** over this period. The high Sharpe reflects low sampled volatility and frequent funding accruals. It does not establish low tail risk. The policy held inventory for 12,692 hourly settlements. The 95% circular block-bootstrap interval for the mean daily return was approximately +0.00324% to +0.00539%. The paired difference against the continuous hedge ranged from −0.000239% to +0.000026% per day. The interval against the trailing rule also included zero. The model missed its 20-episode requirement, benchmark lead and statistical lead. The study uses 28-day blocks and 12,000 draws.

| P&L component | Simulated USD |
| --- | ---: |
| Net funding income | +279.59 |
| Price difference before trading costs | −11.24 |
| Spot and perpetual fees | −23.47 |
| Slippage | −12.25 |
| **Net** | **+232.63** |

Historical fills use the next four-hour opening quotes after the information cutoff. For each matched adjustment the model charges [base taker fees](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) of 7 basis points on spot and 4.5 on the perpetual. It also charges 4 basis points of spot slippage and 2 of perpetual slippage on both entry and exit. The synthetic spot cost is debited as a USDC equivalent. Actual fee asset handling and residual lots require separate verification. Historical funding uses the last available spot open for the first three hours of each bar and the closing spot price at its end. The exchange uses the oracle. The simulation assumes a complete hedge on each historical adjustment and closes both legs at the end.

A separate Decimal implementation reconstructed the leg cash flows, marked equity, funding schedule, trade count, fees, slippage and drawdown for each policy and the doubled-cost replay. The forecast trace contained 26 paired fill events and matched to within one cent. That verifies accounting given the inputs. It does not certify historical liquidity.

## Risk checks that changed the assessment

**Limit overshoots.** In three observed price moves, the paired portfolio crossed its $4,600 gross limit before the next rebalance. The maximum marked gross was $4,754.66. A conservative sum of within-bar highs reached $4,806.20, although those highs may not have coincided. None of these cases justifies assuming a loss or exposure cap is guaranteed.

**Collateral.** Reconstructing [separate spot and perpetual balances](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/account-abstraction-modes) with $3,500 of spot cash and $6,500 of perpetual collateral left at least $1,667.33 of spot cash and approximately $3,797.96 of marked perpetual equity, including a short-leg high-price check. The worst estimated short leverage was 0.56×. There were no simulated transfers, borrowings, staking rewards or interest. This calculation does not model exchange-specific liquidation, collateral haircuts, outages or counterparty failure.

**Leg delay.** Holding the original fills fixed, an additional 25 adverse basis points on each second leg reduced return to +1.82%. A 100-point penalty reduced it to +0.28%. The estimated break-even penalty was about 114 basis points. Pricing the second leg at the adverse extreme of its four-hour bar instead produced **−1.47%**. That is a severe sensitivity scenario, not an estimate of normal execution.

**Current book evidence.** All 24 sequential public samples showed enough quoted depth to simulate $1,700 per leg within the price collar. The immediate round-trip cost estimate ranged from 23.30 to 26.63 basis points, including fees, with a 23.97 median. Median elapsed exchange time between the spot snapshot and second perpetual snapshot was 2.236 seconds. The worst additional entry cost was 5.63 basis points and the worst exit cost was 4.89 basis points. The samples span about two minutes. They cannot characterize a volatile month or guarantee fills.

## Separate forward experiment

The observer samples a perpetual book and then a spot book. It checks displayed depth on both sides before a simulated entry. It saves the spot fill in a separate SQLite transaction before waiting two seconds for the next perpetual quote. The later quote prices the hedge. A stop between transactions can veto the second leg. Each quote must be at most five seconds old. The perpetual quote must follow the spot quote by 0.5 to 10 seconds. The observer rejects duplicate or older snapshots for each instrument, including after a restart.

A missed second leg leaves real exposure inside the simulation. After interruption the account blocks new entries and attempts to reduce the excess on the affected instrument alone. It keeps the last mark on the other instrument until the next paired observation. Equity during that interval is an estimate. Openings require full displayed depth within the collar. Reductions can proceed in partial lots. Missing quotes or depth can still leave an exposure open. The model omits queue position, competing flow, order rejection and fill latency after each quote.

The first eight observations used the original single-transaction simulation. An interruption between quote requests could have left no evidence of a simulated first leg. The observer retained those records and their original replay logic. A verified private backup precedes the upgrade. On 20 December 2026 the first two-stage cycle committed at 18:33:56 and 18:33:59 UTC. Each account retained 25.67 HYPE spot and an equal perpetual short with no additional fills. No gap was recorded.

The three policies start with separate $10,000 balances. Each targets at most $1,700 per leg and reduces early above $4,000 gross or 40% of equity. Stops include the original $4,600 gross limit, 0.50× leverage, 25% per leg, 2% daily loss, 8% drawdown, large price divergence and missing hedges. Funding uses the observed post-boundary spot midpoint as a proxy. Pending events preserve the original position size even after liquidation. Missing funding, a stale primary service, a primary stop or lost model eligibility can prevent new exposure. Some faults latch a permanent research-account stop. Review positions before disabling the observer.

If the spot feed fails across a funding boundary during an interrupted exit, a fresh perpetual quote can still reduce the unpaired short. Each outstanding hour keeps its pre-reduction units. Funding is provisional until the next spot midpoint and published rate are available. The observer excludes the affected interval from healthy time. A daily loss exit remains due across midnight until the inventory has closed.

Each committed leg also goes to an incremental recovery database. If that copy becomes unavailable, an independently verified active ledger can still reduce unpaired inventory. An unexplained history conflict blocks the observation. The worker checks a durable stop marker again before recording each leg. A stop arriving during the second quote request can suppress a new short and force a separate sale of the remaining spot. See the [emergency controls](STOP.md) for the combined stop and the limits of same-disk backups.

The macOS login agent `local.atlas.hyperliquid.hedge-paper` runs one short observation about every minute. Between observations its status can say “not running” with exit code zero. Its private runtime and ledger are under `~/Library/Application Support/AtlasPaper/hedge-worker` and `hedge-state`. These are separate from the primary accounts. The dashboard reads only the latest hedge checkpoint. During a two-stage adjustment it may briefly show a mismatch. The combined halt shortcut attempts both latches independently. Always confirm both sets of balances.

| Command in the original Atlas directory | Purpose |
| --- | --- |
| `python3 research/pair/pair_core/forward.py status` | Inspect simulated balances, risk state, full forecast and observation times |
| `python3 core/continuity.py status` | Check how far each installed recovery database has caught up |
| `python3 core/continuity.py drill` | Replay the recovered accounts in a temporary directory |
| `python3 research/pair/pair_core/forward.py verify` | Replay ledger decisions, funding, positions and error records |
| `python3 research/pair/pair_core/forward.py halt` | Latch a hedge-only stop and request reduction at the next fresh observation |
| `python3 core/emergency.py verify` | Check for a verified stop on both worker groups, counting each HYPE spot and perpetual position separately |
| `python3 research/pair/pair_core/service.py show` | Inspect the observer schedule, run count and last exit |
| `python3 research/pair/pair_core/service.py disable` | Disable future observations, without closing inventory |
| `python3 research/pair/pair_core/service.py start` | Re-enable an installed observer, retaining the ledger and stops |

Run `python3 research/pair/pair_study.py`, `python3 research/pair/pair_stress.py` and `python3 research/pair/pair_depth.py` to replay the frozen experiments offline. The [protocol](../evidence/pair-protocol.json), [historical results](../evidence/pair-result.json), [sensitivity analysis](../evidence/pair-sensitivity.json) and [book measurements](../evidence/pair-depth.json) ship with compressed source and audit data. The observer, executed paper state and research files are excluded from any signing path.
