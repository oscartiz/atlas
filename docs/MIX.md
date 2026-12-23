# Learning the weights · 20 December 2026

**Reject the adaptive mix.** The model lost $40.82 per simulated $10,000 across 23 closed positions under the base assumptions. Its Sharpe ratio ranked last among 12 portfolios. Two disputed hourly funding records also disqualified the market history. None of the 16 ways of treating those hours produced a positive return.

[Explore the weekly decisions and funding scenarios](../reports/Mix.html) · [Review the registered plan](../evidence/mix-plan.json) · [Return to Atlas](../README.md)

## What happened

The volume filter found enough markets in **12 of 78 weeks**. In two of those 12, all four scores were zero. The other ten weeks produced nonzero targets. The last qualifying Sunday was 9 November 2025, and the last fill occurred on 16 November 2025. The next two 26-week blocks had no return. A long calendar here contains very little evidence of performance across market conditions.

BTC met the volume requirement in all 78 weeks. AAVE qualified in 78, BCH in 62, APT in 41, SNX in seven, GMX in four and CFX in three. COMP and YGG never qualified. During the last 52 weeks only AAVE, BCH and APT ever qualified. Four alternatives were required together. The [weekly replay](../reports/Mix.html) lists each contract above the floor even when the filter prevents trading.

The table uses the documented hourly magnitude limit with each disputed rate kept negative. This is a scenario. The amounts that actually settled are unknown.

| Strategy | Net per $10,000 | Net return | Annualized Sharpe | Maximum drawdown |
| --- | ---: | ---: | ---: | ---: |
| Adaptive mix | −$40.82 | −0.41% | −0.86 | 0.88% |
| Fixed quarters | −$13.72 | −0.14% | −0.06 | 1.74% |
| Same cash, equal weights | −$9.68 | −0.10% | −0.19 | 0.37% |
| Funding spread | +$215.47 | +2.15% | 0.51 | 3.65% |
| Cash | $0.00 | 0.00% | 0.00 | 0.00% |

**The reserve helped and the scores hurt.** Switching from fixed quarters to equal weights with the model’s reserve improved net profit by $4.04. With that reserve held constant, learning the weights cost another $31.14. It lost $34.75 in relative price performance and paid $1.88 more in costs, partly offset by $5.49 of additional funding. The comparisons are independently simulated. Their actual gross exposures can differ after inactive signals, offsets, rounding and trading limits.

The adaptive account averaged **−$1.77 per closed position**. Price moves cost $40.78. Funding added $5.11, fees cost $1.60 and slippage cost $3.55. Its 61 fills and 6,384 funding entries reconciled. The daily loss and drawdown controls did not trigger. Removing the single best closed position would leave a $73.18 loss. Removing GMX before refitting was the only profitable omission out of eight, at +$37.61. Removing AAVE or APT produced no trades. There was no post-test change to the eligible assets.

### What the funding records changed

| Assumption for both hours | Base | Double costs | Later execution |
| --- | ---: | ---: | ---: |
| −0.50% | −$40.82 | −$42.77 | −$26.72 |
| Zero | −$82.67 | −$75.63 | −$57.63 |
| +0.50% | −$82.75 | −$75.63 | −$57.68 |
| Values reported by the API | −$40.95 | −$42.89 | −$26.73 |

All values are simulated net dollars on $10,000 with fresh learning for each column and assumption. The [interactive table](../reports/Mix.html) also varies the two hours independently at base costs.

- No virtual account held COMP at the disputed hour. The adaptive account had yet to start. Varying COMP had no effect on the final result.
- On 10 October the adaptive account held no SNX at the disputed hour. Three virtual portfolios did, so changing the SNX payment changed subsequent scores. Setting the rate to zero or +0.50% also changed the funding-spread target on 12 October, affecting later trading. The difference between the cases is much larger than the immediate payment.
- The funding spread had the highest Sharpe in the base comparison. Its 23 completed positions use the same disputed history. Selecting it after reading the table would require new, independent evidence. It remains unapproved.

