# When most markets fall

**Decision · Keep this strategy out of the running accounts.** The model earned $929.39 after costs on a simulated $10,000 account. A simple equal split on the same signals earned $200.76 more and had a higher Sharpe ratio. Six disputed funding records separately disqualify the comparison. Seven of ten registered criteria passed, two failed and the statistical test was withheld.

[Explore the 104 weekly decisions](../reports/Breadth.html) · [Scored portfolios and checks](../evidence/breadth-results.json) · [Registered design](../evidence/breadth-plan.json)

## What the comparison tells us

The strategy sold a basket short when a majority of liquid contracts were in downtrends. Across the full period, waiting for a majority reduced maximum drawdown from 3.67% for the always-short comparison to 1.79%. Giving less weight to volatile markets reduced drawdown a little further than an equal split, at the expense of both return and Sharpe. **The hypothesis worth testing on future data is the timing rule.** Selecting equal weights on the strength of this result would reuse the evaluation data.

The eight markets reserved for this study were TRX, kSHIB, UNI, SEI, RUNE, ZRO, DOT and BANANA. The 728 days from 22 December 2024 through 19 December 2026 overlap earlier research. This tests transfer to different instruments during a familiar period. It supplies no independent evidence about future market regimes.

Of 104 Sundays, 56 lacked four sufficiently liquid markets. Of the remaining 48, 21 lacked a strict majority and 27 triggered a short target. Shifting that sequence of permissions around the 48 eligible dates gave 47 alternative timings. Four matched or beat the original Sharpe. Those shifts can borrow future information and serve only as a timing diagnostic.

| Portfolio | Net return | Annualized Sharpe | Max drawdown |
| --- | ---: | ---: | ---: |
| Equal weights on majority | +11.30% | 1.606 | 2.06% |
| **Majority short** | **+9.29%** | **1.574** | **1.79%** |
| Graded breadth | +7.18% | 1.552 | 1.64% |
| Downtrends only | +8.31% | 1.466 | 1.64% |
| Fixed six percent short | +7.41% | 1.216 | 2.17% |
| Always short | +8.91% | 1.135 | 3.67% |
| Simple trend | +9.36% | 0.935 | 4.02% |
| Funding spread | +2.76% | 0.500 | 4.02% |
| Cash | 0.00% | 0.000 | 0.00% |
| Equal long | −7.95% | −0.819 | 9.17% |

### Where the profit came from

Price moves contributed $978.08. Funding cost $10.20, fees $11.95 and modeled slippage $26.55. Totals use unrounded amounts. Across 63 closed positions the sample mean was **+$14.75 per position**. Many positions shared the same entry dates and market exposures. They do not represent 63 independent observations.

| Assumption | Model return | Model Sharpe | Model drawdown | Equal split return | Equal split Sharpe |
| --- | ---: | ---: | ---: | ---: | ---: |
| Base | +9.29% | 1.574 | 1.79% | +11.30% | 1.606 |
| Double fees and slippage | +8.89% | 1.510 | 1.92% | +10.90% | 1.551 |
| Entry at 08:00 UTC | +9.37% | 1.587 | 1.86% | +11.41% | 1.620 |

The four successive 26-week returns were +2.77%, +3.42%, −0.49% and +3.34%. Subtracting the most profitable position left $854.34. Rebuilding votes, weights and trades after omitting each market in turn produced returns from +4.24% without TRX to +9.69% without kSHIB. Excluding BANANA gave +9.36%.

An independent ledger reconciled 171 fills, 22,512 position funding payments and 8,907 equity marks. Peak gross exposure was $1,317.11. No daily loss or persistent drawdown stop fired. Applying the adverse intrabar extremes across markets gave an estimated 1.87% drawdown. Those extremes may have occurred at different times. One trade exceeded 1% of its four-hour volume, at 1.037%. The book checks below show why small volume fractions alone provide weak evidence of execution quality.


## Why this comparison cannot pass

The panel contains 38,304 four-hour candles and 141,120 hourly rates for all eight contracts. No required interval was missing. Six BANANA observations exceeded Hyperliquid’s [documented hourly funding cap](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding) of 0.50% in magnitude. The table shows the UTC date, reported hourly values and the sum of all 24 hours on that date.

| Date | Affected hours and reported rates | Daily sum |
| --- | --- | ---: |
| 11 Mar 2025 | 19:00 −0.566513% | −0.947973% |
| 28 Nov 2025 | 19:00 −0.723821% | −3.304495% |
| 24 Dec 2025 | 21:00 −0.548747%, 22:00 −1.644923%, 23:00 −0.959494% | −3.347726% |
| 7 Mar 2026 | 19:00 −0.558496% | −1.773451% |

The [daily connector response](../evidence/breadth-daily.json) agrees with the hourly sum on all 734 full UTC days between the two partial endpoints. The sources can share upstream data. Agreement does not establish the cash actually settled by the exchange or explain the conflict with the documentation. The original [reported values](../evidence/breadth-markets.json.gz) are preserved.

