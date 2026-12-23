# Weekly relative value across eight Hyperliquid markets

**Keep the learned model out of production.** On 364 previously untested days for these eight markets, the model lost $179.32 per $10,000 account. It hit its drawdown halt on 14 October 2026. The simple funding strategy performed best, but one long ARB position earned more than its entire profit.

[Explore the 52 decisions and equity curves](../reports/Basket.html) · [Inspect the original design](../evidence/basket-design.json) · [Download the accounting results](../evidence/basket-results.json)

## Historical results after fees, execution cost and funding

| Portfolio | Net return | Annualized Sharpe | Max drawdown | Completed positions |
| --- | ---: | ---: | ---: | ---: |
| Weekly relative value | −1.79% | −0.19 | 8.08% | 58 |
| Same model at double costs | −2.84% | −0.33 | 8.10% | 58 |
| Seven-day funding spread | +8.36% | 0.95 | 6.74% | 94 |
| 28-day momentum spread | −6.53% | −1.12 | 8.42% | 67 |
| 20/60-day trend | −7.88% | −1.88 | 8.34% | 9 |
| Equal long | −4.57% | −0.89 | 8.21% | 10 |
| Cash | 0.00% | 0 by convention | 0.00% | 0 |

The model earned $29.58 of funding, lost $78.12 on reference price changes and incurred $40.59 in fees plus $90.19 in simulated execution costs. The resulting average was **−$3.09 per completed position**, with 23 profitable episodes out of 58. Its initial long and short allocations largely canceled broad market moves but retained substantial risk from individual assets. Attributing episode results by symbol gives +$927.17 for ARB, −$457.12 for BNB and −$412.35 for LTC. These are three components of the same portfolio.

Only three of eight checks passed. The data were complete, the strategy closed at least 20 episodes and all simulated quantities fit within total reported four-hour volume. The model failed the profitability, stress, risk stability, Sharpe and uncertainty checks. The adjusted lower bound on daily excess over cash was −0.066%, and every benchmark comparison also had a negative lower bound.

**Execution limitations.** Sixteen of the model's 181 traded asset-bars exceeded 1% of reported volume, with a maximum of 3.79%. The simulated dollar limit held at observed marks, with peak gross exposure of $4,016.28. A within-bar diagnostic combining adverse price extremes reached 8.50% drawdown. Delaying reductions triggered by opening gaps had no effect in this sample. These checks cannot establish actual fill quality.

### Forecast quality

The model proposed trades on 42 Sundays. Five other weeks failed the cost hurdle and five lacked agreement. The risk controls blocked nine scheduled decisions, including five proposed allocations. The portfolio therefore had 37 active weekly allocations. No resumed trading was credited after its October drawdown halt.

Of the 51 complete seven-day horizons, the mean rank correlation between forecasts and subsequent funding-adjusted returns was only **0.046**. With at least five of the seven fits in agreement, 19 of 41 spreads cleared the estimated 0.58% round-trip cost hurdle. With less agreement, 4 of 10 cleared it. The high-agreement mean spread was +1.39%, but fewer than half of those outcomes cleared costs. These hypothetical spreads hold each basket unchanged for a week, including decisions blocked by risk limits. They differ from executable portfolio returns.

### Why the winning benchmark needs another test

The seven-day funding spread gained **$836.23** after trading costs. An additional post-selection replay with doubled execution costs gained 6.10%. Its original result came from $898.42 of price movement and $153.26 of funding, less $66.86 in fees and $148.58 in estimated execution costs. The rule ranks contracts on funding, while most of its observed gain came from price changes.

A single long ARB episode from 9 August through 6 September 2026 contributed $1,082.26 after costs. Subtracting that episode's profit from the actual path leaves **−$246.03**. This arithmetic diagnostic leaves all other fills unchanged. Reranking and trading from scratch without ARB instead returned +2.37%. In eight separate leave-one-market-out replays, three lost money. Omitting AVAX or BNB took the return below −6%. The original benchmark's descriptive one-sided lower bound on mean daily return was −0.039%. These findings raise doubts about repeatability. [Review the concentration calculations](../evidence/funding-concentration.json).

## Testing the funding rule in an earlier period

The choice to retest the funding spread followed its first result. Before downloading any earlier observations, the new code reproduced all five simple portfolios' original weights across each of the 52 decision dates. The [follow-up protocol](../evidence/funding-transfer-plan.json) then locked the code and checks at 18:51:42 UTC on 20 December 2026. It permits one test of the same funding rule. It includes no new thresholds for choosing positions.

