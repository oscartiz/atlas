# How much spot can the hedge actually use?

**Keep the funding strategy in research.** With the order checks and a simulated fee in the received token, the HYPE forecast earned $230.33 on $10,000. The continuous hedge earned $234.55 with a higher Sharpe ratio. Across four transfer markets the forecast lost $129.98 on $40,000. The new calculation does not establish a trading advantage.

[Inspect individual orders and daily balances](../reports/HedgeCosts.html) · [Results by account](../evidence/hedge-cost.json) · [Compressed order and equity records](../evidence/hedge-orders.json.gz) · [HYPE paper transition](#the-operating-paper-worker)

## What the original calculation allowed

A trader can keep an existing position without incurring a new round of execution costs. Increasing it requires a new trade. The original implementation used the holding rule for both decisions. The forecast entry rule requires an expected edge above **43.75 basis points** and additional funding, volatility and market-quality checks. The recorded ETH forecast increased its spot position twice without reaching that threshold.

| ETH spot action in 2026, UTC | Original forecast | Revised execution |
| --- | ---: | --- |
| June 6 at 04:00 | Bought $515.69 at 31.75 bp expected edge | Kept the existing position |
| August 22 at 00:00 | Sold 0.0003 ETH worth $0.75 | Sold 0.0040 ETH worth $10.06 |
| November 14 at 04:00 | Bought $433.21 at 41.58 bp expected edge | Kept the existing position |

The duration-adjusted forecast also added $433.02 at 35.91 bp on November 14. These three increases appeared again under doubled costs. They represent three underlying decisions, with two cost assumptions each. The original continuous and trailing policies also modeled ETH spot sales of $2.77 and $0.50 on August 22. Hyperliquid documents a [minimum spot order value of ten quote units](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/error-responses). These are USDC markets. The small sales did not liquidate the entire holding.

The revised replay applies each policy's opening checks to increases. It rounds a necessary reduction up to a legal size, keeps the paired legs aligned and avoids leaving a subminimum remainder. A proposed reduction can therefore become larger. The historical calculation enforces a conservative $10 minimum on both legs and a $2,400 cap per leg per order. It fails if a requested close cannot be split into legal orders. The [integer planner](../research/hedge/hedge_precision.py) is checked against 7,560 small sale scenarios by exhaustive enumeration. In the original rules, the 1.25× reserve was based on the standard cost assumption. Stress paths hold the signal specification fixed and change the fees and slippage actually incurred.

## Paying fees in units of the purchased token

The API reports a [fee amount and fee token on fills](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint). The archived price histories contain no authenticated fills for these strategies. The fee currency and exact rounding on a particular account are unknown. **The token-fee case is a sensitivity test.** It uses a fee of seven basis points on spot and 4.5 on perpetuals per side, taken from the [base fee schedule](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees). The historical execution prices include four basis points of assumed spot slippage and two on perpetuals. Doubled costs multiply all four rates by two. No trading tier, discount or rebate is assumed.

Consider the first HYPE purchase on July 1, 2025. A 43.05-unit order would deliver just 43.019865 HYPE after a seven-basis-point token fee. Selling 43.05 perpetual units against that inventory would leave a net short. The revised calculation works backward from the desired hedge.

| Inventory step | HYPE |
| --- | ---: |
| Gross spot purchase | 43.090000 |
| Fee withheld | −0.030163 |
| Delivered spot | 43.059837 |
| Matched short | −43.050000 |
| Remaining spot | **0.009837** |

The spot purchase is the smallest valid lot that covers the desired short after the assumed fee, rounded up in the token’s smallest balance unit. [Spot metadata](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/spot) distinguishes balance precision from [tradable precision](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size). The [instrument record](../evidence/hedge-lots.json) was extracted from the original public metadata. Matched quantities use the coarser of the spot and perpetual lot increments. The ledger charges the buy fee once in the received token. It debits spot sales and perpetual fees in USDC.

The simulation sets spare units aside on each purchase. It never reuses them, assumes no conversion proceeds and counts their potential exposure. The units can accumulate to more than a lot. No account statement here verifies that they remained available or were converted. A real close requires a balance and fee reconciliation even after the matched quantity reaches zero.

In the HYPE forecast, spare purchases cost $2.28 in all. If every spare unit remained, 0.052991 HYPE would be worth $3.53 at the final mark. The forecast earned $279.57 in funding. Price changes cost $11.24, fees $23.48 and matched-leg slippage $12.25. Including the cost of the spare units gives $230.33 using unrounded values. The historical gross exposure reached $4,755.29 against a $4,600 limit. A sampled exit cannot guarantee that an exposure limit holds between observations.

## Matched comparisons

The figures are simulated net USDC changes. Each instrument starts with 3,500 USDC in the spot account and 6,500 USDC in the perpetual account. Each scenario determines its own later sizes and cash balances. All parties use the same daily signal cutoffs, price history and settlement conventions. The USDC-fee columns debit the spot buy fee in cash.

| Forecast portfolio | Original rules | Order checks, USDC fee | Order checks, token fee | Token fee at double costs |
| --- | ---: | ---: | ---: | ---: |
| HYPE, $10,000 | +232.63 | +232.63 | +230.33 | +194.04 |
| BTC, ETH and SOL, $30,000 | +109.77 | +109.90 | +108.99 | +57.83 |
| PUMP, ENA, XPL and WLD, $40,000 | −129.87 | −129.87 | −129.98 | −308.55 |

| Market group with token fees | Forecast Sharpe | Continuous Sharpe | Forecast closes | Forecast net per close |
| --- | ---: | ---: | ---: | ---: |
| HYPE | 5.60 | 5.69 | 4 | +$57.58 |
| BTC, ETH and SOL | 5.24 | 1.76 | 8 | +$13.62 |
| Transfer group | −3.73 | −4.10 | 30 | −$4.33 |

The [original HYPE sample](HEDGE.md) spans 537 days from July 1, 2025. The [transfer sample](CARRY.md) spans 264 days from March 31, 2026. Both end at December 20, 2026, 00:00 UTC. WLD lacks a spot series and its $10,000 stays in cash in every comparison. The duration-adjusted approach stayed in cash throughout the transfer group. The missing spot data prevent qualification. The earlier-market group has few trades, overlapping holding periods and previous research exposure. Sharpe uses daily changes in aggregate equity, a zero cash rate, sample standard deviation and a factor of √365. Flat cash has no defined Sharpe.

This is a post hoc examination of known data. It adds **zero new holdout periods and zero paper hours**. It retains the historical spot-price approximation for the [funding oracle](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding), including use of the opening spot price for three hours and the close for the fourth. Historical fills still assume volume at modeled prices. There is no guarantee of liquidity, matched fills or real exchange settlement.

## The operating paper worker

At 02:13:31 UTC on December 21, 2026, the HYPE worker completed its first observation with the new rules. The original 874 records replayed to the prior checkpoint. Records 875 and 876 used the new version. The recovery ledger matched, no funding was pending, and each of the three simulated accounts retained 25.67 HYPE spot against a 25.67-unit short. The [recorded continuation](../evidence/hedge-transition.json.gz) extends the earlier recovery proof. It contains only paper observations. It cannot attest to later inventory.

The worker now checks the primary account’s emergency marker and its own marker just before recording either leg. An observed stop latches a veto even if the primary SQL update is delayed. An intervening stop can prevent the short, leaving the existing spot to be sold through the recovery path. The operator must still verify both ledgers and all balances using the [shutdown procedure](STOP.md). A stop arriving after the final local check can still race with a commit.

New paper position increases must meet the entry rule. A spot sale must meet the 10 USDC minimum even at the edge of the worker’s price collar. When available size cannot support a valid reduction the worker leaves the exposure recorded. Actual depth can still change before the second leg. The token-fee experiment remains offline. The original HYPE worker continues to model fees in USDC. The primary BTC/ETH policies and the separate [six-market forward comparison](CARRY_FORWARD.md) retain their registered specifications. The forward comparison may inherit the historical sizing limitations and needs an independent execution review before any promotion.

## Reproduction

Run these commands in the source directory or the extracted archive. They use only bundled observations.

```sh
python3 -B research/hedge/hedge_study.py
python3 -B research/hedge/hedge_transition.py
python3 -B core/emergency_drill.py
python3 -B -m unittest tests.test_hedge_precision tests.test_hedge_cash tests.test_hedge_study tests.test_hedge_orders tests.test_hedge_stop tests.test_hedge_guard_upgrade
```

The [replay](../research/hedge/hedge_study.py) regenerates the baseline and adjusted forecasts. It checks 54 archived reference paths and recomputes the two HYPE stress controls missing from the original archive using the frozen simulator. The [separate decimal ledger](../research/hedge/hedge_cost.py) checks daily equity, quantities, prices, fill times, funding totals and charges against those references. The archived paths account for 849 paired adjustments and 15,894 daily closes. The two recomputed controls contribute another 54 adjustments and 1,074 daily closes. All three execution assumptions together yield 168 account paths and 2,701 paired adjustments. The [original shutdown](../evidence/emergency-drill.json) and [updated shutdown](../evidence/emergency-drill-v3.json) preserve both execution versions and test that their positions, stop decisions and primary ledger hashes agree.
