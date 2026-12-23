# Does the funding model work on other markets?

**Execution limits discovered after the study.** Some increases in the ETH account used the holding rule and some spot reductions fell below 10 USDC. See the [revised order replay](HEDGE_COST.md) and [inspect individual trades](../reports/HedgeCosts.html). The original protocol and results below are preserved.

**Keep the model in research.** Across the four new markets, the strategy lost $129.87 on $40,000 of simulated starting equity over 264 days. Thirty completed hedges lost an average of $4.33 each. The strongest warning was the mismatch between the time the model needed to collect funding and the time it could hold a position.

[Explore daily returns and trading costs](../reports/Carry.html) · [Original HYPE study](HEDGE.md) · [Registered transfer protocol](../evidence/unit-plan.json) · [Results](../evidence/unit-results.json)

## Where the money went

| New-market forecast portfolio | USD |
| --- | ---: |
| Funding received, net of funding paid | +59.91 |
| Change in the difference between the perpetual and spot prices | −9.93 |
| Spot and perpetual fees | −118.18 |
| Slippage | −61.66 |
| **Net result** | **−129.87** |

The model forecasts 28 days of funding. **Nineteen of 30 positions closed after one day.** The longest lasted 25 days. Twenty-eight exits followed a failed liquidity or market-quality check. Two followed a risk veto. At these holding periods, funding paid for only a third of trading costs. A better forecast of the next month's funding can still lose money when the strategy cannot hold the hedge for that long.

## Fixed transfer test

The [protocol](../evidence/unit-plan.json) fixed the instrument selection, time window, model, controls, assumptions and acceptance tests before collection. The [replay code record](../evidence/unit-lock.json) was saved after initial coverage checks and before evaluating portfolio returns. These are local checksums and clock readings. They do not provide an external timestamp.

I selected the first seven USDC markets in spot-index order whose full token name starts with “Unit ” and whose ticker after removing the initial U directly matches an active native perpetual. This avoids mappings that require a multiplier or name conversion. It also introduces selection bias because the universe uses current listings. The [public information endpoint](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) and [spot metadata](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/spot) identify the tokens and pairs. The two legs use the coarser of their [quantity increments](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size).

| Group | Perpetual and spot | Pair index | Common lot | Base forecast P&L | Completed hedges |
| --- | --- | --- | ---: | ---: | ---: |
| Primary | PUMP / UPUMP | @188 | 1 | −$89.19 | 20 |
| Primary | ENA / UENA | @206 | 1 | −$22.71 | 7 |
| Primary | XPL / UXPL | @210 | 1 | −$17.97 | 3 |
| Primary | WLD / UWLD | @224 | 0.1 | Held cash | 0 |
| Diagnostic | BTC / UBTC | @142 | 0.00001 | +$65.92 | 1 |
| Diagnostic | ETH / UETH | @151 | 0.0001 | +$48.37 | 3 |
| Diagnostic | SOL / USOL | @156 | 0.01 | −$4.51 | 4 |

The four primary underlyings were new to this research. The earlier studies used BTC, ETH and SOL perpetual histories. Their spot series were new. All dates overlap earlier cryptocurrency experiments, so the study supplies a cross-market comparison and leaves a fresh time period for future testing.

The source period begins on **1 December 2025 at 00:00 UTC**. The first 120 days initialize the model. Daily evaluation begins on **31 March 2026 at 00:00 UTC** and ends on **20 December 2026 at 00:00 UTC**, exclusive. Six pairs have 2,304 four-hour observations per leg and 9,216 hourly funding rates each. WLD has a full perpetual and funding history but no spot candles in the [download](../evidence/unit-coverage.json). [Six additional 64-day windows](../evidence/unit-wld-coverage.json) also returned no spot observations. Its $10,000 stays in cash, and the incomplete primary group cannot qualify. No missing prices or rates were imputed.

The original [HYPE model](../research/pair/pair_core/model.py) refits each day using settled labels only. Information through midnight can first affect trades at 04:00 UTC. It buys spot and shorts the same quantity on the perpetual market. A forecast must clear 1.25 times assumed round-trip costs, subject to liquidity, volatility, basis and funding tests. Each isolated account targets 17% per leg, applies the original loss and exposure controls, and closes any remaining inventory at the end. The continuous and trailing-seven-day hedges share the same market-quality and risk constraints.

I retained the original [simulator](../research/pair/pair_sim.py) and selected the common lot size for each pair in an isolated module. The base calculation charges [taker fees](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) of 7 basis points on spot and 4.5 on the perpetual, plus assumed slippage of 4 and 2 basis points respectively on each side. A matched round trip therefore costs about 35 basis points of one leg's notional. The stress test reruns the path at double fees and slippage. The exchange calculates [hourly funding](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding) using oracle prices. Historical calculations approximate those prices with the four-hour spot open for the first three hours and spot close for the fourth.

## Matched outcomes

