# Does buying Bitcoin improve the short basket?

**Keep this strategy out of the running accounts.** On a simulated $10,000 account, the fitted hedge reduced maximum drawdown from 5.05% to 2.56% and left just **$7.36** in profit over 104 weeks. The same short targets without Bitcoin earned **$171.32**. Doubling trading costs pushed the hedge into a loss. The test failed on performance, data quality and practical execution.

[Interactive comparison](../reports/Factor.html) · [Registered results](../evidence/factor-result.json) · [Account reconciliation](../evidence/factor-attribution.json) · [Execution report](../evidence/factor-liquidity.json)

## The return depended on market direction

The 728 days from 22 December 2024 through 19 December 2026 overlap previous research. This is an instrument transfer test. **All returns are diagnostic.** Three reported rates and a separate settlement delay disqualified statistical inference. Current listings also introduce survivor bias.

The fitted portfolio ranked ninth of 15 by annualized Sharpe. Four of eleven registered conditions passed, six failed and one was withheld. No alternative was promoted on the basis of this ranking.

| Strategy | Net return | Sharpe | Max drawdown | Daily BTC sensitivity |
| --- | ---: | ---: | ---: | ---: |
| Fixed 6% short | +5.75% | 0.590 | 5.39% | −0.0664 |
| Equal weights on majority | +2.43% | 0.317 | 7.19% | −0.0473 |
| Matched short | +1.71% | 0.299 | 5.05% | −0.0346 |
| Dollar hedge | +1.24% | 0.229 | 4.70% | −0.0189 |
| **Fitted hedge** | **+0.07%** | **0.029** | **2.56%** | **+0.0012** |
| Cash | 0.00% | 0.000 | 0.00% | 0.0000 |
| Always hedged | −0.42% | −0.062 | 4.33% | −0.0006 |

On the 368 days Bitcoin fell, the matched short earned $2,285.93. It lost $2,114.61 on the 360 days Bitcoin rose. The fitted account earned $111.70 on the down days and lost $104.35 on the up days. Its annualized volatility was 1.92%, versus 3.00% for the matched short. The average of each account’s 37 worst daily returns improved from −0.412% to −0.287%. Grouping days by the realized direction of Bitcoin describes the outcome. The direction was unknown when the trades were placed.

The [development run](../evidence/factor-development.json) on eight previously studied contracts had already shown the same trade-off in returns. The hedged account lost 0.68% while the matched short earned 7.59%. The allocation formula stayed fixed.

## Where the $7.36 came from

| Base case, USD | Short positions | Long Bitcoin | Combined |
| --- | ---: | ---: | ---: |
| Price changes | +173.30 | −78.34 | +94.96 |
| Funding | +19.25 | −65.95 | −46.70 |
| Fees | −5.83 | −6.86 | −12.69 |
| Slippage | −12.95 | −15.25 | −28.20 |
| **Net** | **+173.76** | **−166.40** | **+7.36** |

The short positions inside the fitted account earned $2.44 more than the standalone matched shorts because quantities depend on each account’s balance. After the $166.40 Bitcoin loss, the fitted account trailed by $163.96. All totals use unrounded amounts.

Of 104 weekly decisions, 23 failed liquidity checks, 33 lacked a strict majority and 48 produced targets. The last target was on 30 August 2026. The base replay reconciled 302 fills, 54,264 position funding events and 9,038 equity marks. Maximum gross exposure reached $1,969.91. No daily loss stop, persistent halt or exposure breach occurred in the three fitted simulations. Combining the most adverse intrabar prices produced a 3.04% drawdown estimate. Those extremes may have occurred at different times.

| Assumption | Fitted net profit | Fitted Sharpe | Matched net profit |
| --- | ---: | ---: | ---: |
| Base | +$7.36 | 0.029 | +$171.32 |
| Double fees and slippage | −$33.32 | −0.077 | +$151.55 |
| Rebalance four hours later | +$29.94 | 0.088 | +$172.16 |

Mean net profit was $0.115 across 64 completed positions. Removing the best one, a Bitcoin position worth $86.46, left a **$79.11 loss**. Only two of the four 26-week periods made money. The four returns were +1.18%, −0.62%, −0.67% and +0.21%. Rebuilding the full strategy without FIL or without kBONK led to losses of 0.10% and 0.07%, respectively. The other six omission runs were positive.

## Why the statistical test was withheld

The [download](../evidence/factor-markets.json.gz) contained every scheduled observation for the eight new markets, with 38,304 four-hour bars and 141,120 hourly rates. Across the eight selected names, the daily data used for selection also matched all 224 daily closes and aggregated volumes rebuilt from four-hour bars to a relative tolerance of one part in a billion.

