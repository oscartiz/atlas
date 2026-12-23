# Is waiting for a passive fill worth the risk?

**Keep the existing execution policy.** In an eight-minute public sample, waiting saved an estimated **0.309 basis points** on 184 paired completions. It missed six orders that immediate crossing could finish and completed two that immediate crossing missed. The displayed-queue model failed one of the six prespecified checks. Counting only the orders that finished would hide this trade-off.

[Inspect every decision](../reports/Queue.html) · [Read the original protocol](../evidence/queue-protocol.json) · [Check the results](../evidence/queue-results.json) · [Compare the two connections](../evidence/queue-match.json)

## What changed the decision

The recorder followed BTC and ETH from **01:46:10 through 01:54:10 UTC on 21 December 2026**, with the end excluded. One public connection covered the entire schedule. The recorder received 4,260 best-price updates and 2,870 trade prints with venue timestamps in that interval. The full session counts also include a short lead-in. The recorder discarded 60 older subscription prints. All fills were hypothetical. No order was sent.

- **Fees explained the saving.** Lower fees saved 0.345 basis points per paired completion. Better prices on passive quantity added 0.042 basis points. Delayed crossing cost 0.079 basis points. Components are rounded separately. The queue route was cheaper in 76 matched cases, costlier in 69 and equal in 39. The worst paired outcome cost an extra 3.30 basis points.
- **A passive fill often preceded an adverse move.** At the fallback quote, the midpoint had moved against 24 of the 26 simulated passive fills relative to the posted price. The average signed move was −1.11 basis points, before fees. This diagnostic measures a short-term price move. Realized position losses were outside the study.
- **Waiting introduced six new misses.** Four ran out of displayed depth and two breached the price limit. For instance, the 01:46:10 BTC sale could immediately sell 0.002 BTC at $45,984. The best ask changed before arrival, so the model assigned no passive fill. By the fallback observation the bid was $45,953, outside the five-basis-point limit from the original $45,985 bid.
- **The queue matters.** A model assuming first place in line assigned passive quantity to 64 cases. The displayed-queue estimate assigned it to 26, with 20 completely passive. Crediting only trades strictly beyond the limit gave the same quantities as the displayed-queue model in this sample. Twelve cases included qualifying volume during the assumed cancellation interval.

The displayed queue had positive average savings in each asset and direction. Coverage, matched completion counts and both aggregate cost tests passed. The registered requirement of zero new misses failed. Neither an emergency exit nor an automated strategy should adopt the delay on this evidence.

## Completion and cost

The simulator scheduled 192 alternatives across 48 decision times. It had sufficient input for 192. All four routes completed 184 of those alternatives. The fee and cost columns use that common sample. Savings use each route’s own fully completed pairs against immediate crossing. All three cost columns are in basis points.

| Route | Any passive fill | Entirely passive | Completed | New misses | Fees | Total cost | Paired saving |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Immediate | 0 | 0 | 190 | 0 | 4.500 | 4.729 | — |
| Beyond only | 26 | 20 | 186 | 6 | 4.155 | 4.420 | +0.309 |
| Displayed queue | 26 | 20 | 186 | 6 | 4.155 | 4.420 | +0.309 |
| First in line | 64 | 46 | 186 | 6 | 3.657 | 3.853 | +0.876 |

### Displayed queue by market and direction

| Market | Side | Usable | Any passive fill | Matched completions | New misses | Recovered | Saving, bp |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BTC | Buy | 48 | 6 | 46 | 1 | 1 | +0.276 |
| BTC | Sell | 48 | 11 | 45 | 3 | 0 | +0.488 |
| ETH | Buy | 48 | 2 | 46 | 1 | 1 | +0.043 |
| ETH | Sell | 48 | 7 | 47 | 1 | 0 | +0.431 |

### Connection checks

| Instrument | New recorder quotes | Existing monitor quotes | Same time and book | Conflicting books | Median delivery difference |
| --- | ---: | ---: | ---: | ---: | ---: |
| BTC | 2,159 | 2,160 | 2,159 | 0 | 16 ms |
| ETH | 2,101 | 2,103 | 2,101 | 0 | 17 ms |

Both sockets agreed on all 4,260 shared updates. The median difference in local receipt time was 16 ms. The 95th percentile was 51 ms. The existing monitor recorded three further quotes with venue timestamps in the final 350 ms. It received them 57 to 484 ms after the window ended, beyond the recorder’s last receipt. All three fell after the final decision’s observation cutoff.

Every initial, arrival and fallback quote used in the simulation was independently present on the existing monitor with the same prices and quantities. That is 576 references, with buy and sell alternatives sharing 288 distinct quotes. This cross-check covers only best prices and sizes.

The arrival quote’s venue time was a median 499 ms after the scheduled decision. The fallback quote’s median was about five seconds after the decision. Actual request and cancellation times were never measured.

## How to read the replay

Every column in the [execution viewer](../reports/Queue.html) is one ten-second interval. Select a cell to see the original quote, the assumed arrival quote, the later fallback quote and the quantity left unfilled. Change the queue assumption to see how the same public events affect each route. Green means waiting cost less and orange means it cost more. Stripes mean at least one route left quantity outstanding. Grey indicates absent evidence or, in a different shade, equal cost.

The decision times and quantities came from the [protocol](../evidence/queue-protocol.json), locked before collection. Every ten seconds the simulator considered buying and selling 0.002 BTC and 0.060 ETH. These are separate alternatives on the same data. They do not form a portfolio or independent observations. None was submitted. This exercise tests execution for discretionary adjustments. It does not measure trading expectancy, model an emergency exit or change the operating accounts.

