# Validation report · 21 December 2026

**Decision — keep Atlas in paper trading.** The AI model has not demonstrated a durable advantage over a simple trend rule. The BTC/ETH gain was smaller than net funding receipts, the stress test hit its risk stop, and the unseen-instrument replication lost money.

The [hedge execution review](HEDGE_COST.md) found below-minimum ETH sales and increases that bypassed the entry threshold. Under the revised checks and a simulated buy fee in tokens, the HYPE forecast earned $230.33 per $10,000 against $234.55 for the continuous hedge. The four-market transfer group lost $129.98 per $40,000, with one market held in cash because spot data were missing. The [interactive comparison](../reports/HedgeCosts.html) separates the sizing changes from fee assumptions. These are previously examined observations.

The [holding and exit exercise](../reports/Hold.html) reproduced interruptions during a decision to keep a position open. The revised controller closed all 13 simulated positions. Twelve balances reconciled exactly. The thirteenth remained under review because a funding timestamp followed the exit fill. The [incident records](../evidence/hold-drill.json) came from a local exchange simulation. No private exchange account or real capital was involved. The exercise adds zero paper hours.

The [passive execution study](QUEUE.md) tested 192 alternatives in 48 scheduled public market windows. Immediate crossing completed 190 orders in simulation. Waiting completed 186, including two that immediate crossing missed, while introducing six new misses. Average savings of 0.309 basis points on completed pairs failed to meet the full set of execution criteria. All 288 distinct quote references in the [interactive replay](../reports/Queue.html) matched the separate operating monitor. The sample cannot establish live fills or strategy profitability.

The [weekly short risk study](SQUEEZE.md) required four liquid contracts out of eight newly selected markets. At most three qualified in any of 52 weeks. No trades occurred, so average profit per trade cannot be estimated. A separate post hoc check on 408 completed price forecasts found worse probability accuracy than a rolling historical rate. The [weekly replay](../reports/Squeeze.html) shows turnover and the model’s forecasts for every contract. The trading rule and the liquidity threshold remain unchanged.

The [signal reliability study](CONFIDENCE.md) tested whether a model-based probability filter could improve this result. It reduced drawdown but lost 5.20% on BTC/ETH and 0.85% on SOL/XRP. Probability accuracy was slightly worse than using a rolling win rate on both pairs. The filter remains outside the trading policy. A separate prospective observer records daily predictions for later scoring.

The [weekly trend study](TREND.md) tested one rule selected from 16 alternatives on eight reserved contracts. The rule earned $501.49 after costs per $10,000, averaging $9.29 across 54 completed positions. It trailed the funding spread on Sharpe, 0.55 versus 1.07, and all ten adjusted lower bounds were negative. The dates overlap development. The [interactive comparison](../reports/Trend.html) shows all nine checks, the matching benchmarks and each weekly decision. No account adopted the rule.

The [shutdown load test](STOP.md) exercises verification while both workers keep recording observations. All generated histories are disposable. They contribute zero hours to the operating milestone and provide no exchange execution evidence.

The [position loss test](LEG_RISK.md) failed eight of 16 registered requirements. On 39 weeks of new instrument dates the $50 exit earned 0.89% with a Sharpe ratio of 0.52. Halving the original targets earned 1.42% with a Sharpe ratio of 1.22. Both the original and half-size accounts had lower peak drawdowns than the stop strategy. Use the [interactive replay](../reports/LegRisk.html) to inspect all 12 stops and the three previously examined samples.

The [adaptive mix](MIX.md) lost 0.41% across 23 closed positions. Its annualized Sharpe of −0.86 trailed all eleven comparisons, including equal weights with the same weekly reserve at −0.19. The fixed equal-weight strategy lost 0.14%. The [replay](../reports/Mix.html) shows how scarce qualifying markets and the portfolio scores affected the outcome. Two funding observations exceeded the documented hourly cap. Every treatment of those observations lost money. This diagnostic supplies no release evidence.

The [majority short study](BREADTH.md) earned $14.75 per closed position across 63 positions in a simulation on eight reserved contracts. It reduced drawdown versus a continuous short, yet trailed equal weights on Sharpe (1.574 versus 1.606). Six hourly funding records exceeded the documented cap. None affected held positions or weekly rankings. The registered rule still withholds statistical inference. The [interactive view](../reports/Breadth.html) compares all 104 decisions and three execution scenarios. The strategy failed the release checks.

