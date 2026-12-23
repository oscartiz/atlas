# Does a stronger signal justify a larger position?

**Keep the probability filter out of trading.** The strongest BTC/ETH signals won more often than the weakest active ones, but the pattern reversed on SOL/XRP. The estimated probabilities were slightly less accurate than a rolling win rate in both samples. A portfolio that acted only on the more promising estimates lost money in both tests.

These are diagnostics on previously studied markets and dates. The [configuration](../evidence/confidence-plan.json) was saved before computing these results. The existing selection, historical failures and registered ten-account trial remain unchanged.

## One-day forecasts

Carry blend assigns a strength between zero and one from the magnitude of its combined directional score. A strength of 0.40 says how strongly the experts agree. It does not mean a 40% chance of a profit. Atlas now measures how often its chosen direction would have produced a **positive net return over 24 hours** on one unit of starting notional.

The table covers 159 complete forecast dates from 13 July through 18 December 2026. The last forecast in the historical dataset lacks a full following day and is excluded from this table. Both assets are scored on every complete date, including dates when the risk engine would have blocked trading.

| Markets and strength | Signals | Predicted win rate | Observed win rate | Mean net return |
| --- | ---: | ---: | ---: | ---: |
| BTC/ETH abstentions | 105 | 47.5% | 48.6% | +0.038% |
| BTC/ETH 0.17 to below 0.25 | 64 | 42.3% | 39.1% | −0.578% |
| BTC/ETH 0.25 to below 0.35 | 71 | 49.9% | 46.5% | +0.110% |
| BTC/ETH 0.35 or higher | 78 | 47.2% | 48.7% | +0.069% |
| SOL/XRP abstentions | 113 | 47.5% | 52.2% | +0.197% |
| SOL/XRP 0.17 to below 0.25 | 60 | 42.8% | 55.0% | +0.125% |
| SOL/XRP 0.25 to below 0.35 | 84 | 49.1% | 53.6% | +0.455% |
| SOL/XRP 0.35 or higher | 61 | 44.9% | 47.5% | −0.739% |

Abstentions measure a hypothetical trade in the underlying score's direction. They include targets rounded down to zero. They contribute no orders. Every observation pays for both sides of a hypothetical round trip. A portfolio can continue holding or reduce incrementally, so its costs and returns differ from the average daily signal.

**Uncertainty is substantial.** The difference in mean daily net returns between the strongest and weakest active bands was +0.647 percentage points on BTC/ETH and −0.864 points on SOL/XRP. The corresponding 95% resampling intervals ran from −0.462 to +1.764 points and −2.103 to +0.167 points. Both include zero.

## Probability accuracy

The Brier score averages squared differences between predicted probabilities and binary outcomes. A lower score means a smaller prediction error. The reference is the same trailing BTC/ETH win rate for all active bands on a date. The transfer check uses that same BTC/ETH fit without adapting to SOL/XRP outcomes.

| Active forecasts | Profitable | Band model | Rolling reference | 95% interval for improvement |
| --- | ---: | ---: | ---: | ---: |
| BTC/ETH | 96 of 213 | 0.25175 | 0.25139 | −0.00419 to +0.00351 |
| SOL/XRP | 107 of 205 | 0.25484 | 0.25427 | −0.00478 to +0.00356 |

Improvement equals reference error less model error. Each of 4,000 circular bootstrap draws resamples seven-day blocks, keeping both assets together. This estimates uncertainty conditional on the historical forecasts. It does not correct for revisiting the sample, refit the model inside each draw or establish independence across markets.

## Portfolio test

The veto retained an existing target only when the estimated chance of profit exceeded 50% **and** estimated net return was positive. A failed check set the target to zero. The test never increased a target or created a new position from an abstention. On BTC/ETH only 14 of the 39 retained complete daily signals were profitable. On SOL/XRP the count was 10 of 22.

| Policy | 160-day net | Sharpe | Max drawdown | Net at twice execution costs |
| --- | ---: | ---: | ---: | ---: |
| BTC/ETH probability veto | −5.20% | −3.04 | 5.33% | −5.45% |
| BTC/ETH Carry blend | +0.26% | 0.11 | 7.84% | −7.79% |
| BTC/ETH capped trend | +22.65% | 2.38 | 7.49% | +22.04% |
| BTC/ETH capped long | +7.06% | 1.07 | 8.19% | +6.92% |
| SOL/XRP probability veto | −0.85% | −1.14 | 1.08% | −0.98% |
| SOL/XRP Carry blend | −7.82% | −3.05 | 8.08% | −7.80% |
| SOL/XRP capped trend | −6.39% | −2.24 | 8.49% | −6.63% |
| SOL/XRP capped long | +10.11% | 1.31 | 8.17% | +9.81% |

