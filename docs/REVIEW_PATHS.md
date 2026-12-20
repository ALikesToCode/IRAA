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
