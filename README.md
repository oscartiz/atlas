# Atlas

Atlas is a paper-trading research system for Hyperliquid BTC and ETH perpetuals. It studies public market data, records simulated decisions, and keeps an auditable paper ledger. It does not trade real funds.

**Paper only.** The current strategy **failed its release checks**. Atlas is not approved for live trading or real-fund use.

## What it does

Atlas collects public Hyperliquid prices, books, funding, and related market context. A research engine builds forecasts, sizes or abstains, and applies independent risk limits. Simulated fills, funding, and stops are written to a local paper ledger. Separate studies test hedges, baskets, execution, and recovery without promoting those candidates into the operating accounts.

The installed Mac trial uses simulated accounts only. The paper worker cannot sign an exchange order. It has no wallet, exchange account, capital allocation, or mainnet order path.

## Current result

The reserved BTC/ETH evaluation did not show a durable advantage over a simple trend rule.

| Check | Result |
| --- | --- |
| Carry blend, hourly diagnostic | +0.26% net, Sharpe 0.11 |
| 20/60-day trend benchmark | +21.92% net, Sharpe 2.54 |
| Carry blend with doubled costs | −7.79% net, hit the drawdown stop |
| SOL/XRP replication | −7.82% net |

The hourly BTC/ETH gain was smaller than net funding receipts. See the [validation report](docs/RESULTS.md) for the full comparison, corrections, and why promotion stayed blocked.

A saved dashboard snapshot is in [Snapshot.html](Snapshot.html). The original operator notes remain in [docs/README.md](docs/README.md).

## Quick start

Use Python 3.12 or later. The reference environment was Homebrew Python 3.14. The paper engine itself has no third-party dependencies.

```sh
python3 -m unittest tests.test_risk -q
python3 core/atlas.py --help
```

Open [Snapshot.html](Snapshot.html) to inspect the saved paper dashboard. Study pages live in [`reports/`](reports/). The longer operator guide is [docs/README.md](docs/README.md).

A fresh clone cannot reproduce every historical check. The `evidence/` archive is not published in this repository.

## Layout

| Path | Contents |
| --- | --- |
| `README.md` | Portfolio overview |
| `docs/` | Study notes, validation report, and operator procedures |
| `reports/` | Interactive HTML research pages |
| `Snapshot.html` | Saved paper dashboard |
| `dashboard.html` | Local dashboard template |
| `core/` | Paper engine, risk, ledger, service, and shutdown tools |
| `research/` | Study modules, grouped by market experiment |
| `tests/` | Offline unit tests |
| `requirements-*.txt` | Optional stream and testnet dependencies |
| `scripts/` | Local Mac shortcuts for the installed trial |

## Research map

- [Validation report](docs/RESULTS.md)
- [Forward protocol](docs/FORWARD.md)
- [Decision replay](docs/DECISIONS.md)
- [Shutdown verification](docs/STOP.md)
- [HYPE funding study](docs/HEDGE.md) and [hedge costs](docs/HEDGE_COST.md)
- [Carry transfer](docs/CARRY.md) and [carry forward test](docs/CARRY_FORWARD.md)
- [Basket study](docs/BASKET.md), [breadth](docs/BREADTH.md), [trend](docs/TREND.md), [mix](docs/MIX.md)
- [Execution](docs/EXECUTION.md), [queue](docs/QUEUE.md), [quotes](docs/QUOTES.md)
- [Factor hedge](docs/FACTOR.md), [intraday flow](docs/FLOW.md), [squeeze](docs/SQUEEZE.md)
- [Spread](docs/SPREAD.md), [leg risk](docs/LEG_RISK.md), [confidence](docs/CONFIDENCE.md)
- [Testnet controller notes](docs/TESTNET.md)

The matching HTML pages are listed in [docs/README.md](docs/README.md).

## Safety limits

Paper defaults used in the research system include a simulated $10,000 starting balance per account, exposure caps, a daily loss halt, a persistent drawdown halt, quote-age and spread checks, and an emergency stop. These limits bound the simulation. They are not a live-trading control system.

No automatic promotion path exists. A release would still require a fresh evaluation, a reconciled paper record, demonstrated recovery, and explicit capital authorization. That authorization has not been given.

## Limitations

- Atlas is paper research. It does not place live orders.
- The current strategy failed its release checks and trailed a simpler trend benchmark.
- Historical fills omit queue priority, live latency, and exchange outages during an order.
- The `evidence/` archive is not published, so checks that need those files cannot be reproduced from a fresh clone.
- Testnet signing, wallets, and real-fund deployment are outside this repository's approved use.
