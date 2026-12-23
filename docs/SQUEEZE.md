# Why the short strategy stayed in cash

**Reject this candidate.** No week met the minimum liquidity requirement. The original test produced zero trades and cannot establish positive expectancy or benchmark outperformance. The separate analysis of the model’s saved forecasts also found that a rolling average predicted rallies more accurately.

[Explore the 52 weeks](../reports/Squeeze.html) · [Registered test](../evidence/squeeze-plan.json) · [Results](../evidence/squeeze-results.json) · [Additional forecast analysis](../evidence/squeeze-diagnostic.json)

## The fourth contract never qualified

Each week the portfolio needed at least four contracts with $2 million or more in mean daily turnover. Only one qualified in 18 weeks, two in 18 weeks and three in 16 weeks. The closest decision was **28 June 2026**. POPCAT, ranked fourth, averaged **$1,981,636 per day** and fell short by **$18,364**. The threshold and the required count stayed fixed throughout the study.

| Contract | Eligible weeks out of 52 | Highest seven-day average of daily turnover |
| --- | ---: | ---: |
| TAO | 52 | $78,588,022 |
| ONDO | 31 | $49,867,826 |
| ETHFI | 15 | $9,306,163 |
| EIGEN | 3 | $5,791,653 |
| POPCAT | 1 | $2,286,044 |
| BRETT | 0 | $1,652,950 |
| kFLOKI | 0 | $1,490,387 |
| GOAT | 0 | $801,992 |

Ranking by a prior month of turnover did not preserve enough active markets. POPCAT ranked first on the earlier screen with more than $21 million of mean daily turnover. It met the weekly minimum only once during the test. Future study designs should check whether the proposed universe can support the intended number of positions on separate development data before reserving a new evaluation sample.

## What happened to the accounts

All 13 policies shared the eligibility rule for this basket. All stayed at $10,000 in the base case, with doubled costs and with later execution. Each simulated account earned $0, paid $0 and had zero drawdown. **Profit per trade is undefined.** The reported Sharpe value of zero is a convention for constant balances. The paired return differences and all their bootstrap bounds were zero. The eight omission runs also stayed flat.

Two of eleven registered checks passed. Market data met the completeness and timing requirements. No risk breach occurred because there was no exposure. The remaining nine conditions were unmet, including the minimum of 20 completed positions and better risk-adjusted results than the controls. No benchmark or model was promoted. The 52-week simulation contributes zero hours to the paper trial.

## Separate diagnostic of the forecasts

The registered probability comparison required four eligible contracts. It therefore contains **zero scored observations**. After seeing that outcome, we checked the already saved forecasts against later prices using two broader samples. This check is exploratory. It leaves the original test and its failure unchanged. No trading rule was rerun with looser limits.

All eight instruments received weekly estimates throughout the 52 weeks. The last eight forecasts lack a full outcome interval, leaving 408 complete predictions. Of those, 100 met the individual turnover requirement. The Brier score is the mean squared difference between a probability and the outcome, coded as one for a rally and zero otherwise. Lower values are better.

| Sample | Completed forecasts | Rallies | Model Brier score | Rolling rate Brier score |
| --- | ---: | ---: | ---: | ---: |
| All contracts | 408 | 101 | 0.2004 | **0.1912** |
| Individually liquid contracts | 100 | 26 | 0.2094 | **0.1957** |

The model placed 47 calls at or above its one-third warning threshold. It predicted a 35.9% average rally probability in this group. Just five rallies occurred, or 10.6%. Among the 361 lower estimates, 96 rallied, or 26.6%. The warning group therefore had a lower observed rally frequency. The individually liquid subset showed a similar pattern but contained only ten warnings and one rally.

The data provide no reason to rely on these warnings. Market moves are correlated across contracts and the diagnostic was chosen after inspection. Reversing the signal or lowering the liquidity minimum would create a new hypothesis requiring fresh validation.

## Data integrity

The archive contains 26,544 four-hour candles and 71,232 hourly rates. No hourly rate exceeded the documented cap and the largest absolute settlement timestamp offset was 261 milliseconds. The separate daily downloads matched all 224 ranking candles on closing price and volume and all 4,424 later daily candles on opening, high, low and closing price. The audit preserves 671 numerical volume differences. The largest was 0.00000036 of one quantity increment and all matched after rounding to contract precision. The study used the original four-hour quantities without modification.

## What the test can establish

The [plan](../evidence/squeeze-plan.json) fixed the trading rule, failure criteria, cost scenarios and 12 references before any ranking candles were collected. The [contract list](../evidence/squeeze-selection.json) and [scoring code](../evidence/squeeze-lock.json) were then locked before the four-hour and hourly downloads. Hashes and timestamps are local records. They do not establish independent preregistration.