Cash earned zero in each comparison. The hourly portfolio simulator includes the last shortened holding period and terminal liquidation. It replays actual target changes, instrument precision, exposure limits and stop logic. Both capped long portfolios and the SOL/XRP incumbent and capped trend portfolios reached the drawdown halt in the base case. Both incumbents reproduced their previous hourly paths exactly. Lower drawdown on the filtered runs came with sparse exposure and negative net returns.

## Estimation and timing

1. Compute signals using information through 00:00 UTC. Use the existing 0.17, 0.25 and 0.35 score thresholds. An estimate on date d uses only forecast dates d−181 through d−2. Yesterday's outcome is still pending at midnight.
2. For each active score band, shrink the estimated win rate and mean net return toward pooled BTC/ETH results by adding 30 observations at the pooled estimates. The pooled probability uses one added win and one added loss. These are design assumptions. A small band therefore gets less influence from its own history.
3. Price the historical signal from the 04:00 UTC opening price to the following 04:00 close. Charge the [base taker fee](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) of 4.5 basis points on each slipped fill and assume 3 basis points of slippage on each side. Include all 24 [hourly funding payments](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding) after entry through exit. Closing perp prices approximate settlement oracles. Warm-up labels use the enclosing four-hour bar. Test labels use hourly prices.
4. Evaluate each day's predictions before admitting those outcomes to a subsequent fit. Keep only BTC/ETH observations for fitting. Use the same forecast mapping on both markets. Simultaneous assets and adjacent days are correlated.

## Prospective observer

The local worker [enrolled](../evidence/confidence-enrollment.json) at 19:21:39 UTC on 20 December 2026. This separate experiment is scheduled for 90 daily forecasts beginning **21 December 2026 at 04:00 UTC**. The final forecast is scheduled for 20 March 2027. Its outcome can be scored after 04:08 UTC on 21 March. This research clock is separate from the [registered account comparison](FORWARD.md) and the 720-hour operating target.

- The observer reads the paper database in read-only mode after the main risk cycle. It has no model replacement, order or wallet interface. Each forecast uses the recorded Carry blend version and accepted earlier outcomes. The [starting sample](../evidence/confidence-seed.json) has 358 BTC/ETH labels from 179 dates. The incomplete historical date and the partial launch day are never backfilled.
- The forecast must be saved before 04:05. A distinct receipt records publication. Entry and exit use the first logged midpoint from 04:05 to before 04:08 on successive dates. The observer uses the scheduled 05:00 through 04:00 rates and first available post-hour oracle observations within three minutes. The measured interval can differ from 24 hours by a few minutes. These hypothetical round trips use fixed trading costs, with no book traversal or portfolio stops.
- Missed forecasts, late receipts, an incomplete price path, insufficient coverage or an inconsistent history prevent a clean assessment. A recovered model can replace an earlier protective placeholder only before the deadline. A day requires at least 99% measured coverage. No missing forecast is generated after its measurement window opens.
- The dashboard's **Signal reliability** panel separates historical and forward results. The figures are provisional until independently replayed. Files in the installed service's private `state/confidence` folder include forecasts, source hashes, settlement details and publication receipts. These local records cannot authenticate the host clock or resist a complete rewrite. They are on the same disk as the trial.

## Verification

Run `python3 -B research/confidence/confidence_study.py` in the extracted package to replay the locked diagnostic. Run `python3 -B -m unittest tests.test_confidence tests.test_confidence_evidence tests.test_confidence_forward` for the formulas, all 636 outcomes against the original decision traces and a synthetic 90-day recording exercise. The synthetic run provides no paper time.

On the installed Mac, `python3 -B research/confidence/confidence_core/forward.py` independently replays published forecasts and outcomes against the verified paper ledger and rolling rate history. It cannot add observations. A missing scheduled forecast or outcome invalidates the comparison. No score authorizes promotion or capital.

[Full diagnostic results](../evidence/confidence-result.json) · [Forecast and outcome records](../evidence/confidence-trace.json.gz) · [Portfolio research](RESULTS.md)