### Order timing

1. **Decision.** Use the most recent best bid and offer that arrived locally by the scheduled time and had a venue timestamp no later than that time. Require a venue age of at most 1.5 seconds.
2. **Arrival.** Allow 400 ms for a request to arrive. Use the first quote with an exchange timestamp at or beyond that point. An immediate buy takes the ask and an immediate sale takes the bid. A simulated passive order joins only if the same-side best price remains at its original level. When it has moved, the waiting route receives zero passive quantity and waits for the fallback. This convention can penalize waiting.
3. **Rest and cancel.** Leave a successful post in place for three seconds and allow 400 ms for cancellation. Count only qualifying prints strictly between arrival and assumed cancellation. Exclude the boundary timestamps because a block does not identify the hypothetical order’s priority. Track qualifying volume in the last 400 ms separately. In an actual integration, a timer cannot confirm cancellation or release quantity for a replacement order.
4. **Fallback.** At 4.4 seconds after the arrival quote, try to cross the remaining quantity using the next quote. Both types of crossing are limited to the displayed amount at the best price and five adverse basis points from the original opposite price. No extra depth is assumed.
5. **Missing observations.** Require both receipt and exchange time for each execution quote to fall no later than 1.5 seconds beyond its target. An uninterrupted subscription must span the interval from 1.5 seconds before the decision to nine seconds after it. Only messages received by that endpoint can count. A missing input removes the opportunity from every route and remains visible in the coverage totals.

The arrival and fallback timestamps select observed changes in the best prices or quantities. They are proxies for the market when an order might reach the exchange. The study cannot recover the precise book at a hypothetical arrival.

### What counts as a passive fill

Hyperliquid describes [price and time priority](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/order-book). Public messages leave the simulated order’s exact place in line unknown. The [WebSocket specification](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions) defines the quote and trade fields, including the trade key of block time, coin and trade ID. This analysis interprets B as the buyer initiating and A as the seller initiating, consistent with this [public feed reference](https://github.com/KonScanner/hyperliquid-trader-tracker/blob/main/docs/hyperliquid-api-map.md). The direction is an input assumption. The recorder discards participant addresses and transaction hashes.

A resting buy can receive volume from sellers trading at or below its limit. A resting sell can receive volume from buyers trading at or above its limit. Three estimates use the same price and interval.

| Estimate | Volume credited, capped at order size |
| --- | --- |
| Beyond only | Only trades at prices strictly beyond the limit |
| Displayed queue | Volume beyond the limit, plus at-price volume exceeding the displayed quantity ahead on arrival |
| First in line | All qualifying volume at or beyond the limit |

A displayed size decrease alone earns no fill. The model cannot tell which cancellations would have moved the hypothetical order forward. A real order might also alter subsequent trading. None of the three estimates is a guarantee.

### Cost and release rules

For a completed buy, implementation shortfall is the execution value less the value at the initial midpoint, plus fees. For a sale, reverse the price difference and add fees. Divide by requested notional at that midpoint and multiply by 10,000 to obtain basis points. The simulation uses the published [base fee schedule](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) of 1.5 basis points for maker fills and 4.5 for taker fills, without volume discounts.

A saving is the cost of crossing immediately minus the cost of waiting. Compare prices only on pairs where both paths finish. Also compare fees and costs on the smaller set where **all four** paths finish. A missed completion means immediate crossing filled the entire order and the comparison path did not. A recovery means the reverse. Partial paths carry explicit remaining quantity and have no assigned completion price. Dropping them from the cost comparison can favor waiting, so a new miss fails the screen regardless of the average saving.

The six conditions for further research require 90% usable inputs, 80% completion on every route, no new displayed-queue misses, positive average savings with the displayed queue, positive savings counting only trades beyond the limit, and positive displayed-queue savings for both directions on each market. These are engineering criteria for a longer study. They cannot authorize deployment.

## Reproduce the evidence offline

The [capture code](../research/queue/queue_capture.py) uses a public subscription and a heartbeat. The original recorder, selection clock, prices, order sizes and route assumptions are identified by the protocol’s source hashes. The captured sessions are in [the compressed public record](../evidence/queue-public.json.gz). An [independent reader](../research/queue/queue_check.py) uses exact fractions and both clocks to reconstruct the scheduled comparisons, including each exclusion, price collar, fill, fee and remaining quantity.

The [second connection audit](../research/queue/queue_match.py) verifies the original saved batches and compares their best prices and quantities with the experiment by instrument and exchange time. The evidence includes the [paired observations](../evidence/queue-match.json.gz) and [comparison report](../evidence/queue-match.json). Both connections use the same exchange. Agreement cannot detect updates omitted on both sockets, prove the trade feed complete or establish live fills.

Run from this directory. The commands below read the published evidence and use no network or credentials.

```sh
python3 -B -m unittest tests.test_queue_check tests.test_queue_routes tests.test_queue_match
python3 -B research/queue/queue_capture.py
python3 -B research/queue/queue_score.py
python3 -B research/queue/queue_match.py
python3 -B research/queue/queue_view.py check
```

The [results](../evidence/queue-results.json) contain the original source references, positive and negative decisions, fee and price components and outstanding quantities. The checksums detect changes relative to the local records. They provide no external timestamp attestation.
