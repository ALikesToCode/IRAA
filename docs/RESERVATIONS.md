# When should the routine queue wait?

A routing rule can implement its priorities exactly while spending capacity that a later hard job needs. This [offline replay](../iraa/reservations.py) changes just one decision. When the installed rule would use the fallback for routine work, the dispatcher may hold that job instead. It cannot reorder jobs, choose a different eligible seat, withhold hard work or override an expiry or reviewer exclusion. A held job cannot be reviewed later.

## Test fixed before the new replay

On the [original shift generator](SHIFTS.md), 194 of 8,750 hard jobs at seeds 0 through 249 were held after an earlier routine job used the fallback. Some would have been held anyway. For the new comparison use both sides of all six contrasts at seeds 2000 through 2249. Check the reference decisions with the installed pure selector. Each shift has its own synthetic starting ledger. No usage or dispatch calls are made.

| Rule | Decision when only the fallback can take routine work |
| --- | --- |
| Current | Take the routine job. |
| Next | Leave enough points for the next hard job if the fallback can take it before expiry. |
| Queue | Simulate all remaining hard jobs in order. Reserve the points used by the ones that fit before expiry. |
| Exclusive | Always hold. |
| Upper bound | Explore every legal sequence of accepting or holding these routine jobs. Maximize hard assignments first, then total assignments. |

**Primary comparison.** Queue against current. Count hard assignments gained and lost by minute, routine assignments gained and lost and the number of shifts with more hard work and no reduction in total assignments. Count shifts that lose work without a hard-job gain. The upper bound uses perfect hindsight and a priority choice. An assignment is a seat selection, never a claim that the work succeeded.

All reservations require advance information about the queue or a decision to leave the fallback idle. The exercise assumes fixed costs, no replenishment, one fallback, specified arrival minutes and no completed jobs during the shift. Job sequences are generated in related pairs, with hard jobs concentrated at fixed positions. The counts measure this workload alone. They do not estimate live demand, provider billing or the value of a job.

```sh
PYTHONPATH="$HOME/.local/share/blade-kde/lib" python3 -m iraa.reservations --installed
```

Omit `--installed` for a self-contained replay. Use `--start` and `--count` for a different set of seeds.

## Results on 3,000 new shifts

**Reserving enough for the next hard job recovered 88 hard assignments, but 98 of the 99 displaced routine jobs were reviews.** Counting all assigned jobs equally hides that tradeoff. A plan that saves an implementation while dropping its required review still needs someone to review it. Do not treat a held review as a waiver.

The installed selector agreed on all 36,000 reference choices. The current policy held 169 hard jobs after earlier fallback use by routine work. Replay showed only 88 additional hard assignments were possible by varying such decisions. Timing alone would have overstated that opportunity.

| Rule | Hard / 8,750 | Routine / 27,250 | All / 36,000 | Routine jobs using fallback | Routine gained / lost | Shifts with a hard gain and no lower total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Current | 6,481 | 24,609 | 31,090 | 395 | 0 / 0 | 0 |
| Next | 6,569 | 24,515 | 31,084 | 301 | 5 / 99 | 79 |
| Queue | 6,569 | 24,515 | 31,084 | 301 | 5 / 99 | 79 |
| Exclusive | 6,569 | 24,214 | 30,783 | 0 | 2 / 397 | 63 |
| Upper bound | 6,569 | 24,519 | 31,088 | 305 | 8 / 98 | 81 |

Next and queue made identical choices in this sample. They added a hard assignment in 88 shifts and lost none. Total assignments rose by one in three shifts, stayed flat in 76 and fell by one in nine. The five newly assigned routine jobs were all reviews. Exclusive use reduced total assignments in 267 shifts with no hard gain. Keeping capacity for the entire queue can differ from looking one job ahead in other schedules, as the [small counterexample](../tests/test_reservations.py) shows.

**One trace to reproduce.** At seed 2002, expiry contrast, first side, D starts with 21 points. Hard jobs at minutes 2 and 6 leave 11. At minute 9, two routine seats have expired and the other wrote the work under review. The current rule spends five fallback points on that review. The hard job at minute 10 costs seven and cannot fit. Holding the review makes that hard job possible. This also displaces the six-point review at minute 11. Compare `FDAAEDAED-DA` with `FDAAEDAE-D-A`. A dash is a hold.

The selector digest matches the [fleet audit](METHOD.md). The ordered samples and traces give SHA-256 `487a7b7d116bec2dd6ddaa1ca6e5d06aff192c0f70e0b25fbcf9897cd3764823`. Before changing a dispatcher, record the price of an unreviewed job, which reviews are mandatory and the expected cost of the next confirmed hard job. The simulation has no evidence that sacrificing a review is worthwhile.
