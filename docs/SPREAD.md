# Did the seven-day funding spread hold up?

**No.** The simulated account lost **$732.56 on $10,000** across 39 weeks of previously untested dates for these eight contracts. The annualized Sharpe ratio was −1.81. A persistent drawdown stop ended trading on 4 March 2024. The strategy passed two of ten requirements, complete data and at least 20 closed positions.

[Explore weekly positions and costs](../reports/Spread.html) · [Inspect the registered plan](../evidence/spread-plan.json) · [See all results and ledger checks](../evidence/spread-result.json)

The [follow-up test](LEG_RISK.md) asks whether exiting after a $50 loss on any position would have helped. It reduced the kPEPE loss. On another eight contracts, it delivered less return and more drawdown than halving the original targets.

### Where the loss came from

The spread earned **$53.01 in funding**. Price moves cost **$750.26**, fees cost $10.96 and modeled slippage cost $24.35. Twenty-one of the 38 completed positions made money, yet mean P&L was **−$19.28 per position**. Dollar totals use unrounded values.

- On 18 February the strategy began a kPEPE short. It retained a short at the following rebalance. During the week starting 25 February alone, that position lost $511.31 net. The account reached its daily loss trigger on 1 March at 16:00 UTC. The full position closed at a $540.64 loss, including $21.87 of funding earned.
- The weekly rule qualified again on 3 March. The second kPEPE short lost $189.76 before the persistent halt on 4 March at 08:00 UTC. The two positions together lost $730.40. Other kPEPE trades offset part of that loss, bringing the market's full contribution to −$617.75.
- Excluding kPEPE and recomputing the allocation from scratch still lost **3.17%**. Each of the eight simulations that left out one contract lost money. Removing SUI produced the largest loss, 8.48%.

The 2% daily and 8% drawdown limits are exit triggers. The observed maximum drawdown was **8.56%**. Price moves between observations and liquidation costs can push losses past the trigger. The diagnostic that combines the adverse extremes within each candle reached 8.90%.

### Results under the registered execution assumptions

| Policy | Net return | Annualized Sharpe | Drawdown | Positions | Halted |
| --- | ---: | ---: | ---: | ---: | --- |
| Funding spread | −7.33% | −1.81 | 8.56% | 38 | Yes |
| Funding spread at double costs | −7.01% | −1.74 | 8.06% | 38 | Yes |
| Funding spread at 16:00 UTC | −6.72% | −1.67 | 8.24% | 38 | Yes |
| Reversed funding | +7.21% | 1.31 | 4.39% | 70 | No |
| Simple trend | +2.54% | 0.46 | 5.30% | 61 | No |
| Long BTC | +2.36% | 0.52 | 4.38% | 2 | No |
| Equal long | +2.11% | 0.35 | 8.25% | 27 | Yes |
| Cash | 0.00% | 0.00 | 0.00% | 0 | No |
| Downtrends only | −0.46% | −0.10 | 5.15% | 30 | No |
| Equal short | −6.61% | −1.64 | 8.41% | 20 | Yes |
| Weekly reversal | −7.61% | −1.83 | 8.28% | 45 | Yes |

Double costs led to a slightly smaller loss because that account halted eight hours earlier, at 00:00 UTC on 4 March. The later-entry simulation halted on 8 March. Each path paid its own costs and carried its own positions. All three halted.

**Reversing the signal also lacks reliable support.** The opposite rule made $721.02 but one long kPEPE episode earned $884.53. Subtracting it from that path leaves a $163.51 loss. This control was not the registered candidate. Selecting it now would reuse the same outcomes.

### Validation decision

Across consecutive 13-week periods the spread returned +1.09%, −8.32% and 0.00%. Two weekly cutoffs failed the liquidity requirement, and the drawdown stop blocked the final 22 rebalances. The account held positions after 15 rebalances. Seven of those holding periods were profitable. The adjusted lower bound on mean daily excess return was negative against all eight controls. Against cash the mean was −2.744 basis points per day with a lower bound of −11.254.

Atlas registered the specification on **20 December 2026 at 21:04:19 UTC** before fetching the new data. Collection finished at 21:10:47 and the result was saved at 21:11:00. The eight contracts supplied 8,064 candles and 53,760 funding observations. The previously stored BTC history added 1,008 candles and 6,720 funding records. All nine histories were complete over the required period.

The independent reader checked 97 fills, 9,344 hourly position settlements and 1,735 equity marks on the base path. The largest difference in the decimal cash check was below $0.000001. No simulated order exceeded 1% of the total volume of its enclosing candle. That comparison cannot guarantee instantaneous fill quality.

The study changes no operational model or risk setting and adds zero hours to the running trial.


## What the experiment can establish