The [execution study](EXECUTION.md) tested those historical short increases on 14 fresh public book windows. Requiring all legs to pass before entry avoided 68 incomplete baskets at displayed depth. At 10% of later depth it still left ten incomplete baskets. Five paths needed all three buyback attempts even at displayed depth, each involving the same ZRO move. [Inspect individual order receipts](../reports/Execution.html) for the simulated fills and canceled quantities. The 14 windows cannot establish a live fill rate.

The [opening record](../reports/Flow.html) captured 60 observations and the [starting balances](FLOW.md#opening-paper-accounts) for all ten accounts at the first daily boundary. The opening record contains no full day of returns and no scored forecasts.

The [intraday study](FLOW.md) uses the archived two-sided BTC and ETH books for a separate forecast comparison. It records predictions before their observation windows and tests the realized cost of trading on later quotes. The first 72 hours supply training labels. Only the subsequent 90 days can provide evaluation returns. The [93-day rehearsal](../evidence/flow-rehearsal.json) verifies timing, execution and recovery on synthetic prices and contributes no return evidence.

The [Bitcoin hedge comparison](FACTOR.md) reduced maximum drawdown from 5.05% to 2.56% on eight new contracts. The hedged account earned just $7.36 per $10,000, versus $171.32 on matched shorts. Its Sharpe was 0.029 against 0.299 and it lost $33.32 under doubled trading costs. Three disputed JTO rates and a separate settlement delay disqualified inference. In the [public book replay](../reports/Factor.html#depth), kBONK exceeded the five basis point spread limit in every window. All 384 combinations were blocked before any simulated order. The strategy remains outside the running accounts.

The [quote recovery drill](../reports/Quotes.html) found insufficient displayed size at the best prices in 68 of 677 observations. A separate [four-minute exit study](QUOTES.md#what-delay-changes) reused 24 decisions across three delays. Four best-price simulations left open positions after a retry. The wider limit closed both positions within two attempts in all 72 simulations. This short sample measures the effect of price limits on simulated exits. It adds no evidence about strategy returns or actual exchange fills.

The [final dispatch exercise](TESTNET.md#final-dispatch-and-recovery) used the SDK serializer with signing and HTTP replaced by local simulations. All six entry vetoes held. Seven of eight interrupted sessions subsequently confirmed a flat account. The eighth kept its original order pending because the simulated venue could not confirm it. The [incident viewer](../reports/Dispatch.html) shows why the controller declined to submit a replacement. These checks cover software behavior only.

## What was measured

The BTC/ETH study uses 800 days of public Hyperliquid data from 11 October 2024 through 19 December 2026 inclusive. The cache contains 9,600 complete four-hour bars and 38,400 hourly funding events across the two assets. An additional 7,680 hourly candles support the higher-frequency diagnostic. No backfilled data counts as paper uptime.

| Phase | UTC dates, end exclusive | Use |
| --- | --- | --- |
| Initial 400 days | 11 Oct 2024 – 15 Nov 2025 | Fit rolling predictors and initialize the reward history |
| Three 80-day validation folds | 15 Nov 2025 – 13 Jul 2026 | Compare five priors with penalties for drawdown, instability, sparse trading and stops |
| Reserved 160 days | 13 Jul 2026 – 20 Dec 2026 | Evaluate the selected Carry blend and fixed controls |
| Prospective paper phase | From 20 Dec 2026 at 17:46 UTC | Collect real-time observations on this Mac |

The family was selected on a physical prefix of the dataset before the reserved evaluation. Carry blend ranked first with fold returns of approximately +3.62%, +0.80% and +5.32%. The algorithm refits on a rolling basis as observations mature. The weights are allowed to change during evaluation, the rule for updating them stays fixed. The three-day return labels used at a forecast date are fully observed. A full four-hour embargo precedes simulated entry.

**Correction.** The original four-hour replay reset a daily stop during the UTC rollover after 19 August 2026. It missed a required exit. Its +$7.67 result is superseded. The corrected code carries that reduction into the next opening price until flat. The selected family was held fixed and the same period was replayed. The hourly diagnostic changes both the monitoring clock and the funding notional proxy. These checks are correlated. They do not provide independent validation after the correction.

## Net performance

All rows start with $10,000. Sharpe uses the mean and sample standard deviation of daily equity returns with a zero cash rate, multiplied by √365. Drawdowns use sampled equity relative to its running peak. The simulator closes remaining inventory at the end and charges both sides. A completed trade is a position episode ending flat or reversing. Partial fills and resizing are not separate round trips.

| Strategy or check | Net return | Sharpe | Max drawdown | Trades | Net per trade |
| --- | ---: | ---: | ---: | ---: | ---: |
| Carry blend, corrected four-hour | +0.018% | 0.05 | 7.88% | 28 | +$0.06 |
| Carry blend, hourly diagnostic | +0.263% | 0.11 | 7.84% | 28 | +$0.94 |
| Equal BTC/ETH buy and hold | −9.159% | −0.86 | 27.27% | 2 | −$457.97 |
| 20/60-day trend | +21.922% | 2.54 | 6.59% | 6 | +$365.37 |
| Cash | 0% | 0 by convention | 0% | 0 | — |
| Carry blend, hourly with double costs | −7.792% | −3.39 | 8.07% | 24 | −$32.47 |

The passive benchmark buys each asset at 20% of starting equity. The trend benchmark targets 20% per instrument on entry and direction changes, using the sign of the 20-day versus 60-day mean. These raw controls have no portfolio stops. A separate replay applying the model's sizing limits, daily rebalance rules and loss controls to the trend signal returned **+22.65%, Sharpe 2.38**. The model still trailed. The benchmark has few independent trades and is not approved for deployment.

### What produced the $26.33 hourly result

| Component | Simulated USD |
| --- | ---: |
| Price movement before trading costs | +27.38 |
| Net funding received | +35.93 |
| Taker fees paid | −22.19 |
| Slippage | −14.79 |
| **Net** | **+26.33** |

Without funding receipts, the same trade path lost $9.60. The 95% circular seven-day block-bootstrap interval for the mean daily return spans **−0.076% to +0.083%** using 2,000 resamples. The paired model-minus-risk-controlled-trend interval is −0.343% to +0.029% per day. These intervals are conditional on selection and the observed period. Neither establishes positive alpha.

The [base fee assumption](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) is 4.5 basis points per taker fill. Historical slippage adds 3 basis points per side. Stress doubles both costs, leaving published funding rates unchanged. Higher costs can trigger the persistent 8% drawdown stop earlier, changing subsequent exposure. Stress P&L therefore need not vary linearly. The [exchange funding formula](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding) uses oracle prices. The hourly simulation approximates each settlement with that hour's closing perp price. The four-hour replay approximates four events with one closing price. It is a coarser ex-post cost estimate. Historical snapshots do not reconstruct depth, queues, OI or liquidation filters. The forward worker adds those controls and monitors more often.

## Transfer to previously unused instruments

The pre-specified SOL/XRP test kept the same Carry blend learning rule, costs, controls, risk caps, 400-day warmup and 160-day hourly test, using the appropriate order precisions. It was frozen before collecting those instruments. The calendar overlaps the BTC/ETH study, so this is a cross-market replication in a known regime. The sample cannot establish temporal independence.

| SOL/XRP | Net return | Sharpe | Max drawdown |
| --- | ---: | ---: | ---: |
| Carry blend | **−7.82%** | **−3.05** | **8.08%** |
| Equal buy and hold | −10.70% | −0.85 | 29.14% |
| 20/60-day trend | +4.33% | 0.56 | 14.05% |
| Cash | 0% | 0 by convention | 0% |

The portfolio stopped after 12 round trips with −$65.20 per completed trade. The trial did not expand the paper universe.

## Evidence and reproduction

| File | Purpose |
| --- | --- |
| [Selection](../evidence/selection.json) | Model priors, policy, code digest, three folds and frozen choice |
| [Original result](../evidence/holdout.json) | Superseded run, retained for audit |
| [Corrected four-hour replay](../evidence/corrected.json) | Same family, corrected risk behavior |
| [Hourly diagnostic](../evidence/hourly-replay.json) | Daily curves, costs, stress and confidence interval |
| [Matched controls](../evidence/controls.json) | Equal risk policy, paired bootstrap and attribution |
| [Transfer protocol](../evidence/transfer-plan.json) and [result](../evidence/transfer-result.json) | Cross-market replication |

Run `python3 core/atlas.py research`, `python3 core/attribution.py` and `python3 core/replication.py` in order. The compressed JSON files in `evidence/` contain the normalized research inputs and decision, funding and fill traces. The historical transfer module uses two internal instrument slots and relabels its trace back to SOL/XRP. It is excluded from the running agent.

## Release conditions

The historical lead, cost stress, statistical support and independent validation checks remain unmet. The 30-day paper record is in progress. An ordinary restart and data refresh were exercised locally. Automated tests cover crashes, stale quotes, incomplete history, missing settlements, portfolio stops, duplicate intents and uncertain outcomes. The live market service uses public endpoints. The optional official SDK received public testnet market data and serialized unsigned mock orders with transport disabled. No exchange order was placed. Signed testnet behavior and mainnet operational readiness remain unverified. No capital has been authorized.

## Operational verification

The initial suite passed 65 tests with the optional SDK installed in an isolated environment. The SDK serialization test is skipped on a standard-library-only installation. The dashboard was checked in a headless browser against the running service on desktop and phone-sized viewports. It returned the eight isolated paper accounts, rejected an HTTP write, and did not serve the SQLite file. The process was restarted against the same primary account. The two initial fills were preserved without duplicate entry.

A separate accelerated test exercised 43,207 synthetic cycles, 88,287 ledger records, 122 fills, 1,440 funding entries, 30 database reopens, one failed transaction and a gap. The time gate failed at exactly 30 elapsed synthetic days because of the gap. After sufficient additional observations, the test verified creation of the assessment and replayed the ledger. It deleted the temporary database at test completion. **These checks contribute zero actual paper time.**

The initial paper worker has open positions, so an early mark-to-market gain or loss is insufficient to estimate expectancy. The forward report assigns settlement cash flows to the position open at each scheduled funding boundary. It reports completed episodes separately from unclosed cash flows. Full-day comparisons require successive daily closes near UTC midnight with at least 99% observed coverage. The first possible 720-hour checkpoint is 19 January 2027 at about 17:46 UTC, assuming uninterrupted coverage. Actual completion can be later.

### First real-time settlement check

At **18:00:46 UTC on 20 December 2026**, the running observer had recorded 0.246 healthy hours and no gaps longer than 180 seconds. The ledger contained 108 records. The BTC and ETH short positions each received exactly one simulated funding credit for the 18:00 UTC boundary. Both published rates were +0.00125% for the hour. Using the first observed post-boundary oracles, the credits were $0.00936232 and $0.00624275. A full ledger replay reconciled cash and positions. This verifies one settlement cycle only. The clock is still running toward 720 observed hours.

## Additional disjoint historical test · Adaptive breakout

I kept the incumbent and its original results unchanged. The new research account learns weights for three trend horizons, a 30-day channel breakout and 28-day relative strength. Each specialist receives a decayed net return score over 60 fully observed days. Signals use a volatility cap and abstain when agreement is weak or the expected funding cost is high. The prior weights and formula are fixed in the [test protocol](../evidence/early-protocol.json). No selected weights from the later BTC/ETH sample were used.

**Design.** I checked date coverage and spacing before locking the formula, five controls and pass criteria. The earlier history contains 128 days of initialization followed by 311 test days from 26 October 2023 through 31 August 2024. It does not overlap the prior research window. The model updates sequentially on past observations within this sample. The calendar precedes the development sample, so this check does not replace future performance. A signal at midnight UTC uses prices through 16:00 UTC of the preceding day, leaving eight hours before execution.

| Eight-hour monitoring | Net return | Annualized Sharpe | Max drawdown | Closed trades |
| --- | ---: | ---: | ---: | ---: |
| Adaptive breakout | +3.95% | 0.47 | 8.12% | 16 |
| Adaptive breakout, doubled fees and slippage | +3.75% | 0.45 | 8.01% | 15 |
| Equal buy and hold | +7.22% | 0.42 | 26.58% | 2 |
| 20/60-day trend | −4.75% | −0.15 | 23.89% | 15 |
| Cash | 0.00% | 0 by convention | 0.00% | 0 |
| Long only with the same caps and loss stops | +16.61% | 1.23 | 9.28% | 20 |
| Trend with the same caps and loss stops | +1.65% | 0.23 | 8.22% | 13 |

**No promotion.** The model made $395.12, or $24.69 per closed position, after $489.18 of net funding paid, $27.50 of fees and $18.34 of slippage. It beat both trend controls on Sharpe but trailed the capped long portfolio. It reached its drawdown breaker on 23 May 2024 at 16:00 UTC and stayed flat for the remaining sample. The 95% block-bootstrap interval for mean daily return was −0.044% to +0.078%. The corresponding interval for the difference against capped trend was −0.045% to +0.062%. There were fewer than 20 completed trades. The results do not establish a persistent advantage.

### Historical data limitations

The [exchange candles API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) retains a limited number of bars. The earlier window uses eight-hour observations. Intrabar paths, brief limit violations and fill depth are unknown. Hourly funding is valued at the enclosing candle close as an ex-post estimate. The same taker and slippage assumptions are used throughout, without reconstructing historical fee tiers.

The strict data check stopped on missing hourly funding events for both instruments on 2 July 2023 at 20:00, 23 August 2023 at 20:00, and 15 August 2024 at 13:00 UTC. I recorded a [coverage amendment](../evidence/early-coverage.json) before evaluating returns. The base scenario applies no cash flow at each absent event. Every affected bar carries an explicit missing-data mask. No published rate was inferred. I refit and reran all 64 combinations of the six unknown rates at plus or minus the [0.5% hourly funding cap](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding). The reported strategy return, Sharpe, drawdown and trade count were identical. Two missing hours precede evaluation and the third falls after the persistent risk halt. This incomplete dataset is excluded from release approval.

[Full results](../evidence/early-report.json) · [Funding sensitivity](../evidence/early-sensitivity.json). Reproduce offline with `python3 core/blind.py` followed by `python3 research/other/early_data.py`. The first command preserves the historical calculations and the second verifies the coverage amendment and stress results. The archived source contains the original strict collector for provenance.

### Forward tracking

Adaptive breakout joined the running trial as the ninth, independently funded **simulated** account on 20 December 2026 at 18:06:33 UTC. The paper worker aggregates pairs of four-hour observations to eight hours and shifts the daily decision to 04:00 UTC, keeping the eight-hour embargo. It applies its minute-level risk checks and live book filters. The initial launch joins the current signal mid-session. The historical and paper clocks differ. The dashboard tracks each account's coverage from its own start. The primary account, risk limits and live-order restrictions remain unchanged.

## Registered forward comparison

The tenth paper account, Capped long, started on 20 December at 18:11:32 UTC. The [prospective protocol](FORWARD.md) fixes an identical observation window for eight evaluated policies and two reference strategies. It records full calendar days from 21 December 2026 at 00:00 UTC, preserves an interim assessment on 20 January 2027 and schedules its separate 90-day assessment for 21 March. These dates describe a future experiment. No return or statistical result for it is available yet.

The expanded suite passed 110 tests with the isolated official SDK. This includes a synthetic matched day with ten accounts, delayed funding, a missing account, a stale close, code changes, interrupted controls, the interim lock, multiple-comparison checks and a simulated final review. The isolated accelerated recovery test passed again. The deployed ledger and its daily backup each reconciled all ten accounts. Direct browser checks verified the scheduled dates, roster and paper-only operating mode.

## Execution recovery verification

The package now passes 140 tests with the pinned official SDK installed. A mock venue was connected to the SDK's real serializer and information methods. Signing and HTTP requests were replaced. Three round trips verified partial immediate-or-cancel settlement and a reduce-only exit, a lost acknowledgement followed by delayed fill evidence and restart, and cancellation after a confirmed open status. The lost-acknowledgement case produced one submission.

The bounded supervisor records stops durably, escalates unresolved exposure and caps repeated reductions. Its audit identifies duplicated trades, inventory discontinuities, wrong order metadata and altered settlement records. The paper service still contains none of the optional execution modules. The registered forward study's fingerprint is unchanged.

Signed testnet behavior, real venue fees, fills during actual outages, and production deployment remain unverified. The [rehearsal guide](TESTNET.md) documents operator authority, supervision and recovery requirements.

## Separate HYPE funding experiment

The [paired study](HEDGE.md) used HYPE spot and perpetual observations absent from previous experiments. Across 537 evaluation days, forecast carry earned 2.326% after costs with a 5.68 annualized Sharpe and only four complete position cycles. The continuous hedge earned 2.365% with a 5.76 Sharpe. Both positive estimates are sensitive to market liquidity, basis risk and the funding regime. No model was promoted.

The historical paired portfolio briefly exceeded $4,600 gross on three marked occasions before rebalancing. The distinct forward observer uses a $4,000 buffer, samples roughly every minute, records the delay between legs and attempts a protective unwind if a hedge fails. It started on 20 December at 18:25:30 UTC with three independent paper accounts. These updates bring the offline suite to 168 tests using the pinned SDK. No registered comparison code was changed.

## Initial operating evidence

The [frozen audit report](../evidence/initial-paper-audit.json) covers the ten BTC/ETH accounts through 18:37:29 UTC and three separate hedge accounts through 18:37:08 UTC on 20 December 2026. The [initial ledger export](../evidence/initial-paper.json.gz) contains recorded paper events and marks. It has no credentials or executable SQL. Run `python3 core/paper_snapshot.py` to reconstruct and verify both histories in memory. The ongoing trial uses its own private databases.

| Recorded evidence | Outcome |
| --- | --- |
| BTC/ETH | 219 ledger entries, 53 observations, 0.858 credited hours, zero long gaps |
| Independent execution replay | 15 simulated orders and fills, 11 funding payments, zero pending obligations |
| HYPE | Eight earlier observations and four two-stage cycles, zero gaps, all three pairs balanced |
| Observer upgrade | First fill saved before the delayed quote request. Verified backup and unchanged legacy records. |

The on-demand BTC/ETH audit checks order identity, quantity, book depth, cancels, fees, slippage and inventory at funding boundaries. Tests rejected 22 altered histories that still reconciled balances and hashes. The independent replay also detected an ETH size precision error in the accelerated test fixture. The corrected synthetic test uses five BTC decimals and four ETH decimals, matching the [exchange metadata](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals). The worker already reads the precision from the public feed.

The corrected accelerated test completed 43,207 observations, 30 restarts, one interrupted transaction, a simulated outage, 1,440 funding events and 122 fills. The HYPE tests separately covered process death after a first leg, interrupted reduction through two funding boundaries, repeated quote rejection, partial depth and an outstanding midnight exit. These tests use synthetic inputs and discarded balances. They contribute no time or returns to the real paper experiment. No production release criteria changed.

## Weekly comparison on eight additional perpetuals

**Neither candidate met the release criteria.** The [weekly study](BASKET.md) tested one pooled regression model against five controls across ATOM, DYDX, AVAX, BNB, APE, OP, LTC and ARB. The [interactive replay](../reports/Basket.html) shows model inputs and outcomes by week, changes in equity, and a breakdown of all 58 position episodes. These results use new instruments over dates that overlap earlier research.

| Strategy and interval | Net | Annualized Sharpe | Max drawdown |
| --- | ---: | ---: | ---: |
| Weekly relative value, 364 days ending 20 December 2026 | −1.79% | −0.19 | 8.08% |
| Seven-day funding spread, same interval | +8.36% | 0.95 | 6.74% |
| Same funding rule, separate 196 days ending 8 June 2025 | −0.17% | −0.01 | 6.56% |

The weekly model reached its drawdown halt. The leading control's $836.23 gain included $1,082.26 from one long ARB position. Doubling fees and slippage reduced the benchmark's gain to 6.10%. The unchanged rule lost 1.37% at double costs in the earlier period. That follow-up was chosen after inspecting the first result and used a separate data window for the same instruments. The evidence does not support a reliable advantage over cash and competing strategies.

The two studies are isolated from the running trial. The original ten-account roster and policy fingerprint remain unchanged. The three HYPE simulations are still tracked separately. No live allocation, signed exchange rehearsal or automatic promotion took place.

## Cross-market funding test

The [seven-market study](CARRY.md) transferred the HYPE funding forecast unchanged to six more pairs with complete histories. WLD, the seventh, had no spot candles and retained cash. Over 264 days the four new markets lost 0.325% with a Sharpe of −3.72 and lost 0.771% at double costs. Nineteen of 30 positions closed after a day, too soon to collect the 28 days of forecast funding. Each new market that traded lost money.

BTC, ETH and SOL formed a separate diagnostic group. It returned 0.366% with a Sharpe of 5.12 over only eight hedges. Its lead over continuous hedging came entirely from reducing the loss on SOL. The paired uncertainty bound against that control crossed zero. An exploratory [holding-time adjustment](../evidence/duration-result.json) stayed in cash on all four new markets. The [interactive comparison](../reports/Carry.html) shows both groups and the cost stress. No strategy qualified for deployment.

## Recovery verification after the hourly boundary

On 20 December 2026 both paper systems crossed the 19:00 UTC settlement boundary. The BTC/ETH worker was then reloaded with incremental recovery checks. It retained its original trial start, positions and all ten simulated accounts. The separately scheduled HYPE worker picked up the new checks on its next observation. No additional fills were recorded by either study during this update.

| Saved evidence | BTC/ETH | HYPE |
| --- | ---: | ---: |
| Records in the initial offline extract | 219 | 16 |
| Records when the recovery copies were first verified | 307 | 64 |
| Records restored in the follow-up exercise | 327 | 68 |
| Outstanding funding obligations | 0 | 0 |
| Coverage gaps | 0 | 0 |

The [recovery record](../evidence/recovery-proof.json) binds the original extract and [subsequent events](../evidence/recovery-events.json.gz) to the hashes observed at installation. The primary drill recovered 15 fills and 26 account-level funding entries across 1.311 observed hours. Each HYPE account held equal quantities of 25.67 spot and short perpetual units after settlement. All recovered balances reconciled. Run `python3 core/recovery_replay.py` to repeat the exercise without the installed services.

Synthetic failures also covered a missing recovery copy, a disk-full error, a source rollback over a stop, a crash between hedge legs, uncommitted writes, corrupted history and an incomplete first installation. They did not add time to the live paper record. The drill tested restoration into isolated databases. It did not destroy the running installation, fail over to another host or verify signed trading.

## Independent paper-time check

At 20:56:22 UTC on 20 December 2026 the primary trial had **3.173 verified hours out of 720**. The [saved audit](../evidence/operating-audit.json) covers 195 market observations, 15 fills and 41 funding entries across ten simulated accounts. No intervals were excluded. The first 327 ledger rows match the recovery exercise. The [next 356 records](../evidence/operating-events.json.gz) include the 20:00 settlement and another worker reload. Run `python3 core/uptime_replay.py` from the source folder to reproduce the check offline.

The operating rule in the forward protocol excludes intervals touching either side of a stop or funding delay. In a separate synthetic test with 30 restarts, the verifier deducted six minutes for a gap and one for a feed error. In the full-size rehearsal, the verifier checked all 43,281 archived observations across ten accounts after a subsequent observation arrived. A separate stop marker then blocked publication. Both exercises used temporary databases and contributed zero real trial hours.

## Testnet recovery and owner limits

The supervised testnet controller previously applied the three-attempt and $2 loss checks to each individual order journal. A new approval using a new file could therefore reset both limits. The [owner index](TESTNET.md#limits-across-approvals) now records the reservation and opening intent together. Simulated rejections count toward the limit. A new journal cannot clear the count, change the equity reference or bypass pending supervised accounting.

Six lost-response tests reproduced inconsistent order identities, timestamps and fill progress in the earlier implementation. The [updated reconciliation](TESTNET.md#lost-replies-and-late-fills) keeps these cases pending across restarts. Other tests covered a transient balance breach during settlement, a sixth exit that needed cancellation and a delayed fill that arrived after a lost cancellation reply. The six separate process-exit drills also check that closing evidence is committed on the original host.

These tests use temporary databases and simulated exchange responses. They provide no evidence of actual venue acceptance, execution latency or live trading performance. No signed order, real balance or paper hour contributed to the tests.

## Testnet margin and restart checks

The [margin drill](TESTNET.md#simulated-margin-incidents) exposed a gap in the earlier holding rule. In a simulation, the ask valued a position at $19.95 while the account reported $20.30. Checking only the ask missed the $20 exposure stop. Another simulation recovered a reported half-lot that the controller could not reduce. The revised controller checks venue exposure and leverage, records stops before requesting further data and leaves inconsistent quantities unresolved.

The [ten cases](../evidence/margin-drill.json) produced four entry vetoes with no orders, five reconciled closes including two after a forced process exit, and one unresolved half-lot. No duplicate entry occurred. The tests use simulated accounts and provide no performance evidence or signed exchange validation.

## Public testnet execution check

The [quote replay](../reports/Testnet.html) pairs 96 public books with four BTC/ETH paper checkpoints on 20 December 2026. Eight of 24 comparisons encountered a paper veto. All 16 remaining proposed sales still had sufficient displayed depth at the first follow-up. One ETH sale had just 68% coverage at the second. Its best bid and size were unchanged, while the next price moved outside the limit.

The [new testnet controls](TESTNET.md#quote-checks-before-a-testnet-order) require two-sided liquidity on entry. They cap opening expiry at two seconds from the book timestamp and retain the existing exit deadline. The short sample motivated this precaution and cannot establish an optimal deadline. Offline SDK serialization with the observed contract universe and independent exact-fraction calculations agreed on the recorded sizes and prices. No signed action was attempted.

The [reproducible report](../evidence/testnet-quotes.json) extends the earlier decision audit through 21:54:33 UTC. It verifies 878 records, 254 paper observations and 4.142 hours of actual operation. The quote comparisons add no time or returns to the ledger. All production release conditions still apply.

## Decision replay at 21:44 UTC

The [saved dashboard](../Snapshot.html) and [decision replay](DECISIONS.md) cover 829 records through 21:44:31 UTC on 20 December 2026. Across ten simulated accounts, 15 of 218 logged decisions led to orders. The replay also reproduced 203 decisions with no order. An independent calculation matched 285 learned model values within the specified tolerance. Funding made the largest contribution to both primary short targets.

The clock credited 3.975 hours out of 720. The primary account showed +$11.17 across two open positions, before future exit costs. No primary position had closed. All fills preceded two-sided capture, so the original imbalance inputs cannot be independently verified for those fills. The replay checked both sides of the book for the last three observations. This result leaves the release decision unchanged.

## Position statement at 21:24 UTC

The [earlier saved dashboard](../reports/PositionSnapshot.html) and [position statement](../evidence/position-statement.json) use the same paper checkpoint from 20 December 2026 at 21:24:38 UTC. The primary account had two open shorts, BTC at +$1.50 and ETH at −$0.28, after funding, fees and slippage. The combined marked result of +$1.22 excludes future exit costs. No position in that account had closed. This observation establishes accounting consistency only.

The independent audit reproduced all 783 ledger records across the ten BTC/ETH accounts, including the [100 subsequent records](../evidence/position-events.json.gz) since the earlier checkpoint. It verified 3.644 hours from the start, with no gaps. The dashboard reload preserved the preceding ledger hash and frozen policy. Use `python3 core/position_replay.py` to reproduce the recorded statement offline. The running account continues beyond that observation.

## Earlier test of the leading funding benchmark

Atlas fixed the seven-day funding spread and eight controls before collecting previously unused history for the eight contracts from the [trend study](TREND.md). The strategy had earned 6.66% on the later 104 weeks. On the earlier 39 weeks it **lost 7.33%**, with a Sharpe ratio of −1.81 and a drawdown of 8.56%. Price movements cost $750.26 and execution cost $35.30. Funding contributed $53.01. The risk stop prevented 22 further rebalances. Each of eight reruns that omitted one market lost money.

The [interactive report](../reports/Spread.html) compares every weekly allocation, both risk events, the stress scenarios and the controls. The [study record](SPREAD.md) documents the calendar, data quality, timing comparison, costs, uncertainty and replay commands. No strategy was promoted.