### Performance on the two earlier groups

| Prior group | Adaptive mix | Fixed quarters | Same cash, equal weights |
| --- | ---: | ---: | ---: |
| ATOM, DYDX, AVAX, BNB, APE, OP, LTC and ARB | −0.02% | +3.31% | +1.30% |
| DOGE, INJ, SUI, kPEPE, CRV, LDO, LINK and STX | −1.93% | +0.47% | −1.00% |

The [two earlier groups](../evidence/mix-development.json) use BTC and the same dates. They were scored first with separate portfolio histories. They are descriptive comparisons and were never pooled with the eight new contracts.


## Why both windows failed

Hyperliquid’s [funding documentation](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding) states an hourly cap of 0.50%. Two [funding history](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals) observations exceeded that magnitude. Each total below matches the 24 hourly records and a daily aggregate obtained through a separate data connector. Those sources may share upstream records. They cannot establish the cash credited to an actual position.

| Contract | UTC settlement hour | API rate | UTC daily sum | Where it enters the test |
| --- | --- | ---: | ---: | --- |
| [COMP](../evidence/mix-comp-check.json) | 1 Apr 2025, 08:00 | −0.85144476% | −2.43132596% | First learning period |
| [SNX](../evidence/mix-snx-check.json) | 10 Oct 2025, 22:00 | −0.68863039% | −0.61505076% | Main evaluation and shorter study’s learning period |

The [original plan](../evidence/mix-plan.json) fixed the candidate, instruments, evaluation calendar, cost assumptions, eleven controls and ten checks at 22:06:35 UTC on 20 December 2026, before fetching these eight histories. The first collector stopped at COMP. The [exception plan](../evidence/mix-exception-plan.json), recorded at 22:11:26 UTC, kept the failed study as a diagnostic and specified a single possible restart. The restart would have removed the first 26 weeks of account history and scored 52 weeks from 21 December 2025. SNX invalidated that restart. No further dates or assets were substituted.

The [scoring record](../evidence/mix-score-lock.json) fixed the implementation and the two-hour sensitivity grid at 22:16:57 UTC, after seeing the two conflicts and before collection finished or performance was scored. These are local records with content hashes. They provide reproducibility without a third-party timestamp. The registered comparison required all eleven adjusted lower bounds on daily excess returns to be positive using paired 28-day blocks. Both windows failed the input requirement, so no inference is reported.

### Could a funding record arrive after a decision?

The replay labels funding by scheduled hour. A [separate timing check](../evidence/mix-timing.json) reconciled all 158,760 [API events](../evidence/mix-funding-wire.json.gz) across the eight contracts and BTC against the frozen history. The archive includes 250 previously retained pages and 83 additional pages retrieved to recover the original timestamps. All rates matched.

The largest difference from a scheduled hour was 14 minutes 47.645 seconds on 19 July 2025. Across the 104 Sunday cutoffs, all 936 boundary observations carried timestamps just after midnight. The latest lag was 296 milliseconds. At least 3 hours 59 minutes 59.704 seconds separated the last funding timestamp used in any signal from the earliest scheduled rebalance. A cutoff is a period label, so a real observer would need to wait for the records before calculating that signal. The timestamps do not establish historical publication latency, candle availability or the exchange’s actual settlement cash flow. The timing check cannot resolve the two conflicting rate magnitudes.

## What was learned each week

The [public candles](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) start on 13 October 2024. The eight new perpetuals are CFX, GMX, SNX, BCH, APT, AAVE, COMP and YGG. Their 38,304 complete four-hour candles and 141,120 hourly rates are stored with the earlier BTC history in the [data file](../evidence/mix-reported.json.gz). Hourly events start at 01:00 UTC on 15 December 2024. The [coverage record](../evidence/mix-reported-coverage.json) identifies the conflicts and source totals. The BTC history is shared. The test uses the first eight currently active eligible contracts from exchange index 20, skipping XRP and WLD from previous research. Today’s listing status introduces survivor bias. The market dates overlap development, so even new instruments do not create an independent future period.