Under the registered rule, even one conflict makes this a **diagnostic only**. The main results use −0.50% at each of those hours. The candidate is also recalculated with each disputed payment set to zero and with all six set to +0.50%. The separate [exposure check](../evidence/breadth-funding.json) identifies positions at the affected hours and recomputes the funding benchmark’s ranking using all four rate treatments, including the raw values. It compares direct payments on unchanged quantities. This does not simulate the subsequent effects of an altered account balance.

The largest absolute difference between a reported timestamp and its scheduled hour was 14 minutes 47.645 seconds. The latest Sunday boundary rate was timestamped 296 milliseconds after midnight. The model uses completed prices and volume for its vote. Only the funding comparator needs those rates for selection. All scheduled entries occur at least four hours after the cutoff label.

None of the 30 simulated accounts across ten policies and three scenarios held BANANA at those six hours. All four weekly rankings whose lookback included a disputed rate stayed the same under every treatment. The candidate’s profit was identical in the three reruns of each scenario. The data rule still applies and all adjusted statistical bounds remain withheld.

Varying the funding price proxy over the corresponding candle ranges with the original positions fixed produced net profits between $928.02 and $931.02. The [execution analysis](../evidence/breadth-execution.json) records both extremes.

## Could the orders have filled?

**Only 69 of 150 basket checks passed.** The historical strategy opened or increased shorts in 25 weeks. I tested each week’s dollar sizes on six rounds of public order books. A basket passed when all requested increases met the spread, depth, size and freshness checks and both the sell and cover prices stayed within 10 basis points of the original midpoint on both snapshots. Five weekly baskets failed every round and only two passed all six.

| Outcome across individual increases | Count |
| --- | ---: |
| Passed all checks | 369 |
| Spread above 5 basis points | 99 |
| Price beyond 10 basis points | 36 |
| Total | 504 |

The [paired quote samples](../evidence/breadth-depth.json) ran from 23:00:09 to 23:07:47 UTC on 20 December 2026. Rounds were scheduled 90 seconds apart. The second download started after a two-second pause. Collection across markets took time. The quotes were reused across historical sizes, so the 150 comparisons cannot estimate a historical fill probability.

At each of the two fixed sizes ($150 and $600), 31 of 48 pairs passed the initial usability checks. The delayed sale and buyback both stayed within the allowance on 28 pairs. BANANA and RUNE exceeded the spread limit in every round. Skipping unavailable legs would change the portfolio risk and returns. A new study would need to define partial execution and recovery before trading.


## How the decision works

Every Sunday at 00:00 UTC the model checks seven days of closed candles. It estimates daily dollar volume as the weekly sum of closing price times traded units divided by seven. A contract needs $2 million per day to vote. If fewer than four qualify, the strategy targets cash. A tie also means cash.

Each eligible contract votes for a decline if its 20-day average close is below its 60-day average. When more than half vote for a decline, the account shorts **all** eligible contracts, including those above trend. This separates the timing of a broad short from choosing individual losers. BTC is a clock column required by the shared replay engine. It has no vote, no position and no influence on eligibility.

The model estimates each contract’s volatility from 56 daily log returns, using a minimum of 1.5%. It assigns smaller weights to more volatile contracts. The initial target totals 12% of equity. Applying those weights to the same 56 return vectors estimates the basket’s daily volatility, including cross-market dependence. When that estimate exceeds 0.30%, the model scales the basket down. Realized losses can exceed the forecast. This is a systematic benchmark discovered during development, with a fixed directional rule and a rolling risk estimate.

### Costs, risk and controls

The first simulated execution uses the 04:00 opening price, four hours after the signal cutoff. The later scenario uses 08:00. Each path starts from $10,000, applies a 0.995 sizing buffer and rounds toward zero to the market’s lot increment. Reductions precede increases. The simulator deducts [perpetual taker fees](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) of 4.5 basis points and assumes 10 basis points of adverse execution in each direction. Double costs means 9 and 20 basis points with portfolio decisions and sizes recalculated. The final exit is charged. Weekly resizes do not count as separate completed positions until inventory returns to zero.

[Hyperliquid funding](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding) uses an oracle price. Historical calculations approximate that with the close of the four-hour candle containing each settlement. The simulator applies hourly payments to the quantity held before that boundary. Interim funding does not affect a decision until the next observable mark. The sensitivity check varies the proxy over the candle range while keeping fills unchanged. An oracle can move outside those prices.

All accounts share a 2% daily loss trigger, a persistent 8% drawdown trigger, $4,600 gross exposure ceiling, 0.5× leverage ceiling, 25% per-market cap and $2,400 order maximum. These controls act at observed marks and fills. Gaps and intrabar prices can push losses past the triggers. Historical candle volume cannot establish the available depth at execution.

