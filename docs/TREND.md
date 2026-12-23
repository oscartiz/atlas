# Shorting downtrends on eight reserved markets

**Keep the strategy in research.** The simulated account gained **$501.49 on $10,000** after trading costs and funding, averaging **$9.29 per completed position**. Seven of nine requirements passed. A simple funding spread had better risk-adjusted performance, and the data do not establish a reliable advantage over any of the ten references.

[Explore 104 weekly decisions](../reports/Trend.html) · [Read the fixed transfer plan](../evidence/residual-transfer-plan.json) · [Inspect the result](../evidence/residual-transfer.json)

**Follow-up on the leading benchmark.** The seven-day funding spread lost 7.33% on a [separate earlier period](SPREAD.md) for these eight contracts. It earned positive funding and lost substantially more on price movements. The [weekly replay](../reports/Spread.html) shows the two stops and the effect of omitting each market.

The eight contracts were held out of the strategy search. The calendar and the BTC filter were already known. The result measures transfer to different instruments over the same 728 days. It provides no new elapsed paper time.

## Results after costs

| Strategy | Total return | Annualized Sharpe | Max drawdown | Closed positions |
| --- | ---: | ---: | ---: | ---: |
| Downtrends only | +5.01% | 0.55 | 6.34% | 54 |
| Same strategy at doubled costs | +4.66% | 0.52 | 6.41% | 54 |
| Same strategy four hours later | +4.92% | 0.54 | 6.24% | 54 |
| Seven-day funding spread | +6.66% | 1.07 | 2.89% | 207 |
| Always short with volatility sizing | +4.00% | 0.36 | 7.74% | 34 |
| Two-sided volatility-weighted trend | +3.61% | 0.36 | 7.27% | 105 |
| Equal weights on downtrends | +0.99% | 0.13 | 8.06% | 18 |
| Cash | 0.00% | 0.00 | 0.00% | 0 |

The 54 positions included 28 winners. Price changes contributed $465.79 and funding added $69.32. Fees cost $10.43 and modeled slippage cost $23.18. Totals use unrounded amounts. The independent ledger matched 357 simulated fills, 65,164 hourly position settlements and 9,093 equity marks. The largest equity discrepancy was below $0.000001.

- **Breadth.** The strategy proposed shorts in 83 of 104 weeks and reduced target sizes for volatility in 62 weeks. Its mean target gross exposure was 4.97%. STX met the liquidity test twice and never qualified for a short. Seven contracts actually traded.
- **Concentration.** Subtracting the best position, a CRV short, left $400.26. Eight fresh simulations each removed a different contract, recomputed the allocations and returned between +3.62% and +5.86%. The lowest result came from omitting kPEPE. Removing STX left the total unchanged.
- **Stability.** Consecutive 26-week returns were +3.22%, +0.11%, −0.50% and +2.13%. The path triggered no daily loss or drawdown stop. The within-bar range diagnostic reached 6.48% drawdown. Peak marked gross exposure was $1,198.55. The largest simulated order used 0.50% of the full four-hour bar volume, which gives no assurance of available liquidity at the instant of execution.

### Why the strategy failed

The model beat nine of ten references on Sharpe. The funding spread bought the two eligible contracts with the lowest trailing seven-day funding and shorted the two with the highest. It earned $666.00, with **$799.03 in price gains**, $60.56 of funding and $193.58 in costs. Price exposure contributed most of the profit. On development data this same benchmark earned only $207.07, and subtracting its best position left a $140.82 loss. Its lead here gives no approval to replace the selected strategy.

Across 24,000 paired circular resamples of 28-day blocks, all ten adjusted lower bounds on the model’s mean daily excess return were negative. The one-sided 5% tail probability was divided by ten. Against cash, average daily return was +0.701 bp and the lower bound was −1.474 bp. Against the funding spread, daily excess was −0.197 bp and the lower bound was −2.611 bp. One basis point is 0.01 percentage points. The resampling method depends on the observed market environment and does not adjust for every prior research decision.

**Additional benchmark tests.** After seeing the result, Atlas repeated both sensitivities for every benchmark on both groups. The funding spread kept its Sharpe lead at twice the fees and slippage, earning +4.71% with a Sharpe of 0.76. With weekly fills delayed by four hours, it earned +7.01% with a Sharpe of 1.12. These [40 additional simulations](../evidence/residual-sensitivity.json) did not change the primary decision.

