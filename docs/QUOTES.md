# Can the primary paper account exit at the best prices?

[Live monitor on this Mac](http://127.0.0.1:8783/) · [Recorded recovery drill](../reports/Quotes.html) · [Drill report](../evidence/touch-report.json) · [Delayed exits](../evidence/touch-delay-result.json)

**In 68 of 677 observations, the best displayed prices lacked enough size for a full exit.** The new monitor shows when that happens. It follows the BTC and ETH positions of the primary paper account. It cannot submit or cancel an order, write to the trading ledger, change a risk limit, or add paper hours. The original paper decisions and scores continue on their existing schedule.

## Reading the monitor

**Next thin quote** jumps to a sample where at least one position exceeded the best available quantity. The orange marks show these samples. A missing blue value means the full exit could not be priced at the best levels. A gap in both lines separates sessions or unavailable observations. Choose a point with the slider or arrow keys to see the position, prices, quantities and the age of the older quote at receipt.

The green line estimates account equity from the midpoint of each market. The blue line estimates equity after closing both positions. To close a short, buy at the best ask. To close a long, sell at the best bid. The estimate charges one additional basis point of adverse slippage, then a [4.5 basis point taker fee](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) on each executed notional. Already recorded funding remains in cash. Prices and quantities can change before an order arrives.

The live view refreshes around every five seconds and covers up to 60 recent batches. It reports when its source is unavailable, when observations go stale, and when a fresh price exists without usable account data. The retained chart can show the last known sample during a disconnection. **Never treat this display as an executable quote.**

## Two interruptions in public market data

From 00:47:12 to 00:50:24 UTC on 21 December 2026 the observer received 750 BTC and 686 ETH updates. It formed 677 pairs of fresh prices. The median difference between venue timestamp and local receipt was 332 ms. The 95th percentile was 480 ms. The oldest price in any accepted pair was 969 ms old. These differences include clock offsets.

The primary account held simulated shorts of 0.01603 BTC and 0.3226 ETH. The four linked paper checkpoints agreed with a replay of the account’s transactions, inventory and risk state. No midpoint limit warning occurred in the sample.

| Recorded event | Last pair UTC | First fresh pair UTC | Gap |
| --- | --- | --- | ---: |
| Restart after display error | 00:47:33.282 | 00:47:55.219 | 21.937 s |
| Deliberate socket closure | 00:48:54.416 | 00:48:57.124 | 2.708 s |

The first process exited when a progress formatter indexed a missing heartbeat field. It had already committed four batches. After correcting the formatter, I explicitly resumed the drill from the same archive. The 21.937 seconds include time spent correcting the code and restarting the observer manually. The second disconnection was intentional. The worker resubscribed on its own and verified both venue timestamps after the break. No earlier quote was carried into either new session.

In 609 observations both legs fit. The median estimated cost on those samples was $0.70 and the maximum was $0.78. BTC alone was short of size 47 times, ETH alone 15 times, and both 6 times. In one uninterrupted group with the same frozen inventory, the midpoint equity fell $0.37 below the lower of its first and last values. These are dependent observations from a short interval. A visible level can disappear, and more quantity may exist at worse prices. Neither the costs nor the fractions estimate actual live fills.

## What delay changes

[Inspect each simulated order](../reports/Delay.html). Choose the delay, then select a time to compare the same two shorts under both price limits. **Next open position** jumps to a case with inventory remaining after two attempts. Changing delay keeps the same decision selected.

The [plan](../evidence/touch-delay-plan.json) locked the calculation 70.952 seconds before the first sample. The independent observer recorded public prices from 00:56 to 01:00 UTC on 21 December 2026. Each ten-second interval contributed at most one starting decision, using the first eligible pair in its first second. Missing or ineligible intervals could not be replaced. The tests reuse the same inventory and market conditions.

Each case starts from the recorded paper position. One limit is the current best executable price. The other allows ten basis points beyond it and rounds inward to a legal tick. After the chosen delay, the first pair must have both exchange timestamps at or after the deadline. The local receipt must follow within 1.5 seconds. A different session or late observation leaves the result unknown.

Each simulated immediate-or-cancel order consumes at most the displayed best size within its limit. If any known amount remains, a single second attempt can reduce only that amount at a refreshed ten basis point limit. No unknown outcome is retried. Opening new exposure is impossible. Cost equals initial midpoint equity less simulated final cash on fully closed paths, including 4.5 basis points per fill. Price moves and displayed spreads enter the actual simulated fill prices. No additional slippage charge or funding boundary is included.

All 24 starting decisions qualified. The six rows reuse those 24 decisions, giving 144 simulations. No outcome was unknown. The last two columns show dollars per full exit and exclude any path still holding inventory.

| Delay | Initial price limit | Flat on first attempt | Retried | Flat after up to two attempts | Still exposed | Median cost | Highest cost |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 250 ms | Best | 17 | 7 | 22 | 2 | $0.577 | $0.786 |
| 250 ms | 10 bp | 22 | 2 | 24 | 0 | $0.577 | $0.785 |
| 1 s | Best | 13 | 11 | 23 | 1 | $0.577 | $0.946 |
| 1 s | 10 bp | 21 | 3 | 24 | 0 | $0.577 | $0.898 |
| 2 s | Best | 12 | 12 | 23 | 1 | $0.577 | $1.042 |
| 2 s | 10 bp | 23 | 1 | 24 | 0 | $0.585 | $0.994 |

**At two seconds, the wider limit cut the number of retries from twelve to one.** One best-price simulation still held a short of 0.01554 BTC after the second attempt. At one second, 0.01581 BTC remained in one case. At 250 milliseconds, two cases left shorts of 0.0902 and 0.3138 ETH.

Among pairs where both policies finished flat, the wider limit changed the average cost by −0.20 cents, +0.34 cents and +0.35 cents respectively in order of increasing delay. That comparison omits the cost of ultimately closing the four residual positions. Even a small observed cost difference gives little assurance about a fast market. This model assumes displayed size remains available at the selected quote and ignores competing orders, order acknowledgments and deeper levels. It cannot demonstrate a live fill rate, an optimal limit or an investment return. The paper execution policy is unchanged.

## When funding settled

The [hourly replay](../evidence/touch-hour.json) connects the last batch of the delay study to the [first training hour](FLOW.md#first-training-example). At 01:00 UTC the account still reflected the previous hour. The WebSocket stayed connected and the observer withheld valuations on 140 paired quotes. The paper ledger posted two funding debits totaling $0.00040534 at 01:00:29.850 UTC. Quantities stayed unchanged.

The first new valuation used the updated balance and two fresh prices at 01:00:31.039 UTC. The [seven subsequent batches](../evidence/touch-hour.json.gz) include the waiting interval and the first 24 valuations after recovery. This gap matters to an operator. Price observations continued while the monitor could give no current estimate of portfolio equity.

## Operating the companion

The login service `local.atlas.hyperliquid.quotes` uses a separate isolated process and the [official public WebSocket](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket). It subscribes only to the BTC and ETH [best-bid-and-offer channels](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions). It makes no REST requests and consumes no account or order stream. It loads [websocket-client 1.9.2](https://pypi.org/project/websocket-client/1.9.2/) from a private directory checked against a fixed manifest. The observer contains neither the trading SDK nor a secret provider.

- The collector checks subscription acknowledgements, [price ticks and quantity precision](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size), positive uncrossed prices, positive order counts and increasing exchange times. It pairs two previously unused updates no more than 400 ms apart, both received by 1.5 seconds after their exchange times. A newer update can supersede an unpaired one. Unmatched updates expire at batch boundaries.
- The observer requests a [heartbeat](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/timeouts-and-heartbeats) every 15 seconds. A missing reply after five seconds, a malformed quote, or six seconds without a usable pair closes the session. Retry delays start at two seconds and double to a maximum of 60 seconds. A fresh connection discards unpaired prices and preserves the last committed exchange timestamp for each market.
- The observer reads the primary ledger through a read-only transaction. Each batch uses the account available when it starts. The paper checkpoint must be within 90 seconds, no later than either quote, and in the same UTC hour. The observer skips valuations during missing or unsettled account data, after an independent stop marker or across an unconfirmed hourly funding boundary. A new paper fill can arrive during the batch. Midpoint estimates reference the frozen position, so they can temporarily differ from the latest paper inventory.
- Warnings compare midpoint equity with the recorded day opening value and paper peak. They also check gross dollar exposure, gross leverage and per-market exposure. They are observational. Only the [existing controls](STOP.md) can halt or alter paper trading. Keep the original controls available.
- Compressed batches commit roughly every five seconds or earlier on a disconnect. The rolling SQLite archive retains up to 18,000 batches, approximately 25 hours at five seconds per batch. It can lose the current uncommitted batch on a crash. A process restart checks retained records before appending. Hashes detect damaged or missing links, but a coordinated rollback of all local evidence can escape detection. The bundled research intervals have separate frozen copies.
- The dashboard binds to `127.0.0.1:8783` and shows paper data accessible to local clients. It supports only reading. There is no account login on this local endpoint. Keep it on the Mac. If the port is unavailable, quote collection can continue and the listener retries. Closing the page leaves the observer running.

Run these commands from the original installation on this Mac.

```sh
python3 -B research/touch/touch_core/service.py show
python3 -B research/touch/touch_core/service.py check
python3 -B research/touch/touch_core/service.py verify
```

The initial check needs at least one committed batch. After login or restart, allow time for the feed to connect. The check reconstructs up to twelve recent batches. Verification checks the installed source, client files, schedule and full retained chain. Use `python3 -B research/touch/touch_core/service.py disable` to stop only this observer and `python3 -B research/touch/touch_core/service.py start` to resume it. Neither command stops paper positions. The observer cannot protect the account during sleep, loss of connectivity or a service failure.

## Reproduce the evidence offline

Use Python 3.12 or later from the included source folder. The offline commands require only the standard library. Do not run a collector or install a second copy to reproduce the study.

```sh
python3 -B research/touch/touch_proof.py
python3 -B research/touch/touch_view.py check
python3 -B research/touch/touch_delay.py
python3 -B research/touch/touch_cost.py
python3 -B research/other/delay_view.py
python3 -B research/touch/touch_hour.py
python3 -B -m unittest tests.test_touch_feed tests.test_touch_exit tests.test_touch_tape tests.test_touch_transport tests.test_touch_delay tests.test_touch_cost
```

The [restart archive](../evidence/touch-drill.json.gz) includes the recorded public updates and simulated transactions used to verify the four balances. The [delay archive](../evidence/touch-delay.json.gz) begins at the batch named in the registered plan and extends past the final boundary. The latency experiment evaluates only its registered window. A second implementation uses rational arithmetic to reconcile the simulated prices, sizes, fees, cancellations and residual positions.

