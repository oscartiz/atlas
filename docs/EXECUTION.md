# Can the full basket trade?

**Research decision · Check every leg before attempting any opening sale.** In 350 simulated requests this avoided 68 incomplete baskets without losing a single complete basket at displayed depth. Requiring twice the depth changed no instructions. A large reduction in available size after the decision still produced ten partial baskets. Keep explicit recovery for each leg. The strategy remains outside the running accounts.

[Inspect the orders and price levels](../reports/Execution.html) · [Read the strategy study](BREADTH.md) · [Review the machine-readable findings](../evidence/ioc-results.json)

## Results

We collected 560 public books over 14 windows from 23:19:55 to 23:31:07 UTC on 20 December 2026. No observation failed or crossed the hour. Two calculations agreed on all 11,965 simulated order attempts across 2,100 alternative paths. Of these attempts, 11,925 filled at least partly. Every simulated short was closed by the last observation.

| Later depth | Opening rule | Full | Incomplete | No entry | Closed on first try | Closed after retry | Round-trip cost |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Displayed | Per leg | 280 | 68 | 2 | 338 | 10 | 10.27 bp |
| Displayed | All legs required | 280 | 0 | 70 | 275 | 5 | 10.26 bp |
| Displayed | Double depth | 280 | 0 | 70 | 275 | 5 | 10.26 bp |
| 10% | Per leg | 270 | 78 | 2 | 325 | 23 | 12.19 bp |
| 10% | All legs required | 270 | 10 | 70 | 263 | 17 | 12.20 bp |
| 10% | Double depth | 270 | 10 | 70 | 263 | 17 | 12.20 bp |

The three entry columns sum to 350 for each row. Closing counts include every path with at least one filled unit. A basis point is 0.01%. Costs include fees and midpoint movement during the reversal. Summing these independent tests does not produce the performance of one trading account.

**The main avoidable risk came from opening only part of the requested basket.** At displayed depth, 84 proposed leg increases exceeded the spread limit. RUNE accounted for 32 of these vetoes, SEI for 28, BANANA for 14 and kSHIB for 10. The per-leg rule went ahead with the remaining legs on 68 occasions. Immediately unwinding those 68 exposures cost a combined $23.67 in the simulations. That figure cannot predict the result of holding them for a week.

**The apparent success rate depends on a small number of windows.** With all legs required, the number of full entries at displayed depth ranged from 7 to 24 out of 25 in each window. Among requests involving two or more markets, 239 of 308 fully entered and closed. With 10% of later depth, that fell to 229. Nine of the ten incomplete entries involved RUNE and one involved SEI. Those ten cases occurred in seven windows.

**Exits can require more than one attempt.** All five baskets that required retries at displayed depth in the all-legs comparison involved the same ZRO move in the first window. All five needed the final attempt. With 10% available, 12 closed on the second attempt and five on the third. The median time from the order decision to the next exchange book timestamp in the displayed all-legs case was 2.902 seconds, ranging from 1.840 to 4.507 seconds. These observations are much too limited to guarantee an exit.

### Two orders worth inspecting

Open the [interactive report](../reports/Execution.html) and select **All legs required**.

- **Displayed depth, window 1, basket 2.** The simulated ZRO sale filled 136.9 units. The first buyback obtained 14.6 at or below its 0.68564 limit. The second attempted only the remaining 122.3, with none available inside 0.68610. A new 0.68677 limit on the third attempt closed the remaining 122.3. The TRX leg closed on the first attempt. The whole reversal cost about $0.31.
- **10% available, window 5, basket 23.** The RUNE sale filled 332.5 of 416.8 units. The unfilled 84.3 expired. The first buyback closed 330.9 units. The next order requested exactly the residual 1.6. DOT was fully sold and bought back. This basket cost about $0.23 to reverse.

The midpoint tolerance correction described below changed **zero of 560** decisions about book validity. The only data available on missing confirmations comes from the synthetic tests. None occurred in these public samples.


## What the experiment measures