The seven-day spread led a [later comparison](TREND.md) on the same eight instruments. That observation motivated this replication. The new instrument histories predate the original evaluation. The study uses DOGE, INJ, SUI, kPEPE, CRV, LDO, LINK and STX. BTC supplies a liquidity check and a separate control. Atlas had already used those BTC dates for a different test.

The historical market list includes survivors. Other crypto research covered some of these dates, and the strategy was selected with knowledge of later prices. This test measures whether the result repeats on a different interval for these contracts. It cannot establish the return a trader could have achieved by choosing the strategy in 2023.

### Calendar and information available

- The [registered plan](../evidence/spread-plan.json) fixes 39 Sunday decisions. The warmup begins 10 September 2023. The first forecast uses data through midnight UTC on 12 November. The last valuation is at midnight on 11 August 2024. This interval ends before a known gap in the earlier BTC funding history. Dates do not overlap the prior funding and trend simulations for these markets.
- At midnight UTC each Sunday, check trailing seven-day average dollar turnover using the sum of close times volume divided by seven. BTC and at least four other contracts must average $2 million per day each. The strategy excludes BTC from the ranking.
- Sum the 168 hourly rates exactly as decimal values. Buy the two eligible markets with the lowest sum. Short the two with the highest sum. A tie across either cutoff leaves the account flat. The 3% per-leg target gives equal initial dollars to longs and shorts before quantity rounding and minimum order checks. Positions can still have different market sensitivities.
- Simulated orders use the 08:00 UTC opening reference, with separate replays at 16:00 and at doubled costs. The final holding period ends at midnight and includes exit costs. Every book starts at $10,000. The cost model uses a [4.5 bp taker fee](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) plus an assumed 10 bp of slippage per fill. The stress case doubles both and recomputes all positions and risk decisions.
- The simulator uses the position held into each [hourly funding payment](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding). The eight-hour closing price approximates oracle value, so a historical price can follow the payment within its bar. This proxy cannot inform an earlier decision. Historical books, queue priority and exact oracle prices are unavailable.
- Limits include 0.50 times equity or $4,600 gross exposure, whichever is smaller, 25% of equity per market and $2,400 per order. A 2% daily loss suspends trading for the day. An 8% drawdown halts trading for the rest of the test. Limits apply at opens, closes and fills. Gaps may exceed them. Combining adverse candle extremes provides a separate diagnostic that may combine prices observed at different times.

### Why the older data use eight-hour candles

The [public candle endpoint](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) retains only the latest 5,000 candles. Eight-hour bars cover the earlier interval. The [timing comparison](../evidence/spread-clock.json) first combined pairs of existing four-hour bars across all 104 later weeks. The resulting allocation matched every original target. Moving the entry from 04:00 to 08:00 UTC changed net return from +6.660% to +7.015%. At 08:00, the aggregated eight-hour path earned +7.014%. The difference was about $0.06 on $10,000. This comparison does not bound the effect of less frequent risk observations during the earlier market regime.

### Comparison and verification

The eight controls include cash, BTC, equal long and short baskets, a simple trend rule, the previously selected volatility-weighted short rule, seven-day price reversal and the opposite funding trade. All use the same timing, eligibility rule, costs and risk limits. The annualized Sharpe ratio uses the mean of daily net simple returns divided by their sample standard deviation and multiplied by √365, with a zero cash return. Cash receives zero by convention.

For each control, the test subtracts daily control returns from the spread's matching daily returns. It draws 24,000 circular resamples in 28-day blocks. The one-sided 5% tail is divided among eight comparisons. This correction applies within the study only. Positions overlap, so their count overstates independent evidence. Every omission reruns ranking, execution and risk checks from scratch.

The execution reader checks decisions, limits, costs and hourly inventory against recorded market bars. A separate decimal ledger verifies cash and marked equity. The [weekly breakdown](../evidence/spread-breakdown.json) follows held inventory across rebalance times and attributes mark changes, payments, fees and slippage to each contract. Per-week changes must match the corresponding opening and closing equity, and all contributions must agree with completed positions.

### Reproduce offline

Use Python 3.12 or later in the extracted source directory. The code checks the frozen inputs and decision records. These commands do not call the exchange or add trial hours.

```sh
python3 -B research/spread/spread_data.py
python3 -B research/spread/spread_study.py bridge
python3 -B research/spread/spread_study.py
python3 -B research/spread/spread_analysis.py
python3 -B research/spread/spread_page.py
python3 -B -m unittest tests.test_spread tests.test_spread_check tests.test_spread_analysis
```

The [market extract](../evidence/spread-history.json.gz) contains the bars and [published funding rates](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals). The [coverage record](../evidence/spread-coverage.json) identifies the input history. The [decision and event records](../evidence/spread-events.json.gz) include all three spread scenarios. Registrations and digests were recorded locally without an independent timestamping service.
