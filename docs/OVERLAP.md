# How many workbooks would you buy?

Five teachers took a course that ran for five days, A through E. Each teacher who missed at least three days needs one make-up workbook. The printer charges 100 credits per copy. You have to order today, before the office can tell you who was absent. You cannot return copies or order more.

The office sends you these counts. Each pair counts everyone who missed both days, even if they missed other days too.

| Day | A | B | C | D | E |
| --- | ---: | ---: | ---: | ---: | ---: |
| Absent | 2 | 2 | 2 | 4 | 1 |

| Pair | AB | AC | AD | AE | BC | BD | BE | CD | CE | DE |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Absent on both | 1 | 1 | 2 | 0 | 1 | 2 | 0 | 2 | 0 | 0 |

What is the smallest order that guarantees everyone who qualifies gets a copy? Write down your order and try to make an attendance list that would use every copy. Can another list with the same counts need more?

<details>
<summary>Check the order and the two possible lists</summary>

**Buy three workbooks for 300 credits.** Each column below is a possible list. Letters show the days a teacher missed.

| Teacher | First list | Second list |
| --- | --- | --- |
| 1 | ABD | ABCD |
| 2 | ACD | AD |
| 3 | BCD | BD |
| 4 | D | CD |
| 5 | E | E |

In the first list three teachers qualify. In the second, just one qualifies. Check the AB, AC and BC counts. In the first list they refer to three different people. In the second, all three counts come from teacher 1.

Could a fourth teacher qualify? The one person who missed E missed no other day. To qualify, anyone else has to miss at least two of A, B and C, even if they also missed D. That puts them in at least one of AB, AC and BC. Those counts sum to three. No list can require a fourth copy.

Ordering one copy risks leaving two teachers without books. Ordering five spends 200 credits on copies you can already prove you will never need.

</details>

This practice example uses invented numbers. The [workbook study](OVERLAP_TRIAL.md) uses four larger districts and checks both reports from each one. See the [aggregate results](OVERLAP_RESULTS.json).