The [earlier capacity check](BREADTH.md#could-the-orders-have-filled) required both a first and a second quote to support both directions within a price allowance. It screened 69 of 150 complete baskets as feasible. A real decision cannot see the second quote. This experiment commits quantities and limit prices using only the first observation and tests the outcome on the next book. The clock, fill model and public observations differ across the studies. Their rates cannot be interpreted as a change in trading performance.

The [recorded design](../evidence/ioc-design.json) takes all 84 short increases across 25 historical rebalances in the earlier [base scenario](../evidence/breadth-execution.json). The same dollar sizes are applied to current books, starting independently from flat with simulated capital of $10,000. The requests contain one to six markets. Three requests contain only one market. Replaying each request on each of 14 windows gives 350 cases per rule and depth assumption, including 308 with multiple legs.

The study isolates **execution of the proposed increases**. Existing positions, reductions of earlier holdings and weekly holding returns are outside the experiment. These requests are historical examples, with no claim that the model would open them today.

### From quote to confirmed inventory

1. Take five successive quotes in each window from Hyperliquid’s [public information API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint). Start windows 50 seconds apart. Pause two seconds between finishing one download and starting the next. A frame contains market context and sequentially collected books for TRX, kSHIB, UNI, SEI, RUNE, ZRO, DOT and BANANA. The books can have different timestamps.
2. Validate each side, timestamp, lot and tick. A book at receipt can be at most ten seconds old or two seconds ahead. Its mark must be within 1% of its midpoint. An order needs a subsequent book timestamp later than both its decision time and the earlier book timestamp, within 15 seconds of the decision. This delay includes sampling time and does not measure exchange matching latency.
3. Size every initial sale by dividing requested dollars by the first midpoint and rounding down to a [valid size increment](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size). Cap requests at $650 per leg and $1,300 per basket. These caps apply to proposed sizes at the initial midpoints. Subsequent market values can exceed them. Require at least $12 at the sell limit, a spread of at most 5 basis points and sufficient visible depth in both directions.
4. Set the order limit 10 basis points from the decision midpoint and round inward to a legal tick. Set all initial instructions before consulting another book. Sweep only levels at or better than this fixed price. The unfilled quantity expires under the [immediate-or-cancel convention](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/exchange-endpoint). A good average price cannot compensate for an individual level beyond the limit.
5. At the next observation, issue a simulated buy for exactly the confirmed outstanding short. Use a fresh limit for this new order. A wide spread or a small remaining position does not veto a reduction. The same price band still applies. Try up to three times. Each attempt can reduce only the units left after the preceding fill. There is no further opening order.
6. A missing or unusable book after a simulated instruction leaves the outcome unknown. Freeze that leg while continuing to reduce confirmed shorts elsewhere. Report any unidentified or nonzero inventory explicitly. A real exchange connection would require reconciliation against order status and fills before retrying.

| Rule | Condition for initial sale |
| --- | --- |
| Per leg | Each market can trade independently after passing its own checks. |
| All legs required | Every market must pass before any order is attempted. |
| Double depth | Every market must show at least twice the requested size on both sides. The submitted size stays unchanged. |

The three rules share prices, costs and the same window for each request. Each simulation gets its own copy of the book. The stressed case makes only 10% of each subsequent level available, rounded down per level. The initial screen cannot see that reduction. This tests an abrupt withdrawal of displayed size. It does not estimate the probability of such an event.

### Reading the results

A full entry fills every requested leg to its rounded size. A partial entry sells some units without completing the original basket. A per-leg veto can cause an incomplete basket even when each submitted order fills in full. No entry includes both abstentions and attempted orders with zero fills. A missing opening confirmation is reported separately. **Entry completeness and closing success answer different questions.** A fully entered basket can leave a residual after the final buyback.

The cost calculation includes only paths with confirmed sales and all inventory closed. For a short, sale shortfall is the original midpoint value of the filled units less sale proceeds. Buy shortfall is the cover cost less the buy order’s midpoint value. Add the midpoint movement between these decisions and [perpetual taker fees](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) of 4.5 basis points per fill. Divide by confirmed sale proceeds on those same closed paths to express total round-trip cost in basis points. Different rules can close different sets of baskets. A lower cost on that subset does not establish a better rule.

All five observations must fall in the same UTC hour. There is no modeled hourly settlement across the immediate reversal. Any residual inventory remains exposed to subsequent price changes and possible funding. The largest residual uses first midpoints and assumes the largest possible remaining quantity on any unknown order. It is an exposure estimate, never a bound on future loss.

The recorded markets share shocks. The 25 sets of sizes reuse the same books. No trade reaches the exchange, so a snapshot cannot demonstrate an actual fill, simultaneous execution, priority, queue effects, price response or recovery after a real network failure. This experiment supplies no statistical trading edge, paper time or live approval.

## Audit and reproduction

The design was recorded at 23:19:49 UTC on 20 December 2026 before collection. The [first implementation record](../evidence/ioc-implementation.json) at 23:21:41 UTC followed two windows. Synthetic boundary tests identified a denominator error in both the [original simulator](../evidence/ioc-engine-first.txt) and [original checker](../evidence/ioc-audit-first.txt). They used a 1% tolerance relative to the mark. The design specifies the midpoint. The [correction](../evidence/ioc-correction.json) at 23:23:54 UTC followed five windows, before calculating results on the new public observations. It also added an independent check of each entry veto reason. The public collector and the decision rules in the recorded design stayed fixed.

The [public books](../evidence/ioc-books.json.gz) are linked in acquisition order. The [order archive](../evidence/ioc-orders.json.gz) records each proposed limit, quantity, later timestamp, fill, fee, canceled remainder and terminal position. The [results](../evidence/ioc-results.json) bind both files and both versions of the implementation. The hashes and local timestamps can detect inconsistent copies. They supply no independent time attestation.

The simulator uses decimal arithmetic. The second calculation reconstructs eligibility and order limits using integer microdollars. It tracks quantities in tenths of a unit with each market’s lot increment enforced, and trade values in ten-millionths of a dollar before fees. It independently checks each order and replays the account. A malformed tick or lot stops publication of the audit even if the simulator already classified the quote as unusable. The visual report reconstructs the contributing levels and checks the dollar total again.

From the source folder, these commands run offline.

```sh
python3 -B research/ioc/ioc_samples.py
python3 -B research/ioc/ioc_score.py
python3 -B research/ioc/ioc_view.py
python3 -B -m unittest tests.test_basket_ioc tests.test_ioc_check
```

The tests include missing confirmations, reordered timestamps, one-sided depth loss, unfilled remainders, later cover attempts, malformed prices and quantities, and deliberate changes to archived orders. They include 960 randomized paths on synthetic books with a fixed seed. The running accounts, kill switch and registered forward review are independent of these commands.