## Did market selection help?

| Strategy | Return | Sharpe | BTC below trend, 51 weeks | BTC at or above trend, 53 weeks |
| --- | ---: | ---: | ---: | ---: |
| Downtrends only | +5.01% | 0.55 | +$491.82 | +$9.67 |
| Same weekly target across all eligible contracts | +4.58% | 0.51 | +$522.16 | −$63.80 |
| Fixed 6% short target across eligible contracts | +5.46% | 0.57 | +$447.70 | +$98.50 |

The BTC split compares its 20-day average with its 60-day average at the weekly cutoff. Shorting just the selected contracts added 0.43 percentage points against the exposure-matched basket. On the development sample that difference was −0.34 points. Varying the basket’s weekly exposure reduced the reserved return by 0.88 points versus a fixed 6% target. The two adjusted lower bounds were −0.088 and −0.964 bp per day. Both supplemental baskets use inverse volatility. Quantity rounding, minimum trades and controls can change actual exposure.

**The main risk is dependence on falling markets.** About 98% of the gain came in weeks when BTC’s shorter average was below its longer average. The selected strategy holds directional short exposure. Its results should be compared with simple short baskets in a genuinely new period before attributing the profit to forecasting skill.


## How Atlas selected the rule

1. The first model used a regularized regression on 56 days of returns to estimate each market’s sensitivity to BTC. It shorted weak residual returns and bought a BTC hedge. At 24% target gross exposure, the development replay lost **2.66%**, including costs and funding. It lost 3.48% with doubled costs and 2.35% when delayed. That failure informed the second design.
2. The [development search](../evidence/residual-search-plan.json) set a 12% target budget. It paired eight rules with and without a fitted BTC hedge. Each alternative used the same risk controls. It needed at least 20 completed positions, positive net returns in three simulations, no halt or exposure or total-volume violation, at least three profitable 26-week blocks, and a profit after removing its best position. Five qualified. Atlas chose the highest minimum Sharpe across the three paths, breaking ties by name.
3. **Downtrends only** won with a minimum annualized Sharpe of 1.04. The rule adapts position sizes to recent volatility. It has no fitted return predictor and no BTC hedge. The [selection record](../evidence/residual-selection.json) retains all alternatives, the initial failure and the controls. The [development replay](../evidence/residual-development.json) returned +8.70% after costs, with 1.09 Sharpe, 5.40% maximum drawdown and $14.75 per closed position. Equal weights on the same trend signal earned +11.47% with 1.04 Sharpe. All ten adjusted lower bounds were negative.
4. The [transfer plan](../evidence/residual-transfer-plan.json) fixed one candidate, eight reserved contracts, ten controls and nine requirements before downloading these contracts’ histories. No parameter changed after evaluating the reserved sample. The strategy remains separate from the active paper accounts.

### Dates and data

The development sample consists of ATOM, DYDX, AVAX, BNB, APE, OP, LTC and ARB. The next eight [native metadata slots](../evidence/residual-markets.json) supplied DOGE, INJ, SUI, kPEPE, CRV, LDO, LINK and STX. Both groups use BTC as a liquidity check and benchmark input. Using contracts active at the research date can favor survivors. Common dates and correlated markets limit independence. A new test on future observations is necessary before drawing conclusions about persistence.

The 70-day warmup begins on 13 October 2024. The 728 daily returns run from 22 December 2024 through 19 December 2026, with the final valuation and exit at 00:00 UTC on 20 December. The [coverage record](../evidence/residual-coverage.json) checks complete four-hour [candles](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) and hourly [funding rates](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals). Funding starts seven days before evaluation. Each reserved market requires 4,788 candles and 17,640 hourly settlements. BTC comes from the earlier study. Missing hours or substituted assets invalidate the replay.

### Decision clock and costs

