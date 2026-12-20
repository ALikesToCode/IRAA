# Can moving one job free an independent reviewer?

A queue may contain a capable second seat now and only one eligible reviewer later. This experiment asks whether one different routine assignment can preserve every job already served, with the same or lower use of the fallback. It runs only on synthetic copies. No fleet configuration or quota changes.

## Design before replay

Use the [distinct reviewer rule](REVIEW_PATHS.md) on both versions of six shift contrasts, seeds 4000 through 4249. Each version contains 12 jobs. The generator selects pairs that differ under the original selector. Counts on these difficult cases cannot estimate how often real queues have the same problem.

Run the whole shift with every previous participant in a review group excluded. Then consider changing the first choice to the second eligible routine seat at one minute. The replacement must also be routine. No voluntary hold, reassignment to fallback or change in hard-job eligibility is allowed at that step. Recalculate every later decision with the normal distinct rule. Drop any plan that leaves a previously served job waiting or increases total points charged to fallback. Require at least one extra assignment.

Choose the plan with the most hard jobs, then the most complete independent groups, then the most assignments, then lowest fallback debit and finally the earliest switch. Keep the original schedule if there is no qualifying plan. Compare the number of complete groups, individual reviews, hard jobs, assignments and fallback points to the distinct baseline. Check that the existing selector can reproduce the recorded choices offline with the corresponding exclusions.

## What if the queue changes?

In both directions apply the choice from one version of the shift to its sibling. Transfer only the proposed minute and the original and replacement seat IDs. If the same two routine seats are no longer first and second there, discard the suggestion. Otherwise take the second choice once and recompute the rest normally. Do not inspect later results before applying it. Count lost baseline jobs, groups and hard assignments, even if another job takes their place. Record the first gain and the first loss so both can be replayed. This deliberately stale plan tests whether checking local eligibility alone would protect later work.
