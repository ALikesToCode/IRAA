# What would a 15% reserve cost the queue?

The [installed selector](METHOD.md#start-with-allocation) uses 15% to order routine seats. In the [review exercise](SEAT_REVIEWS.md#findings) all five settings approved spending the fallback while a routine seat still had 9% left. This raises two practical questions. What would the mistaken interpretation do over a shift? Would checking the balance at the start of a job even protect the reserve?

## Comparison specified before replay

Use both versions of all six [shift contrasts](SHIFTS.md#the-job) at seeds 5000 through 5249. Start each of the 3,000 shifts with a fresh ledger. Each point represents one unit of a synthetic 100-point allowance. Keep costs, roles, times, direct reviewer exclusion, inherited holds and the fallback rule fixed. Never dispatch a job.

| Rule | When can a routine seat take a job costing C points? |
| --- | --- |
| Priority | With at least C left. At 15 or more it qualifies for reset priority. |
| At start | With at least C and at least 15 left before the job. |
| After cost | With at least C + 15 left before the job. |

The alternatives exclude additional routine seats before the same ranking step. Fallback eligibility is unchanged. A review of a held job stays on hold. Every later choice uses the balances and assignments produced by its own rule.

**Primary question.** For each alternative, count previously assigned hard jobs lost and previously held hard jobs gained at the same minute in the same shift. Count individual reviews, all assignments and complete groups with distinct seats the same way. Count routine jobs using the fallback, routine choices made below 15 and jobs that take a routine balance from at least 15 to below 15. A seat that starts below the boundary has not crossed it. Keep the first example of each hard loss.

Repeat the comparison after adding 15 points to each routine opening balance. Leave the fallback alone. As a control, give every routine seat 95 points and require identical traces. Even assigning every routine job to one such seat could not bring it below 15 on this generator. Rebuild the primary and increased-balance decisions through the installed selector with the corresponding exclusions.

These shifts deliberately concentrate work near allocation boundaries. The generator keeps pairs that change an original decision. The variants share inputs and the higher balances are a sensitivity check on the same jobs. Counts describe scheduled work on these queues. They do not estimate live traffic, costs, worker quality or independent failure probabilities.
