# Confirming a paper shutdown

**Keep the workers running until Atlas confirms the exit.** A stop request blocks new paper exposure. Existing positions can persist while the workers wait for fresh books, adequate depth and settled funding. Atlas can exit in stages. No command on this page sends an order to Hyperliquid.

### Operator procedure

From the original Atlas folder on the installed Mac, open **Halt paper trading.command** to request and check the stop. The terminal equivalent is below. These commands apply to all 13 paper accounts, including the separate HYPE experiment. The HYPE stop is permanent for that experiment.

```sh
python3 core/emergency.py halt
python3 core/emergency.py wait
```

- `halt` writes both local stop markers, then requests both ledger stops. Its result shows outstanding legs. A successful request alone cannot confirm closure. If the initial check fails, the shortcut displays a warning and continues with read-only checks. It never repeats a stop request.
- `wait` is read-only. It checks immediately, then about every ten seconds for up to two minutes. It starts the full audit only after both groups report a fresh, settled, stopped observation with no open legs or pending instructions. A replay already in progress can extend beyond two minutes.
- `python3 core/emergency.py status` gives a quick read-only inventory without replay. It can never certify a shutdown. `python3 core/emergency.py verify` performs one full audit immediately.

**Confirmation requires both a zero exit code from `wait` or `verify` and a true `verified_stopped_and_flat` in the resulting report.** This finding applies at the reported time. If confirmation fails, check each group’s `problem`, `marker`, `latched`, `open_legs`, `pending_instructions`, `unsettled`, `fresh` and `mirrored` fields. A stale observation or a pending second leg needs the worker to continue. If a stop request failed, follow the [individual stop procedure](STOP.md). Preserve both histories and their recovery copies after any integrity error. Do not erase a record or release a stop to make verification pass.

### What changed

The original verifier read four growing histories in sequence, then required their latest hashes to equal the hashes read before replay. A routine stopped observation could arrive during the replay and invalidate an otherwise successful check. The longer the trial ran, the more likely this became.

1. Atlas takes an isolated copy of each active ledger and restores its corresponding recovery database. It runs full accounting and history checks on both. The pair must agree on its starting time, number of accounts, record number and last hash. SQLite’s [online backup API](https://www.sqlite.org/backup.html) allows the expensive work to run on local copies.
2. Atlas watches each original file through a separate read-only connection. A change in [SQLite data version](https://sqlite.org/pragma.html#pragma_data_version) triggers comparison of every earlier ledger row against the verified snapshot. It also compares the primary equity and time index. The reads use short batches and allow up to three passes to obtain a stable comparison.
3. Only an already stopped and flat account can extend its proof. Atlas checks the order, hashes and contents of every additional record in both copies. For BTC and ETH, the decimal accounting check continues from flat balances. The verifier requires unchanged financial balances, zero gross exposure, no new orders or fills, no additional credited time and no unresolved funding. For HYPE, it replays each complete pair of quote observations and requires a stopped account with no fills or unmatched leg. A maximum of 4,096 new records per group bounds the final check. Larger changes require a fresh verification.
4. Atlas checks stop markers, file identities, recovery receipts, saved anchors, current hashes and freshness again under a shared operator lock. Each group needs an observation no older than three minutes. `replay_record` identifies the point of full replay, `additional_observations` counts observations checked afterward and `record` identifies the final checkpoint.

An update during snapshot capture or the last cross-check can still require a retry. A release and second stop, a temporary failure, a changed earlier record or a partial hedge cannot be treated as an uninterrupted flat history. A new full replay can evaluate a later, settled state. Local checks do not protect against coordinated replacement of every history, receipt and program on a compromised host.

### Hedge worker update on 21 December 2026

The HYPE worker checks both the primary and hedge emergency markers before recording either leg. A primary marker by itself can block an increase before the primary SQL halt commits. A separate hedge stop is still required for a verified system shutdown. The [original drill](../evidence/emergency-drill.json) and [updated drill](../evidence/emergency-drill-v3.json) track the same positions through partial and final exits. Run `python3 -B core/emergency_drill.py` to reproduce both sets of journal hashes. The long load tests below retain the older execution format to check their original results.

### Measured on 20 December 2026

The earlier verifier rejected the 30-day rehearsal when each worker recorded a new stopped observation during the audit. The revised verifier confirmed that same shutdown and matched the final recorded hashes. On the longer trial, verification took longer than the workers’ normal one-minute interval.

| Synthetic history | Minutes generated | BTC/ETH rows | HYPE rows | Verified flat accounts | Replay time |
| --- | ---: | ---: | ---: | ---: | ---: |
| [30 days](../evidence/stop-load.json) | 43,200 | 98,513 | 86,473 | 13 of 13 | 32.0 seconds |
| [90 days](../evidence/stop-load-90.json) | 129,600 | 294,773 | 259,273 | 13 of 13 | 76.4 seconds |

Counts include the archived starting records, shutdown and one additional concurrent observation in each group. Both trials began the shutdown with 21 open legs and ended with zero. Timings are individual measurements on this Mac and exclude data generation. They describe verification time after the accounts were already flat. Real exit time depends on worker availability and liquidity.

### Reproduce the load tests offline

From the source directory or an extracted copy of the project, run the following commands. The longer tests require several gigabytes of temporary disk space. They never access a wallet or a live ledger.

```sh
python3 -B -m unittest tests.test_emergency tests.test_stop_check tests.test_stop_wait
python3 -B core/emergency_drill.py
python3 -B core/stop_stress.py
python3 -B core/stop_stress.py --days 90
```

The [initial stop exercise](../evidence/emergency-drill.json) begins with archived paper accounts. Each of 21 legs remains partly open after a deliberately thin book. A second observation permits the remaining exits. The longer simulations begin with the same archived accounts. Each minute contains one BTC/ETH checkpoint and two HYPE phases. The test uses artificial prices, hourly funding, daily model identifiers and a synthetic clock. It stops and closes the accounts on temporary copies, then uses a second thread to commit a fresh observation to both groups during the restored HYPE replay.

During history generation, the temporary databases defer replication and reduce disk synchronization. Both recovery copies catch up before the stop. The test exercises long-history reconciliation and concurrent verification. It cannot demonstrate resilience to a real power loss, actual fill quality or profitability. **It earns zero paper hours.**
