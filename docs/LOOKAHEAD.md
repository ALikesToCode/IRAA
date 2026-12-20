# Can moving one job free an independent reviewer?

A queue may contain a capable second seat now and only one eligible reviewer later. This experiment asks whether one different routine assignment can preserve every job already served, with the same or lower use of the fallback. It runs only on synthetic copies. No fleet configuration or quota changes.

## Design before replay

Use the [distinct reviewer rule](REVIEW_PATHS.md) on both versions of six shift contrasts, seeds 4000 through 4249. Each version contains 12 jobs. The generator selects pairs that differ under the original selector. Counts on these difficult cases cannot estimate how often real queues have the same problem.

Run the whole shift with every previous participant in a review group excluded. Then consider changing the first choice to the second eligible routine seat at one minute. The replacement must also be routine. No voluntary hold, reassignment to fallback or change in hard-job eligibility is allowed at that step. Recalculate every later decision with the normal distinct rule. Drop any plan that leaves a previously served job waiting or increases total points charged to fallback. Require at least one extra assignment.

Choose the plan with the most hard jobs, then the most complete independent groups, then the most assignments, then lowest fallback debit and finally the earliest switch. Keep the original schedule if there is no qualifying plan. Compare the number of complete groups, individual reviews, hard jobs, assignments and fallback points to the distinct baseline. Check that the existing selector can reproduce the recorded choices offline with the corresponding exclusions.

## What if the queue changes?

In both directions apply the choice from one version of the shift to its sibling. Transfer only the proposed minute and the original and replacement seat IDs. If the same two routine seats are no longer first and second there, discard the suggestion. Otherwise take the second choice once and recompute the rest normally. Do not inspect later results before applying it. Count lost baseline jobs, groups and hard assignments, even if another job takes their place. Record the first gain and the first loss so both can be replayed. This deliberately stale plan tests whether checking local eligibility alone would protect later work.

## Results

One routine change filled **1,202 additional slots** across 1,152 of the 3,000 shifts. It completed another 901 independent review groups. The no-loss requirement and ceiling on fallback points are design constraints. The empirical result is how often a qualifying change existed. There were 36,000 job slots, 15,000 reviews, 8,750 linked groups and 8,750 hard requests.

| Schedule | Assigned | Reviews | Complete groups | Hard jobs | Fallback points |
| --- | ---: | ---: | ---: | ---: | ---: |
| Distinct baseline | 29,736 | 12,090 | 5,875 | 6,324 | 34,520 |
| Replan on current shift | 30,938 | 13,002 | 6,776 | 6,385 | 34,371 |
| Reuse the sibling suggestion | 30,237 | 12,524 | 6,298 | 6,348 | 34,391 |

Of the 1,152 suggested switches from the opposite versions, 691 still had the same first and second seats. The resulting shifts gained 531 assignments and lost 30. Losses occurred in 29 shifts and included 11 reviews and five hard jobs. Independent groups gained 434 and lost 11. Fallback use increased in ten shifts. **Check the whole queue again when facts change.** Seeing the same two available seats at the proposed minute did not preserve the original guarantee.

* At seed 4000, priority, side 0, assigning A instead of H at minute 3 left H free to review that decision at minute 11. The trace changed from `CGHHCGHAA--H` to `CGAHCGHCA-HH` with 12 fallback points on either path. Only the minute 3 choice was forced. Later choices followed from the new balances and review exclusions.
* At seed 4007, priority, side 0, a switch from D to F at minute 5 filled an extra review. On side 1, D started with 14 points instead of 15. The same switch was still feasible, but changed `EGDEDGEF---D` to `EGDEFGED----`, losing the last job. Replanning on this version kept the original schedule.

The [installed selector](METHOD.md) matched 108,000 proposed choices with the indicated exclusions. The ordered sample digest was `3b47a0ab86ec1f8f765e05e78de63ab591b63f1011b39b2db0b2048044067752`. Reproduce with `python3 -m iraa.lookahead_audit`. Add `--installed` with the local Blade library on `PYTHONPATH` to repeat the independent check. Neither command assigns real jobs. Real queue costs, stale status, tasks arriving later and work finishing early can change the result.

## Try a de-identified queue offline

Run these commands in a new directory for outputs, with IRAA installed or from the repository using new filenames. The snapshot and plan stay local. Verification recomputes the entire decision and compares the snapshot digest. It exits with status 1 on a changed plan or input, even if the new trace happens to be identical. Status 2 indicates an invalid file or command.

```sh
set -C
python3 -m iraa.queue_plan --example > queue.json
python3 -m iraa.queue_plan --snapshot queue.json > proposal.json
python3 -m iraa.queue_plan --snapshot queue.json --verify proposal.json
```

Use the column order from the example. Replace account names with distinct single uppercase letters and use exactly one fallback. Provide integer points, days to reset, active jobs and the first minute the seat is no longer available. Supply one to twelve requests in order. Each costs positive points. Reviews reference an earlier job by its one-based position. Other jobs have zero in that column. The simulation assumes no refill or job completion during the shift. Its points are a planning input. They cannot predict the provider charge.

The example should add job 11 and leave job 10 waiting. A switch is the one intentional change. Read the entire proposed trace before using it because later decisions can also move. If there is no qualifying switch, the proposed and baseline schedules match. The command never connects to a provider.