- **Funding amounts.** At 12:00, 13:00 and 14:00 UTC on 17 February 2026, JTO showed −0.79228679%, −0.83982517% and −0.60222868%. All exceed the [documented hourly cap](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding) of 0.50% in magnitude. The [daily connector](../evidence/factor-jto-daily.json) agrees with the hourly sum of −4.14080375% that day and with the other 735 UTC dates, including two partial days. The two responses may share an upstream source. Neither establishes what an actual account paid.
- **Settlement times.** All eight markets reported the 10:00 UTC event of 19 July 2025 at 10:14:47.645. That exceeded the five-minute limit. The fitted portfolio was exposed at the time. The simulation uses the scheduled hour. There was no rebalance in that interval.
- **Decision timing.** On all 81 eligible Sundays, at least one final-hour rate carried a timestamp after the midnight label. The largest delay was 296 milliseconds. Removing that last observation from every market’s ranking changed none of the funding control’s targets. Using the three raw JTO rates also changed none. The fitted hedge uses only prices and volume to select and size its trades.

The base diagnostic replaces disputed rates with −0.50% and preserves the original values separately. The fitted account held no JTO at any disputed settlement. In every scenario its final return stayed the same when the three rates were replaced by zero or +0.50%. Holding inventory fixed and valuing funding at the corresponding intrabar extremes gave base net profits of $5.39 to $9.44. None of these checks overrides the data rule.

## Why the order book test produced no trades

Between 00:23:28 and 00:34:51 UTC on 21 December 2026, Atlas captured eight windows of four public observations on all nine markets. Nothing was missing. The simulation tested all 48 nonzero historical targets independently, each from flat with $9,950 of sizing equity. These tests reuse the same eight windows. They do not reconstruct historical orders or estimate live fill rates.

**All 384 combinations failed before an order could be sent.** Every active historical target included kBONK. Its observed best bid and ask were only $0.000001 apart, equivalent to 5.0416 to 5.0594 basis points at those prices. The configured limit was 5. JTO also exceeded the limit in seven windows, affecting another 126 checks within the same 384 baskets. The spread veto stayed in place. The simulated strategy did not reallocate or drop names to pass the test.

The initial screen also requires timely books, sufficient depth both ways inside a 10 basis point price limit and $12 per leg at the limit. Only after a pass could the simulator submit the fixed quantities against the following book, cancel unused amounts and try to close confirmed fills twice. Keeping 100%, 10% or 1% of future displayed depth made no difference because the first check blocked every basket. The 1,152 records are three treatments of 384 checks. There are no observed reversal costs or measured hedge mismatches.

The last historical Sunday had just two eligible names, ADA and NEAR. That week would have stayed flat before any spread check. A useful future execution study needs new signals and order books recorded together on the same dates.


## What was fixed before scoring

The [earlier short basket](BREADTH.md) performed best with equal weights. One explanation was that falling crypto prices rewarded almost any short position. This study tests whether buying Bitcoin against those shorts leaves enough relative performance to pay for the extra trading and funding.

The [strategy and universe rule](../evidence/factor-plan.json) were recorded on 21 December 2026 at 00:19:56 UTC, before the volume screen and evaluation download. The [market choices](../evidence/factor-selection.json) were recorded at 00:21:29. The [scoring code](../evidence/factor-lock.json) was fixed at 00:22:06, while the public download was running and before scoring. The [order book design](../evidence/factor-liquidity-plan.json) preceded the quote windows. The [receipt verifier](../evidence/factor-liquidity-lock.json) was fixed during quote collection. Local timestamps and hashes detect later changes against this copy. They provide no third-party timestamp guarantee.

**Selection.** Of the next 50 native market slots, numbered 50 through 99, 32 were active on the observation date. All 32 had 28 daily candles from 17 November through 14 December 2024. I ranked those markets by the sum of daily close times unit volume. The top eight were kBONK, TIA, WIF, NEAR, ADA, FIL, JTO and JUP. The last selected name had $143.9 million of estimated turnover, versus $137.0 million for the first excluded name, FET. No substitutions were allowed. Conditioning on current listings favors survivors. The eight alternative assets are new to this comparison. Bitcoin, the time period and the earlier strategy family had already been studied.

**Decision.** Each Sunday at 00:00 UTC the model inspects only the previous 60 days of prices and volume. A market qualifies with at least $2 million in daily turnover on average over seven days. Bitcoin and at least four alternatives must qualify. If the 20-day average is below the 60-day average for more than half the eligible alternatives, the model shorts all eligible alternatives equally. Bitcoin has no vote.

