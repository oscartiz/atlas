# What led to each paper order?

[Saved dashboard](../Snapshot.html) · [Machine-readable replay](../evidence/decision-proof.json) · [Research results](RESULTS.md) · [Operating guide](../README.md)

The 20 December 2026 checkpoint at **21:44:31 UTC** covers ten BTC/ETH accounts. Atlas reproduced 244 observations and 829 records from the start of paper trading. Of 218 logged decisions, 15 resulted in simulated orders and 203 produced no order. All 15 orders have simulated fills. The evidence verifies how Atlas applied its rules. **The strategy remains ineligible for real capital.**

## Why the primary account sold BTC and ETH

The primary model, Carry blend `0194d7af1500a687`, used a 00:00 UTC information cutoff. The formula sets a signed score for each asset. The decision rule converts the score into a target fraction of paper equity. The risk engine can reduce an order or block it.

| Weighted contribution | BTC | ETH |
|---|---:|---:|
| Trend | −0.0965 | −0.0417 |
| Relative strength | −0.0371 | +0.0371 |
| Funding | −0.2235 | −0.2550 |
| Pullback | −0.0345 | −0.0366 |
| Learned return | −0.0423 | −0.0141 |
| **Score** | **−0.4340** | **−0.3102** |
| **Model target** | **−7.5%** | **−5.0%** |

Funding contributed the most to both short signals. Relative strength offset part of the ETH signal. Values are rounded. Scores describe the model output and have no calibrated probability interpretation.

Carry blend logged 24 decisions over 488 contract checks. Two led to orders. The other 22 included changes in guard status and checks on existing positions. Eight decisions recorded an adverse book and three recorded insufficient liquidity. A guard can change while the position stays unchanged. Counting every guard as an avoided trade would overstate its effect.

## How the checks work

1. **Rebuild the record.** The [previous statement](../evidence/position-statement.json) anchors the first 783 records. The [next 46 records and quote observations](../evidence/decision-events.json.gz) reconstruct the ledger in memory. The account statement, verified clock and forecast replay must agree on the final record hash. The first 26 observations predate policy enrollment. They are pinned through record 135 and identified separately.
2. **Rebuild the forecasts.** The replay cuts the history at each decision date. The [additional four-hour bars](../evidence/decision-bars.json.gz) complete the source archive but occur after the model cutoff. The weekly search is rerun over 15 variants and the ten issued model records are compared with the registered implementation. This checkpoint contains one daily forecast cycle.
3. **Check the learned values independently.** [A second implementation](../core/forecast_math.py) rebuilds the five learned models using a separate feature calculation and linear solver. It checks 90 ridge fits of 360 rows each and uses 89 reward days. The latest reward ends on 19 December at 04:00 UTC. Across 285 numerical comparisons, the largest absolute difference was 9.99 × 10⁻¹⁶ against a tolerance of 2 × 10⁻¹¹.
4. **Reconstruct each decision.** [The action replay](../core/decision_path.py) checks targets, guard changes, exit state, sizing and order identity. Across 4,772 checks it also verifies when the worker should stay silent. It reuses the registered risk functions, so a common error in those functions could survive this comparison. [A separate cash audit](../core/paper_audit.py) reconciles execution depth, costs, inventory and funding with decimal arithmetic.

## Limits of the market record

The first 241 observations retain derived features and the relevant side of the book for orders. All 15 fills occurred during this period. The missing levels cannot be reconstructed, so some early liquidity and imbalance inputs must be taken as recorded.

Starting at **21:42:32 UTC**, the worker saved both sides of the normalized books for BTC and ETH. All three subsequent observations in this snapshot reproduce their market inputs. The [local market-input archive](DECISIONS.md) can have gaps after a write failure. Its receipts and data share a disk. They cannot authenticate the original exchange response or detect a coordinated rollback of both files.

The HYPE trial and separate forward studies have their own records. This replay awards no paper time, changes no positions and cannot authorize a strategy. Profitability still depends on the [forward comparison](FORWARD.md).

## Reproduce the result

From the extracted `outputs/atlas` directory, run the following offline. The first command compares the reconstructed statement with the recorded one. The tests include altered signals, missing decisions, changed books and a simulated weekly rollover.

```sh
python3 -B core/decision_snapshot.py
python3 -B -m unittest tests.test_forecast_math tests.test_book_tape tests.test_decision_audit tests.test_decision_rollover tests.test_decision_review tests.test_decision_snapshot
```

From the installed source directory, `python3 -B core/decision_audit.py` checks a fresh read-only copy of the running ledger. Compare `through`, `book_count` and `book_gaps` with the most recent dashboard review. The background review runs after the first three captures, then every six hours or when the primary model changes.