The screen used native slots 100–149 in a [metadata snapshot](../evidence/squeeze-universe.json). It excluded delisted contracts and ENA, already examined in the funding study. Of 36 active candidates, the top eight by total daily close times volume from 18 May through 14 June 2025 were POPCAT, TAO, ONDO, ETHFI, GOAT, EIGEN, BRETT and kFLOKI. No selected contract was replaced.

The new contracts test transfer across markets. The dates overlap earlier research. Current listing status creates survivorship bias and the contracts share broad market risk. The strategy trains on the panel’s own earlier prices and updates with mature outcomes during the test. The score measures sequential predictions on later observations. It cannot establish how the model would have performed on a market regime nobody had studied.

## How a weekly decision works

1. Every Sunday at 00 UTC, compute five indicators from 28 closed days. They measure the one-week and four-week price changes, daily volatility, the change in turnover and the largest daily log rise in the last week.
2. Label a prior instrument week as a rally if its 04 UTC opening price rose by at least 5% by the following Sunday at 04 UTC. The most recent training label ends 164 hours before the decision. One weekly interval is still incomplete and stays out. The training pool expands from 22 to 26 weeks and then rolls forward.
3. Find the 32 closest prior observations by squared distance in the five bounded indicators. Add the equivalent of 16 observations at the pooled rally rate and divide by 48. This shrinks estimates toward the recent base rate when neighbors happen to look unusually safe or risky. The [implementation](../research/squeeze/squeeze_core/model.py) defines the exact transformations and tie order.
4. Require four contracts with at least $2 million of average daily turnover over seven days. Divide a 12% short budget equally across eligible contracts. Leave each allocation in cash if the estimated probability is at least one third. No contract inherits the unused budget.
5. Simulate execution at 04 UTC. The same-gross comparison spreads the remaining weekly target over all liquid contracts. Rounding, minimum orders, market movements and risk exits can cause realized exposures to differ.

A rally here means a large rise between two opens. This label does not prove that forced buying or a liquidation caused the move. The model never sees funding when estimating probabilities. The existing funding-spread benchmark uses the seven-day settlement history through the Sunday cutoff.

## Costs and risk

Every account starts at $10,000. Simulated fills use a [base perpetual taker fee](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) of 4.5 basis points and an assumed 10 basis points of adverse slippage per side. A separate replay doubles both. Another moves execution to 08 UTC and keeps the original forecast. No order is sent. The [funding treatment](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding) applies each hourly rate to the inventory held into that settlement. The four-hour close substitutes for the historical oracle, which introduces valuation error.

The simulator rounds quantities down, applies a 99.5% sizing factor and uses a $12 minimum for increases. It limits gross exposure to the smaller of 0.5 times equity and $4,600, each instrument to 25% of equity and individual orders to $2,400. A 2% daily loss pauses trading and an 8% drawdown latches a stop. Positions close at the end, including fees and slippage. Four-hour price samples can miss intrabar breaches. A whole-bar volume check cannot prove immediate executable depth.

The Sharpe calculation annualizes the mean of all 364 net daily returns divided by their sample standard deviation using the square root of 365. Cash receives zero. The uncertainty test resamples the paired daily differences in circular 28-day blocks with 24,000 draws. A one-sided lower bound uses 5% divided by twelve for the comparisons in this study alone. This adjustment does not address prior experiments or selection on overlapping market dates.

## Verify the record

The [public candle interface](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) and [public perpetuals interface](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals) supplied the histories. The [download budget](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits) reserves capacity for operating workers. A separate daily query checks the selected markets against the turnover screen and six four-hour bars per day. Both queries share the same exchange source.

The [model checker](../research/squeeze/squeeze_check.py) independently reconstructs the timestamps, input vectors, training hashes, neighbor votes and target exposures. The [trade checker](../research/residual/residual_check.py) follows the bar clock and the [cash checker](../research/basket/basket_check.py) independently computes quantities and cash flows using decimal arithmetic. An [additional audit](../research/squeeze/squeeze_audit.py) verifies rally classifications, forecast coverage and the dollars attributable to sizing and selection.

Run the following offline from this directory with Python 3.14. The original study used Python 3.14.6. Replaying a published result checks it against the saved evidence. Changing a locked input stops verification.

```sh
python3 -B -m unittest tests.test_squeeze_check tests.test_squeeze_score tests.test_squeeze_diagnostic
python3 -B research/squeeze/squeeze_data.py
python3 -B research/squeeze/squeeze_score.py
python3 -B research/squeeze/squeeze_audit.py
python3 -B research/squeeze/squeeze_diagnostic.py
python3 -B research/squeeze/squeeze_view.py check
```

The [data receipt](../evidence/squeeze-coverage.json), [forecast and cash checks](../evidence/squeeze-audit.json) and [registered results](../evidence/squeeze-results.json) are readable JSON. The archive also contains compressed screening data, the original price and funding series, daily checks and the candidate’s complete decision and execution history. These files have no permission to alter the paper ledger or authorize live trading.