The new data cover an earlier period on the same contracts. Price history begins on 15 September 2024. The strategy uses the last seven days of funding before each decision. The evaluation starts on 24 November 2024 and ends on 8 June 2025 at 00:00 UTC, just as the original study's warmup begins. There is no shared bar or funding event. These dates overlap previous research on other assets, and the model choice came from the later study. This is a historical replication, with no claim that the selection could have been made in 2024.

**The funding result did not replicate.** In 196 days, price moves added $32.26 and funding added $70.64. Fees cost $37.20 and simulated slippage cost $82.67. Net P&L was −$16.97 on $10,000, or −$0.31 per closed position. Subtracting the best episode on the same path left −$395.78. The funding spread passed two of seven checks, covering data and sampled risk. It failed positive expectancy, doubled-cost profitability, benchmark leadership, adjusted lower bounds and concentration.

| Earlier portfolio | Net return | Annualized Sharpe | Max drawdown | Completed positions |
| --- | ---: | ---: | ---: | ---: |
| Seven-day funding spread | −0.17% | −0.01 | 6.56% | 54 |
| Funding spread at double costs | −1.37% | −0.32 | 7.02% | 54 |
| 20/60-day trend | +7.59% | 0.83 | 8.54% | 72 |
| 28-day momentum spread | −3.22% | −0.63 | 7.68% | 45 |
| Equal long | −4.84% | −0.72 | 8.46% | 45 |
| Cash | 0.00% | 0 by convention | 0.00% | 0 |

The trend portfolio gained money overall but also hit its persistent drawdown breaker. The funding portfolio's adverse within-bar diagnostic reached 8.22% while its marked drawdown stayed at 6.56%. The diagnostic combines potentially nonsimultaneous extremes and illustrates the uncertainty between marks. Twenty-two of its 149 traded asset-bars exceeded 1% participation. The largest reached 5.33% of the full four-hour volume.

The replication contains 12,768 price bars and 38,976 hourly funding records, with funding restricted to the necessary seven-day lookback and evaluation. An independent replay verified the cash flows of all six runs. The inference uses the same 14-day blocks and 12,000 draws, this time across four comparisons. All lower bounds were negative. The [earlier inputs](../evidence/funding-transfer-data.json.gz), [summary and audit](../evidence/funding-transfer.json) and [portfolio history](../evidence/funding-transfer-trace.json.gz) support replay.

## What was fixed for the original study

The hypothesis was that a model trained on relative performance could identify two perpetuals to buy and two to short each week, with enough separation to cover both sides of a round trip. Matching the initial long and short dollar amounts can reduce common market exposure. Differences in volatility and market sensitivity can still leave substantial directional risk.

The [study design](../evidence/basket-design.json) was saved at 18:40:11 UTC on 20 December 2026, before price collection. It fixes the universe, calendar, single learning approach, costs, benchmark set and comparison rules. The [implementation fingerprint](../evidence/basket-lock.json) was saved at 18:44:35 UTC, while the data collector was reporting coverage counts. The design and implementation were frozen at different times. Complete history was assembled after the implementation lock. No model returns were inspected before the lock. Local timestamps and hashes support reproducibility. They are not independently witnessed timestamps.