| Portfolio and policy | Net | Annualized Sharpe | Completed hedges | Net at double costs |
| --- | ---: | ---: | ---: | ---: |
| New markets · Forecast | −0.325% | −3.72 | 30 | −0.771% |
| New markets · Continuous | −0.364% | −4.10 | 32 | −0.839% |
| New markets · Trailing | −0.364% | −4.10 | 32 | −0.839% |
| Prior markets · Forecast | +0.366% | 5.12 | 8 | +0.191% |
| Prior markets · Continuous | +0.228% | 1.82 | 20 | −0.197% |
| Prior markets · Trailing | +0.080% | 0.72 | 29 | −0.496% |
| Cash in either group | 0% | Undefined | 0 | 0% |

The two active controls held identical positions in the new markets. The forecast lost $15.64 less than either control and still trailed cash. Dropping any single instrument left a loss. No sampled gross, leverage or per-leg exposure breach occurred on either cost path in this transfer test.

The diagnostic portfolio earned $109.77 on $30,000. Its $41.31 advantage over continuous hedging came from SOL, where the model lost $4.51 and the control lost $58.31. On BTC and ETH combined, the forecast lagged continuous hedging by $12.49. Two profitable markets and eight trades provide limited evidence. The group failed the minimum of 20 closed positions and the comparison with continuous hedging under resampling.

Sharpe uses the mean and sample standard deviation of daily returns on aggregate closing equity, annualized by multiplying by √365. Accounts have equal starting capital and no transfers. Cash earns zero. The test resamples paired daily differences in circular blocks of 28 days using 12,000 draws. It divides the one-sided 5% tail across three controls. In the primary group the lower bound was −0.1891 basis points per day against cash and just below zero against both active controls. In the diagnostic group the lower bound against continuous hedging was −0.0427 basis points per day. Neither group met the full screen.

## Can the positions be filled?

Three rounds of [public order books](../evidence/unit-books.json.gz) per pair were collected between 19:37:05 and 19:38:50 UTC on 20 December 2026. For each round the collector requested a perpetual book, a spot book and a second perpetual book after a two-second pause. Each leg needed sufficient quoted size in both directions for roughly $1,700, within a 12-basis-point price collar. Prices had to be fresh, the two markets close in time and their midpoints within 0.5%.

| Market | Usable observations | Median quoted round trip including base fees |
| --- | ---: | ---: |
| PUMP | 3 of 3 | 39.28 bp |
| ENA | 0 of 3 | Insufficient spot depth |
| XPL | 0 of 3 | Insufficient spot depth |
| WLD | 0 of 3 | Both sides of the spot book empty |
| BTC | 3 of 3 | 23.43 bp |
| ETH | 3 of 3 | 24.29 bp |
| SOL | 3 of 3 | 25.25 bp |

These [observations](../evidence/unit-depth.json) span less than two minutes. They describe current quoted liquidity only. For ENA, one historical simulated adjustment consumed the equivalent of 18.1% of the smaller leg's entire four-hour volume. The simultaneous historical fill assumption is especially uncertain for these markets. The simulation cannot establish real matching, fee-asset handling, redemption parity, liquidation mechanics or protection from transfer, custody and stablecoin risks.

## Follow-up after seeing the results

I tested one [holding-time rule](../evidence/duration-plan.json) after observing the losses. It estimates how often an eligible market remains eligible the next day, using 90 previous observations and adding one success and one failure. If that probability is *p*, the expected number of eligible days over the forecast horizon is 1 + *p* + … + *p*²⁷. This fraction of 28 scales the entry signal. The rule assumes even funding accrual and a constant probability of remaining eligible. It preserves the original exit test. All previous results remained visible when this hypothesis was formed.

| Portfolio | Original net | Revised net | Revised net at double costs | Revised episodes |
| --- | ---: | ---: | ---: | ---: |
| Four new markets | −0.325% | 0.000% | 0.000% | 0 |
| Three prior markets | +0.366% | +0.336% | +0.265% | 3 |
| HYPE on its original 537-day window | +2.326% | +2.326% | +1.965% | 4 |

The [revised model](../evidence/duration-result.json) remained entirely in cash on the primary group. Its expectancy there is undefined. The prior-market sample shrank to three trades. HYPE retained the previously reported exposure overshoots. **The rule is unvalidated and excluded from both running workers.** Reusing these dates for another parameter search would provide weak evidence of a sustainable edge.

The [forward study](CARRY_FORWARD.md) fixes this rule and the six complete pairs before the next observation window. The independent research worker will record forecasts before the corresponding decisions, track book quality and review results at 30, 90 and 180 days. Its first scheduled collection opens on 21 December 2026 at 01:00 UTC.

## Reproduce offline

Run the commands below from the Atlas source directory. The [Decimal replay](../research/pair/pair_check.py) verifies fees, slippage, settlements and balance identities. A [separate check](../research/unit/unit_audit.py) links actions to the source observations, checks timestamps, replays limits before and after adjustments, and reconciles the daily equity series. The main study checks 48 account paths across six complete instruments, four policies and two cost settings. It records 671 paired adjustments. The original [events](../evidence/unit-events.json.gz) and the exploratory [follow-up events](../evidence/duration-trace.json.gz) are separate. Replaying them cannot add paper time, change a position or submit an order.

```sh
python3 -B research/unit/unit_data.py
python3 -B research/unit/unit_study.py
python3 -B research/unit/unit_depth.py
python3 -B research/carry/carry_horizon.py
python3 -B research/carry/carry_page.py
```
