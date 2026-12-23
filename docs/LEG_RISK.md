# Does exiting a spread after a $50 position loss reduce risk?

**Keep the rule out of the paper accounts.** The $50 exit rule reduced the average loss on the worst trading days compared with the original spread. Both the original strategy and a simple reduction in size earned more with smaller drawdowns on the new sample. The same pattern appeared on both later samples.

[Inspect the trades and chart](../reports/LegRisk.html) · [Registered plan](../evidence/leg-plan.json) · [Source coverage](../evidence/leg-coverage.json) · [Results](../evidence/leg-result.json)

## Transfer to eight other contracts

The test covers 39 weeks from 12 November 2023 to 11 August 2024 at 00:00 UTC. Each simulation starts with $10,000 and closes all remaining positions at the end. Figures include fees, modeled slippage and funding.

| Policy | Net profit | Return | Annualized Sharpe | Peak drawdown | Tail loss | Worst position |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Position stop | $88.71 | 0.89% | 0.52 | 2.06% | 0.313% | −$80.11 |
| Half size | $141.75 | 1.42% | 1.22 | 0.90% | 0.182% | −$52.22 |
| Original spread | $282.22 | 2.82% | 1.21 | 1.79% | 0.366% | −$105.30 |

The tail loss is the mean loss on the worst 14 of 273 UTC days. Drawdown uses all observed account marks. Sharpe uses daily returns, zero cash yield and a 365-day year. Each position lasts from the opening fill until inventory returns to zero, including partial exits and same-direction changes.

The stop strategy had $435 of average gross exposure, close to the smaller account’s $476. It paid **$56.19** in fees and slippage against **$24.71** for half size, while collecting $36.88 in funding against $50.77. Price P&L was $108.01 and $115.69, respectively. The extra costs explain about $31 of the $53 gap in net profit. Figures use unrounded totals.

### What happened on 13 April

The ATOM long lost **$79.53** by the first eight-hour close that crossed the $50 threshold. At the next open it closed at **−$80.11** after costs. The close and next open share the timestamp 00:00 UTC. Waiting an extra eight hours on the delayed exit path produced a loss of $85.61. Most of the overshoot had occurred before the rule could act.

The same exit closed an OP short with a $115.68 gain. That single gain exceeded the portfolio’s entire net profit. Subtracting it while holding everything else fixed leaves **−$26.97**. This measures concentration. Rerunning the allocation without OP is a different question and yielded +0.65%. Removing ATOM instead yielded −0.34%.

### Validation decision

The strategy passed **four of eight risk checks and four of eight strategy checks**. All were required. The 12 position stops blocked 12 weekly rebalances. There was no persistent account halt. The strategy completed 64 positions, averaging +$1.39 after costs. Its three successive 13-week returns were +0.73%, +1.77% and −1.59%.

| Separate stress | Net return | Peak drawdown | Stop triggers |
| --- | ---: | ---: | ---: |
| Double fees and slippage | 0.33% | 2.24% | 12 |
| Rebalance at 16:00 UTC | 0.84% | 1.87% | 11 |
| Delay position exit by eight hours | 1.14% | 1.86% | 12 |

None of the ten paired comparisons had a positive adjusted lower bound on mean daily excess return. The bound against cash was −1.83 basis points per day. The bounds against the original spread and half size were −2.43 and −1.76. The calculation used 24,000 circular block resamples with 28-day blocks and a one-sided 0.5% quantile per reference. This adjustment covers the ten comparisons here. It excludes prior research choices and other studies.

## How much did the original example influence the result?

The large kPEPE loss in the [earlier DOGE group](SPREAD.md) motivated a fixed threshold of 0.5% of starting equity. I compared it to the original and half-size targets on three previously studied samples before registering the fourth. The rule helped most on the loss that inspired it. The later samples cover 22 December 2024 through 20 December 2026. The later replays combine four-hour bars into eight-hour bars for consistent timing.

| Previously studied sample | Original return / drawdown | Half-size return / drawdown | Stop return / drawdown |
| --- | ---: | ---: | ---: |
| Earlier DOGE group, 39 weeks | −7.33% / 8.56% | −4.29% / 6.92% | −2.01% / 3.17% |
| Later DOGE group, 104 weeks | +7.01% / 2.71% | +3.50% / 1.33% | +0.99% / 3.31% |
| Later ATOM group, 104 weeks | +2.45% / 2.95% | +1.25% / 1.44% | +0.57% / 3.57% |

The ATOM group includes ATOM, DYDX, AVAX, BNB, APE, OP, LTC and ARB. The DOGE group includes DOGE, INJ, SUI, kPEPE, CRV, LDO, LINK and STX. The earlier ATOM observations were new to this study. BTC observations, this general market period and later data for these contracts had been seen. Both groups consist of surviving contracts. This retrospective test cannot establish an independent forward edge.

## Rules and evidence

- On Sundays at midnight UTC, rank eligible contracts by the sum of the last 168 hourly funding rates. Buy the two lowest and short the two highest, targeting 3% of equity each before sizing buffers and lot rounding. Half size targets 1.5%. Require BTC and at least four other markets with $2 million or more in average daily turnover over seven days. Abstain on ties at either cutoff. Rebalance at the 08:00 UTC open.
- Track each position from the actual simulated executions, including fees, realized reductions and hourly funding. At an eight-hour close, a position at or below −$50 requests an exit from the entire spread at the next available open. Block new exposure until flat and at least 168 hours after the signal. The original 2% daily loss and 8% maximum drawdown controls take priority. No stop guarantees an exit price.
- Each side incurs a modeled [4.5 bp fee](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) plus 10 bp of assumed slippage. The model approximates the oracle price for [hourly funding](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding) using the enclosing candle’s close. The simulator has no historical queue or depth data. Volume checks alone cannot establish executable liquidity.
- The plan was locked on 20 December 2026 at 21:17:35 UTC. Public data collection started at 21:17:40 and finished at 21:23:53. The result was saved at 21:24:08. The eight new histories contain 8,064 [candles](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) and 53,760 [hourly rates](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals), in addition to the existing BTC history. Every required observation was present.
- The independent replay checked 39 forecasts, 139 fills, 9,664 position settlements and 1,777 equity marks for the stop strategy. A separate decimal cash ledger agreed to within $0.000001 at every mark. The check covers arithmetic and event timing under the stated assumptions.
- These simulations contribute zero paper hours. The actual BTC/ETH and HYPE policies are unchanged. Neither the $50 rule nor a smaller allocation has been authorized for real trading.

### Offline verification

Run these from the source folder. The development replay checks the [three prior comparisons](../evidence/leg-development.json). The transfer replay recomputes all controls, stresses and eight market exclusions, including the [saved event history](../evidence/leg-events.json.gz).

```sh
python3 research/leg/leg_data.py
python3 research/leg/leg_study.py known
python3 research/leg/leg_study.py
python3 research/leg/leg_page.py
```