- Every Sunday at 00:00 UTC, use the preceding 60 completed daily closes. Require BTC and at least four other contracts to average at least $2 million per day in estimated turnover over seven days, measured as four-hour closing price times base volume.
- Assign each eligible contract a share of the 12% budget proportional to the inverse of its 56-day sample volatility of daily log returns. Floor individual daily volatility at 1.5%. Short only contracts whose 20-day mean price is below their 60-day mean. Leave unused shares in cash. Scale down if fitted daily portfolio volatility exceeds 0.30%.
- At 04:00 UTC, use 99.5% of simulated equity for sizing, round quantities down to the contract increment, reduce positions before increasing and skip increases below $12. One sensitivity moves weekly decisions to the 08:00 opening reference while preserving the information cutoff. Terminal positions close with costs.
- Each fill pays a simulated [taker fee](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) of 4.5 bp plus 10 bp of adverse slippage. The doubled-cost path uses 9 bp and 20 bp per fill. Each [hourly funding payment](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding) uses the position held into settlement. Historical oracle prices are absent, so the simulator approximates funding notional with the four-hour perpetual close. That price can follow the payment hour. No weekly order uses that bar before its close.
- At four-hour opens and closes and after fills, the simulator checks a 2% UTC daily loss trigger and a persistent 8% drawdown halt. A required reduction carries across midnight. Gross exposure is limited to the lesser of $4,600 and 0.50 times equity, with 25% per instrument and $2,400 per order. Gaps and trading costs can carry losses past a threshold. The range diagnostic combines adverse extremes that may never have occurred simultaneously.
- A position counts once when it returns to flat. Resizing is part of the same position. Annualized Sharpe uses mean daily simple return divided by its sample standard deviation, times √365, and a zero cash rate. A constant cash series has Sharpe zero by convention. Benchmarks keep their risk stops. A halted benchmark holds cash after closing.

### Public depth check

Between 20:17 and 20:25 UTC on 20 December, six samples per market tested simulated $150 and $600 purchases and sales. At both sizes, 46 of 48 observation pairs passed depth, freshness and spread checks. Two STX pairs exceeded the 5 bp spread limit. Every usable pair stayed within 10 bp per side before fees, including delayed quotes measured from the original midpoint. Actual exchange timestamps were 4.30 to 5.46 seconds apart. Median immediate round-trip cost including fees was 12.38 bp at $150 and 12.83 bp at $600. These measurements come from the same books at both sizes.

The [book observations](../evidence/residual-books.json.gz) and [calculations](../evidence/residual-depth.json) describe a brief interval. They do not establish the cost of filling a historical order. No order was sent. Historical depth, matching priority, exact oracle prices, open interest and liquidation history are unavailable in the replay.

### Audit record

On 20 December 2026 UTC, Atlas saved the search at 20:12:42, the winner at 20:12:55 and the transfer plan at 20:14:18. The [first scoring implementation](../evidence/residual-score-lock.json) was recorded at 20:16:30 during collection. A development replay then found a mismatch smaller than $0.0000000003 when two equivalent calculations subtracted the best trade. The [amendment at 20:17:55](../evidence/residual-score-amendment.json) requires exact equality using the same formula and agreement within $0.000001 with the independent decimal cash calculation. A syntax-tree comparison checks that the transfer computations match the [archived original](../evidence/residual-score-initial.txt). No signals, controls or pass criteria changed.

The [additional exposure comparisons](../evidence/residual-attribution-plan.json) were specified at 20:20:25 after examining development results, while the reserved data were still being collected. They have no vote in the primary decision. Atlas completed the reserved dataset at 20:28:49 and saved the primary result at 20:29:27. All timestamps and file digests are local records without independent attestation.

The [market data](../evidence/residual-markets.json.gz), [weekly decisions and candidate events](../evidence/residual-events.json.gz), [scores](../evidence/residual-transfer.json) and [exposure comparisons](../evidence/residual-attribution.json) support offline replay. A separate reader checks timing, positions, fills, risk controls and funding against the price bars. A decimal ledger reconstructs cash. The dashboard also reconciles every market’s weekly contribution to the change in total equity.

Run these commands from the Atlas directory to verify the stored evidence and regenerate the interactive report. The commands below do not fetch data or place orders.

```sh
python3 -B research/residual/residual_search.py
python3 -B research/residual/residual_transfer.py
python3 -B research/residual/residual_score.py development
python3 -B research/residual/residual_score.py
python3 -B research/residual/residual_core/attribution.py
python3 -B research/residual/residual_depth.py
python3 -B research/residual/residual_sensitivity.py
python3 -B research/residual/residual_page.py
```
