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

## What changed

**A check at the start left the reserve almost as exposed.** On the original balances it prevented starting a job below 15. It still let 6,400 debits take a routine seat below 15, compared with 6,401 under the installed priority rule. The cost-aware check prevented every crossing, at a steep cost to the queue.

Each condition had the same 36,000 slots, including 8,750 hard jobs and 15,000 reviews. A group counts only if the root and every linked review got different seats. There were 8,750 such opportunities. A crossing is a seat balance dropping below 15. A low start is a job accepted while already below 15. Neither includes the fallback.

| Opening balances and rule | Assigned | Hard | Reviews | Distinct groups | Routine jobs on fallback | Low starts | Crossings |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original, priority | 31,053 | 6,482 | 13,691 | 4,569 | 389 | 9,411 | 6,401 |
| Original, at start | 23,182 | 5,811 | 8,675 | 2,199 | 2,601 | 0 | 6,400 |
| Original, after cost | 18,726 | 4,920 | 6,346 | 914 | 3,457 | 0 | 0 |
| Add 15, priority | 32,602 | 6,494 | 14,248 | 3,658 | 284 | 1,205 | 2,239 |
| Add 15, at start | 31,486 | 6,491 | 13,907 | 3,676 | 376 | 0 | 2,239 |
| Add 15, after cost | 30,385 | 6,452 | 13,370 | 3,962 | 502 | 0 | 0 |

The next table shows **lost / gained** compared with priority at the same opening balances. Moving a hold from one hard job to another counts as one gain and one loss. Losing a review can also break an entire group.

| Alternative | Hard | Reviews | All slots | Distinct groups |
| --- | ---: | ---: | ---: | ---: |
| Original, at start | 681 / 10 | 5,030 / 14 | 7,901 / 30 | 2,669 / 299 |
| Original, after cost | 1,574 / 12 | 7,371 / 26 | 12,378 / 51 | 3,882 / 227 |
| Add 15, at start | 3 / 0 | 341 / 0 | 1,116 / 0 | 21 / 39 |
| Add 15, after cost | 42 / 0 | 884 / 6 | 2,225 / 8 | 126 / 430 |

At higher opening balances the after-cost rule lost 42 hard jobs and gained none. It filled fewer reviews but completed 304 more groups on distinct seats. The selector excludes only the direct author, so a third participant can still be the original worker. Measure [review independence](REVIEW_PATHS.md) directly if the team needs it.

### First displaced hard job

At seed 5000, priority contrast, side 0, routine C has 15 points. The first job costs eight. Both priority and the start check assign C, leaving seven. At minute five a seven-point review can go to G, which has 13. The start check excludes G, so fallback D takes the review. After the next hard job D has one point left, too little for minute ten. Under priority D has eight left and takes it.

* Priority gives `CDEEGDECGD--`. All three hard jobs fit.
* Checking at the start gives `CDEEDD------`. The last hard job waits.
* Protecting the closing balance gives `DDED--------`. The fallback takes the first and fourth jobs. Both later hard jobs wait.

Use the current rule when 15% is a preference for reset order. For a binding reserve, estimate the debit first, protect the balance after it and evaluate the effect on the [fallback queue](RESERVATIONS.md). Actual costs can differ from the estimate. A start threshold alone provides no guarantee.

## Reproduce

The [replay](../iraa/cutoff.py) checked 216,000 choices with the installed [selector](METHOD.md#start-with-allocation), including the additional exclusions for each alternative. On all 3,000 ample-balance controls, all three traces agreed. The ordered sample digest was `8758a696fbc3c80f4df9343d3b6443102e92cc8387891f5882dea13f8c793804`.

```sh
python3 -m iraa.cutoff
PYTHONPATH="$HOME/.local/share/blade-kde/lib" python3 -m iraa.cutoff --installed
```

For one de-identified queue, use `python3 -m iraa.cutoff --snapshot shift.json` with the [queue snapshot format](LOOKAHEAD.md#try-a-de-identified-queue-offline). The report shows choices by minute, closing balances in seat order and displaced hard jobs. It uses only the supplied facts and performs no live lookup.
