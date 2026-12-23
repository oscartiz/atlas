# Forward validation protocol

The paper trial began on 20 December 2026 at 17:46 UTC. Each account enters the dashboard at its actual first observation. Lifetime returns include those different start times. **Use the matched review for comparisons.** Each portfolio has its own simulated capital and can only trade through the paper execution path. No ranking authorizes capital or signed orders.

## Evaluation dates

| UTC milestone | Evidence |
| --- | --- |
| 21 December 2026, 00:00 | Freeze an equity baseline for each participant using the last valid pre-midnight observation. |
| 19 January 2027, approximately 17:46 at the earliest | The original trial may reach 720 observed hours. Lost observation time delays this checkpoint. |
| 20 January 2027, 00:00 | Save the first 30 matched calendar days for an interim review. |
| 21 March 2027, 00:00 | Score the separate 90-day comparison and preserve its result. |

The additional 90-day study is a research design choice. The original 30-day operating target remains in force. The matching window, code fingerprints, participants, statistical assumptions and thresholds are in [the registered protocol](../evidence/prospective.json).

### Participants and controls

The eight evaluated policies are Carry blend, Adaptive trend, Relative value, Ridge blend, Balanced, Trend consensus, Adaptive breakout and Discovery. Discovery is evaluated as one changing selection policy including any periods it stays flat. Its chosen weekly candidates do not each get a new independent validation claim.

Two additional accounts act as controls. The 20/60 trend rule targets 20% per market in the direction of the moving-average crossover. Capped long targets 20% long BTC and 20% long ETH every day. Both use the same order books, execution rules, abstention safeguards, loss controls, costs and risk caps as the models. Cash is the zero-return reference. The older unprotected buy-and-hold result is reported separately in [the historical assessment](RESULTS.md).

## What counts

- Use all scheduled UTC days. The last pre-midnight mark must be no older than three minutes. Require at least 99% observed time between successive closes. Missing accounts, a missing close, insufficient coverage, unregistered code, operator intervention or unresolved funding during the window invalidate the comparison. Dates cannot be dropped to improve results.
- Rebase each portfolio to its actual starting marked equity. Open positions at the boundary contribute subsequent gains and losses. Only complete position episodes opened and closed within the window enter trade expectancy. Funding belongs to the position held at the scheduled settlement hour, including a charge recorded later.
- Compute net return, annualized daily Sharpe and close-to-close drawdown on the common dates. The dashboard withholds Sharpe until ten daily observations exist. Intraday circuit breakers remain active and are recorded separately. A risk halt disqualifies the affected policy. An interrupted control precludes a positive screen.
- Stress the actual path by deducting an additional copy of fill fees and nonnegative execution slippage. Sizes, execution times, funding and the original fill path stay fixed. This sensitivity check does not rerun decisions, latency or stop timing. The historical stress study separately reruns the strategy with doubled execution costs.

## Supplemental 90-day research screen

A review requires at least 20 full position episodes, positive mean net episode P&L, positive stressed return, no risk halt, drawdown below 8%, and positive Sharpe above both controls. A challenger must also beat the incumbent on Sharpe. Zero sample variance leaves Sharpe undefined and cannot pass a comparison.

For each of eight policies, measure the daily net excess over cash, trend and capped long on the same dates. The test resamples seven-day circular blocks with 12,000 deterministic draws. Each one-sided percentile lower bound must exceed zero. The nominal 5% tail probability is divided over the 24 comparisons. These are approximate uncertainty estimates conditional on the observed regimes and block length. Correlated exposures and timing changes can still produce misleading apparent advantages.

An eligible outcome qualifies a model for research review only. The running process never changes the incumbent based on this screen, sends an order to the exchange, or enables a live allocation.

## Audit

Run `python3 core/atlas.py matched` for the dashboard view. Run `python3 core/matched_review.py` from the installed source for an independent reconstruction on a read-only snapshot. Before the first boundary it reports the latest decision replay. After each UTC midnight it requires an observation on or after the cutoff, a successful daily execution audit and a matching report. It may take several minutes to verify a long history. A failed check never changes a trading decision, the backup schedule or the manual stop.

1. The worker verifies the paper ledger and replays the forecasts, risk decisions and executions on the daily backup. Every observation from the baseline through the last included mark must have both sides of the order book. Uncaptured observations before the baseline are excluded from this requirement.
2. A separate calculation reconstructs each UTC balance using signed quantities, execution prices, fees and funding. It checks the recorded balance within one millionth of a dollar, then uses the original rounding for return comparisons. A second pass assigns delayed funding to the proper closed positions. The **Costs** tab lists fees and adverse slippage as positive charges and funding as a signed cash flow.
3. A second statistics implementation checks the daily returns, drawdowns, Sharpe ratios, expectancy, stress losses and every eligibility decision. At day 90 it independently expands the sampled blocks into individual days and checks all 24 bounds. The **Lower bounds** tab shows each comparison. Clearing the statistical test alone cannot qualify a model.
4. A missing forecast at the baseline or later, including a Discovery outage, vetoes that model in the dashboard view. A benchmark outage vetoes all models. A deliberate flat forecast remains valid. The original registered scores stay intact. A failed execution or decision check, incomplete book coverage or a mismatched report withholds scores. Restarting the worker requires a fresh replay.

### Records and recovery

The private service directory holds `matched.json` for the registered score and `matched-review.json` for its verification. Each review uses the last mark and last commit strictly before midnight, plus the first subsequent mark as evidence that the boundary passed. Prices and returns after the cutoff never enter the score. The verification binds the protocol, trial, calculation code, ledger entries, input books and reconstructed figures. These local checks detect inconsistency. They cannot establish the external origin of prices or defend against replacement of the entire installation.

Atlas creates `review-30.json` and `review-90.json` with corresponding `-audit.json` files at the first successful replay after their dates. The next replay reconstructs all reached checkpoints, including missed dates after downtime. It never overwrites a fixed file. A mismatch stops publication. Preserve the files and logs, check the registration and restore the matching verifier version before relying on the result. Once a fixed report exists, the observer sources, execution verifier and decision replay dependencies must stay byte-identical for this trial. A replacement verifier needs a separate, explicitly validated migration.

### Offline rehearsal

The [recorded 90-day rehearsal](../evidence/matched-rehearsal.json) checked 43,326 synthetic observations including 43,201 order books in the matched window, 600 fills and 14 weekly searches. It reproduced the day 30 and day 90 reports for all ten accounts. All 24 bounds agreed with the independent computation. The largest absolute difference across checked statistics was below 0.00000000000004. These are software checks only.

Run `python3 core/matched_drill.py` from a source copy for one synthetic UTC day or `python3 core/matched_drill.py --days 90` for both fixed reviews. The longer run needs several minutes and temporary disk space. It generates synthetic books every three minutes, extends the starting bar history with invented prices, runs the paper strategies and reopens the isolated ledger for verification. It accrues zero paper hours and supplies no evidence of profitability.