**Size.** A separate inverse-volatility reference uses 56 daily log returns, a 1.5% volatility floor per asset and a starting gross short of 12% of equity. It scales down if its trailing daily volatility exceeds 0.30%. The equal-weight strategy borrows this scale. Its own realized volatility can exceed 0.30%.

The fitted ratio is the slope from regressing the equally weighted alternative returns on Bitcoin returns, with an intercept, over the same 56 days. It stays between zero and two, with zero on a constant Bitcoin series. If the ratio is 1.4, a $100 short target calls for a $140 Bitcoin purchase. The strategy shrinks both sides together if combined target exposure exceeds 24%. A second implementation checks the slope using all 1,540 pairs of daily observations.

**Controls.** Matched short takes exactly the candidate’s short weights without buying Bitcoin. Dollar hedge adds a dollar of Bitcoin per short dollar before the fitted rule’s size adjustment. Always hedged ignores the vote while retaining the liquidity requirement. BTC leg trades the Bitcoin leg in its own account. Ten more accounts cover the [earlier majority portfolio and controls](BREADTH.md). Separate account balances, lot rounding, minimum order sizes and risk actions mean that two standalone accounts need not add up to the fitted account.

**Execution and costs.** Each simulated account starts at $10,000. Targets use 99.5% of equity, with quantities rounded toward zero. The first simulated execution is at the 04:00 UTC opening price, four hours after the weekly cutoff. Each fill pays a [4.5 basis point taker fee](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) and 10 basis points of adverse slippage. One stress case doubles both. The other independently defers execution to 08:00 UTC. Terminal positions close at the final mark.

The [public candles](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) and [funding histories](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals) are bundled. Each hourly payment uses the inventory held into settlement and the close of the enclosing four-hour candle. The [venue uses oracle prices](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding). This proxy can postdate a settlement by up to three hours. The simulation evaluates the account after the bar and never uses its close to submit an order earlier in that bar.

**Limits.** The ledger checks a 2% daily stop, an 8% persistent drawdown stop, gross exposure up to the lower of $4,600 and half of equity, 25% per market, $2,400 per order and a $12 minimum increase. It checks bar opens, closes and fills. The simulation can miss intrabar breaches, gaps, actual margin requirements and queue dynamics. These caps do not guarantee a maximum loss.

**Evidence.** Sharpe uses daily net simple returns including idle days, a zero cash rate and the square root of 365. Daily Bitcoin sensitivity is the fitted slope of those account returns on Bitcoin close-to-close returns over the whole test. The weekly ratio instead sizes trades from lagged asset returns. A completed position runs from the first fill to a return to zero in one instrument. Simultaneous positions are correlated.

On a complete, valid sample the study compares the candidate’s mean daily return with each control using 24,000 paired, circular 28-day block resamples. The one-sided lower percentile uses 0.05 divided by 14, with seed 643141. This adjustment applies only to these 14 comparisons. An incomplete original panel, a rate above the documented hourly cap in magnitude or a settlement timestamp over five minutes from the hour disqualifies inference. All 11 criteria must pass before the hypothesis merits further testing. No result can authorize live trading.

## Offline reproduction

From the folder containing this file, use Python 3.12 or later. The following commands check the included files without starting a worker, contacting a market, or writing to the installed account databases.

```sh
python3 -B research/factor/factor_data.py
python3 -B research/factor/factor_daily.py
python3 -B research/factor/factor_books.py
python3 -B research/factor/factor_score.py
python3 -B research/factor/factor_liquidity.py
python3 -B research/factor/factor_audit.py
python3 -B research/factor/factor_view.py check
python3 -B -m unittest tests.test_factor_ingest tests.test_factor_verify tests.test_factor_paths tests.test_factor_cash tests.test_factor_audit tests.test_factor_daily
```

The scoring script refits every decision and replays every account. The order simulator and an independent rational-arithmetic verifier check quantities, prices, timing, fees, cancellations and remaining inventory. The [attribution](../evidence/factor-attribution.json) rebuilds daily marked balances from fills and funding. The last command tests synthetic edge cases. All of these checks earn zero paper hours.

[Market screen](../evidence/factor-screen.json.gz) · [Four-hour bars and hourly rates](../evidence/factor-markets.json.gz) · [Coverage](../evidence/factor-coverage.json) · [Forecasts and account events](../evidence/factor-events.json.gz) · [Public books](../evidence/factor-books.json.gz) · [Order receipts](../evidence/factor-orders.json.gz)
