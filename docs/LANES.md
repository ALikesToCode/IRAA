# Can the school save 300 credits on its shuttle?

Try this seven-row practice sheet with a pencil. It uses smaller, public tables than the [eight trial visits](LANES_TRIAL.md).

A dispatcher knows the row. A driver knows the column. Each cell names one blocked bay. The other two bays are open. Every row can occur with every column.

Before the trip, give each row one signal. Use the digits 1 through 4. When a row comes up, the dispatcher sends just that digit. The driver knows your plan. For the column they see, the radio selects the lowest bay open for **every** row with that signal. If those rows block all three bays, the shuttle stops.

Three distinct signals are included. A fourth costs 300 credits. Keep the shuttle running in every case, then save the rental if you can.

| Row | 1 | 2 | 3 | 4 | 5 |
| --- | --- | --- | --- | --- | --- |
| A | 2 | 1 | 1 | 1 | 1 |
| B | 1 | 1 | 1 | 2 | 2 |
| C | 1 | 2 | 2 | 1 | 3 |
| D | 2 | 1 | 3 | 2 | 3 |
| E | 2 | 3 | 2 | 3 | 1 |
| F | 3 | 2 | 3 | 3 | 1 |
| G | 3 | 3 | 1 | 3 | 2 |

1. Write one digit for each row from A to G. Can you manage with three signals?
2. Change only the first cell. For A in column 1, bay **1** is now blocked. Can you still manage with three signals?

<details>
<summary>A hint if you get stuck</summary>

Two rows can share a signal because two blocked bays always leave a third open. With seven rows and just three signals, at least one group needs three rows. Find a triple that never blocks all three bays in a column.

</details>

<details>
<summary>Check the original order</summary>

Try **1223131**. Signal 1 groups A, E and G. In column 1 those rows block bays 2, 2 and 3, so the driver takes bay 1. Across the five columns the driver can take 1, 2, 3, 2 and 3. Signal 2 groups B and C. Signal 3 groups D and F. Both pairs are safe in every column. No rental is needed.

</details>

<details>
<summary>Check the change and see why rearranging cannot save the rental</summary>

With the new cell, A, E and G block 1, 2 and 3 in column 1. The original order would stop the shuttle. **1122334** keeps all trips running by pairing A with B, C with D and E with F, leaving G on its own.

A failed first plan leaves open the possibility of another three-signal plan. The table below rules that out. It lists all 35 possible triples exactly once, each beside a column where that triple blocks all three bays on the changed sheet. Pick any triple and check it against the seven rows above with the new first cell.

| Column | Triples that block all bays there |
| --- | --- |
| 1 | ADF, ADG, AEF, AEG, BDF, BDG, BEF, BEG, CDF, CDG, CEF, CEG |
| 2 | ACE, ACG, AFG, BCE, BCG, BFG, CDE, DEF, DFG |
| 3 | ACD, ACF, ADE, BCD, BCF, BDE, CFG, DEG, EFG |
| 4 | ABE, ABF, ABG |
| 5 | ABC, ABD |

No signal can safely cover three rows. Three signals cover at most six rows. The fourth signal is worth paying for here.

</details>