Four $10,000 simulated accounts begin on 22 December 2024. At each Sunday 00:00 UTC cutoff the model uses the preceding 60 days of closed candles and seven days of funding. BTC and at least four other contracts each need at least $2 million of average daily traded value during the week. Price times volume approximates traded value.

| Strategy | Target |
| --- | --- |
| Downtrends only | Short eligible contracts when the 20-day average is below the 60-day average. Leave the other shares idle. |
| Funding spread | Buy the two lowest seven-day funding sums and sell the two highest. A tie across either selection boundary cancels the trade. |
| Crossover | Go long or short with the 20/60-day trend. Both trend portfolios weight by inverse volatility and scale down high portfolio volatility. |
| Dollar hedge 12 | Hold 6% long BTC and 6% short split equally across eligible alternatives. |

For each strategy, take the last 27 Sunday closing equities after costs, funding and risk actions. From their 26 weekly returns calculate the mean and sample variance. The score is the mean times √26 divided by the square root of the variance plus 0.0025² inside the root. Clip it to [0, 2]. Divide each score by one plus the sum of all four scores. The extra unit goes to cash. When every score is zero the policy targets no positions. A halted strategy contributes zero targets. Offsetting positions cancel before applying order thresholds. The weekly reserve measures unassigned strategy weight. It does not equal the percentage of the account held in cash.

The first evaluated decision is 22 June 2025 at 00:00 UTC. The final exit is 20 December 2026 at 00:00 UTC. Each evaluated portfolio starts with $10,000. The model sees the preceding closing mark before the next opening mark or exit. Virtual account histories continue across the evaluation boundary. The eleven controls use the same evaluation dates. All portfolios are recomputed separately for 04:00 UTC execution, twice the fees and slippage, and 08:00 UTC execution.

### Execution assumptions

- Target gross exposure is at most 12% of equity before a 0.995 sizing multiplier and lot rounding. The risk engine also enforces the lower of $4,600 and 0.5 times equity, 25% per symbol, $2,400 per order and $12 minimum new exposure.
- Each side costs an assumed 4.5 basis points in [taker fees](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) and 10 basis points in slippage. Terminal liquidation is charged. Actual fees and liquidity can differ.
- A 2% daily loss or 8% peak drawdown triggers reduction. The drawdown stop persists. Risk is checked at simulated marks. Gaps and exit costs can exceed these thresholds.
- Hourly funding uses the enclosing four-hour perpetual close as an accounting estimate. The exchange uses the spot oracle. No historical book queues, intrabar liquidation paths, open interest or fill latency are reconstructed. A candle volume check cannot establish executable depth.
- A completed position starts when an asset leaves zero and ends on its return to zero. Annualized Sharpe uses the daily mean divided by sample standard deviation times √365, with zero interest and zero assigned to a flat path.

## Reproduce offline

Run from the extracted Atlas source directory with Python 3.12 or later.

```sh
python3 research/mix/mix_quarantine.py
python3 research/mix/mix_score.py known
python3 research/mix/mix_score.py
python3 research/mix/mix_timing.py
python3 research/mix/mix_view.py
python3 -m unittest tests.test_policy_mix tests.test_mix_reference tests.test_mix_audit tests.test_mix_scenarios tests.test_mix_timing
```

The replay uses the saved public data. It verifies the policy sources, recalculates the virtual accounts and every weekly weight, compares the full simulation with the incremental one, and reconciles simulated fills, signed quantities and funding against a decimal ledger. The [decision archive](../evidence/mix-trace.json.gz) includes the 234 decisions, portfolio curves and the full base execution trace. The [result record](../evidence/mix-results.json) includes the omission runs, alternate settlement assumptions, eleven benchmarks and the failed checks. None of these commands connects to a wallet, alters the installed paper trial or credits elapsed time.