| Comparison | What changes |
| --- | --- |
| Always short | Same risk sizing, active at every liquid cutoff regardless of the vote. |
| Downtrends only | Only the declining markets receive their short allocations. |
| Graded breadth | Reduce the majority position in proportion to the vote margin. |
| Equal weights on majority | Same weekly gross target, split equally. |
| Fixed six percent short | Short an equal-weight basket at 6% gross when the volume requirement is met. |
| Equal long | Buy all qualifying markets at 12% gross. |
| Simple trend | Buy above-trend names and short declining ones with equal absolute weights. |
| Funding spread | Buy the two lowest seven-day funding totals and short the two highest, abstaining on boundary ties. |
| Cash | Zero interest, with Sharpe set to zero by convention. |

The acceptance test requires positive base profit and expectancy, 20 completed positions, profitable double-cost and delayed runs, three profitable 26-week periods, and positive profit after subtracting the best position. Each omission rerun must be profitable. The data must be complete and consistent. Candidate paths must avoid persistent halts, exposure breaches and simulated quantities beyond total traded volume in the bar.

Daily Sharpe uses the sample standard deviation and annualizes by √365. It must be positive and exceed all nine controls. On valid inputs the analysis also measures the paired daily return difference against each control. It resamples circular 28-day blocks 24,000 times with a fixed seed. Each one-sided lower bound uses a tail probability of 5% divided by nine and must exceed zero. The adjustment covers these nine comparisons. Earlier strategy selection, overlapping market periods and correlated assets still limit inference.

## Development history

The earlier [downtrend test](TREND.md) found that shorting only the declining contracts offered little improvement over holding a broad short. The new test asks whether the **number** of declining contracts helps decide when to enter. I first considered scaling the trade by the share of down votes minus the share of other votes. The binary majority comparison had higher Sharpe on both prior groups. I selected that simpler rule before downloading the reserved histories.

| Previously seen market group | Majority return | Majority Sharpe | Graded Sharpe | Always short Sharpe | Funding spread Sharpe |
| --- | ---: | ---: | ---: | ---: | ---: |
| ATOM group, 104 weeks | +8.86% | 1.12 | 0.87 | 0.79 | 0.37 |
| DOGE group, 104 weeks | +6.56% | 0.76 | 0.42 | 0.36 | 1.07 |
| ATOM group, earlier 39 weeks | −0.24% | −0.10 | 0.17 | −0.34 | 1.21 |
| DOGE group, earlier 39 weeks | +1.03% | 0.52 | 0.47 | −2.08 | −1.81 |

The [development groups](../evidence/breadth-development.json) contain ATOM, DYDX, AVAX, BNB, APE, OP, LTC and ARB in the first set, and DOGE, INJ, SUI, kPEPE, CRV, LDO, LINK and STX in the second. The [earlier checks](../evidence/breadth-earlier.json) cover 12 November 2023 through 11 August 2024 exclusive, using their original eight-hour data and 08:00 UTC fills. Their different time resolution limits direct comparison. None of these four results are new-market evidence.

### What was fixed before evaluation

The [registration](../evidence/breadth-plan.json) at 22:57:25 UTC on 20 December 2026 fixed the instrument selection, strategy, calendar, execution assumptions, comparisons and acceptance criteria before the first public price request. The [roster](../evidence/breadth-universe.json) takes the next eight currently active perpetuals after exchange index 36. It skips delisted names, introducing survivor bias. All dates overlap prior studies, so this is an instrument transfer within a known market period.

The [scoring implementation](../evidence/breadth-score-lock.json) was recorded at 22:59:40 UTC while collection was in progress. At 23:02:07 UTC a [reporting correction](../evidence/breadth-score-correction.json) separated the counts of checked forecasts from the pass criteria. Both were originally named `checks`, which would have prevented publication. The [original source](../evidence/breadth-score-initial.txt) is retained. The correction left the policy, calendar, benchmarks and calculations unchanged. These are local records with hashes and clock readings, without a third-party timestamp.

The first source date is 13 October 2024. [Public candles](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) cover the initial trend and risk estimates. The [hourly funding archive](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals) starts at 01:00 UTC on 15 December 2024 and retains the reported event timestamps. The [input report](../evidence/breadth-coverage.json) checks hourly ordering, gaps, rates, and boundary times. Exchange timestamps cannot prove when every observation would have been available in real time.

### Reproduction

From the source folder, run the following offline checks in order. The full scoring replay includes every cost case, omitted market and timing shift. It may take several minutes.

```sh
python3 -B research/breadth/breadth_data.py
python3 -B research/breadth/breadth_score.py known
python3 -B research/breadth/breadth_score.py
python3 -B research/breadth/breadth_funding.py
python3 -B research/breadth/breadth_depth.py
python3 -B research/breadth/breadth_execution.py
python3 -B research/breadth/breadth_view.py check
```

The independent forecast check rebuilds all market inputs and portfolio weights. The order replay validates each event against its candle and signal. A separate Decimal ledger reconstructs positions, hourly funding, fills, costs and equity. None of these commands accesses a wallet, submits an order, changes the running comparison or adds paper hours.
