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
