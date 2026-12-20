# Who checks a review?

A new review can involve the same seat as a previous decision. If B reviews A and a later reviewer excludes only B, A can be selected again. If two reviews both exclude A, B can receive both. These schedules satisfy the [single exclusion rule](SHIFTS.md) and give different answers to a request for another independent opinion.

## Fixed comparison

Use 250 new seeds from 3000 through 3249, with twelve shifts per seed. Keep every job in its original position. Each review names a single earlier job. Following those references reaches the original assignment. Count the original and every requested review of it as one group, including sibling reviews and reviews of reviews. Exclude jobs without any requested review from the group denominator.

| Rule | Exclude on a review |
| --- | --- |
| Direct | The author of the job immediately under review |
| Ancestors | All seats on the path from the original assignment through that job |
| Distinct | Every seat already assigned anywhere in that group |

Keep unrelated jobs eligible for the same seats. Hold a review if its immediate source was held. Recompute availability, remaining points and active assignments along each new path. A held assignment spends no points. The installed selector checks the direct baseline using synthetic snapshots. The two alternatives change which seats the caller excludes. No real jobs run.

**Primary question.** How many groups have every requested assignment on a different seat under distinct versus direct? Count newly covered groups and losses by original job. Also show returns to the original author, reuse of a previous reviewer, all review assignments, hard assignments and total assignments. The ancestors rule measures whether excluding the full path also handles sibling reviews.

The job patterns are deliberately rich in linked reviews. They cannot estimate the frequency of the problem in the live fleet. A distinct instance can still use the same model and share its mistakes. Even a complete group records planned assignments only. An independent implementation check or a different set of evidence can matter more than a new seat.

```sh
PYTHONPATH="$HOME/.local/share/blade-kde/lib" python3 -m iraa.review_paths --installed
```

Omit `--installed` to run without a fleet installation.

## What the direct exclusion misses

**Of 7,498 groups with every job assigned, 2,936 reused at least one seat.** The direct rule kept every reviewer away from the job they wrote themselves. But 1,641 reviews of later work went back to the original author, and another 1,403 used a previous reviewer. These are review counts. One group can contain several such decisions.

| Exclusion | Every job assigned / 8,750 groups | Every job on a distinct seat / 8,750 | Reviews / 15,000 | Hard / 8,750 | Assignments / 36,000 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct | 7,498 | 4,562 | 13,747 | 6,395 | 31,008 |
| Ancestors | 6,406 | 4,961 | 12,619 | 6,389 | 30,323 |
| Distinct | 5,877 | 5,877 | 12,090 | 6,304 | 29,728 |

Excluding every seat in the group gained 1,362 groups with distinct assignments and lost 47. The net gain of 1,315 came with 1,702 lost and 45 newly assigned reviews, plus 91 fewer hard jobs. Excluding ancestors alone prevented all returns to the original author, but still reused a previous reviewer 1,445 times.

Two examples at seed 3000 show why. On the second priority shift, A wrote job 1. H reviewed it at minute 3. Excluding H let A check H at minute 11. The other rules held that review. On the second active-load shift, F wrote job 4. Both reviews at minutes 5 and 9 went to G even with ancestors excluded. Distinct held the second review. Neither hold means the review was satisfied.

**For a fresh second opinion, carry the original job id and every previous participant forward.** Use the selector's repeatable `--exclude` option for each seat that has to be independent. If no seat qualifies, keep the required review open. Decide explicitly when one review is sufficient. A stricter exclusion everywhere would leave more work waiting.

The direct baseline matched all 36,000 installed decisions. A separate replay constructed explicit exclusions from the earlier assignments and checked all 108,000 decisions across the three rules against the same installed pure selector. The [selector digest](METHOD.md) was unchanged. The ordered snapshots and paths gave SHA-256 `0a8cf7b18e06c17311646e02792f0f4e5373c14b427a6f02a1ffcebe499675d1`.