The eight contracts were the first eight active native perpetual slots in [Hyperliquid's metadata](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals) outside earlier Atlas studies. The research skipped BTC, ETH and SOL and the delisted MATIC contract among those early slots. Using current membership can favor markets that survived. The test covers **ATOM, DYDX, AVAX, BNB, APE, OP, LTC and ARB**. These instruments had no role in earlier Atlas selection. The dates overlap the earlier studies, so this measures transfer to other assets in a partly known market environment.

| Phase | UTC calendar | Purpose |
| --- | --- | --- |
| Initialization | 8 June 2025 to 21 December 2025 | 196 days of prior observations |
| Rolling historical evaluation | 21 December 2025 to 20 December 2026 | 364 daily returns, 52 Sunday decisions |
| Last forecast outcome | 13 December 2026 at 04:00 to the end of available history | Included in portfolio accounting. Excluded from full seven-day prediction statistics. |

The historical windows exclude the ending timestamp. Each funding payment belongs to the quantity held into its settlement time, including the final boundary. The [coverage report](../evidence/basket-coverage.json) checks four-hour [candles](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint), their OHLC ranges and every hourly [funding record](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals). The collector records missing funding explicitly. Evaluation stops on any missing hour. The data do not contain historical order books, borrow rates, liquidations or actual oracle observations.

## How the model makes a decision

1. Every Sunday, form features from observations through 00:00 UTC. The model uses two-day reversal, 28-day momentum and volatility, relative turnover, recent funding and two interaction terms. Feature values are standardized across the eight markets and clipped. Contracts below $1 million of estimated average daily turnover over seven days are excluded from allocation.
2. Fit seven pooled ridge regressions. Each uses 20 nonoverlapping weeks for all eight markets. The seven starting weekdays differ. Predict the next seven days' return relative to the basket after funding. Use fully matured weekly labels ending at least 20 hours before the forecast cutoff. Clip the relative training target at ±25%. Individual fits share underlying observations.
3. Rank eligible assets by their median predicted return. Propose longs in the top two and shorts in the bottom two. The predicted difference must exceed 0.58 percentage points. At least five of seven fits must also clear that hurdle for the same proposed trades. Fewer than four eligible assets or a tie at the allocation boundary leaves the model flat. Agreement counts measure consistency across training calendars. They have no probability interpretation.
4. At the 04:00 opening reference, target 7.5% of buffered equity for each of four legs. Reduce first, split any reversal at zero, round to the asset's [quantity increment](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size) and suppress increases below $12. A 0.5% equity buffer leaves room for cost and rounding. No entry is scheduled between weekly decisions.
5. Mark inventory at every four-hour opening and close and after fills. Sampled loss limits are 2% per UTC day and 8% from peak equity. The drawdown halt persists. A required reduction survives midnight. A reduction above $2,400 is split across fresh observations. An exposure breach initiates an exit. Hard limits are $4,600 gross, 0.50 times equity and 25% of equity per instrument. All remaining quantities close at the final reference with costs.

## Costs, controls and uncertainty

The execution model charges a [taker fee](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) of 4.5 basis points and assumes 10 basis points of adverse execution per side. The 0.58 percentage point hurdle is the combined long and short round-trip estimate. Actual fees depend on the account and venue rules. The stress simulation doubles both fees and slippage and recomputes positions and stops. [Hourly funding](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding) uses the closing perpetual price of its enclosing four-hour bar as an ex-post price proxy. No decision trades on that proxy before the close.

There are five fixed references. Cash earns zero. Equal long rebalances equally across eligible contracts. The trend control buys or shorts each eligible contract according to the sign of its 20-day versus 60-day moving average difference. The 28-day momentum strategy buys two winners and shorts two losers. The funding rule buys the two markets with the lowest seven-day funding and shorts the two with the highest. All active controls share the candidate's gross budget, cost assumptions, observation clock, sizing buffer and risk stops. An early risk halt can keep an otherwise strong benchmark flat.

The simulation assumes immediate fills around reference prices. A newly observed opening gap can trigger an exit using that same reference. A separate sensitivity delays those gap exits by one four-hour bar. Another check compares aggregate simulated size with actual bar volume after the simulation. It identifies impossible volume and reports fills above 1% participation. Whole-bar volume cannot establish instantaneous liquidity. A further conservative diagnostic combines the worst prices for different positions within each bar. Those extremes need not have occurred together.

The Sharpe calculation uses daily net returns, a zero cash rate and a square-root-of-365 multiplier. Daily excess returns pair each strategy with the model on identical dates. One-sided lower bounds use 12,000 circular block-bootstrap samples with 14-day blocks. The 5% tail is divided over five comparisons, giving 1% per test. This adjustment only addresses the current study. Earlier hypotheses and overlapping crypto regimes introduce additional selection uncertainty. Position episodes overlap, so a count of closed positions overstates the number of independent opportunities.

## Reproduce offline

From the Atlas source directory, run the following checks. They use the saved public market data. None needs a wallet or API key.

```sh
python3 research/basket/basket_data.py
python3 research/basket/basket_study.py
python3 research/basket/basket_diagnostics.py
python3 research/funding/funding_concentration.py
python3 research/funding/funding_transfer.py
python3 research/basket/basket_page.py
```

The study verifies the design, implementation and data fingerprints, then reconstructs the model, five references, double-cost path and delayed-gap sensitivity. An independent decimal calculation checks each replay's balances, fills, funding, quantity precision, drawdown and terminal equity. The [full result](../evidence/basket-results.json), [decision and execution trace](../evidence/basket-trace.json.gz), [position breakdown](../evidence/basket-diagnostics.json) and [compressed source history](../evidence/basket-history.json.gz) are included. The research code has no exchange order route or automatic promotion path.
