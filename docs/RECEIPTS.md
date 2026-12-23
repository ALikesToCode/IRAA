# Which deliveries should we repeat?

A clerk sends one training kit to each school. The system stops halfway through the batch. Sending a second kit wastes one. Failing to resend a missing kit leaves a school out. Before choosing what to resend, the clerk can order status pages at different prices. The clerk has to order them all at once.

In the [workshop exercise](WORKSHOP.md), one receipt settles what happened. Here the clerk has exact totals and several lists of names. **One page can look complete while omitting any number of real deliveries.** The clerk does not know which page, if any, is behind. A page never invents a delivery. No deliveries change during the check. A page marked current always gives its complete list.

## Try it on paper

Exactly one of schools A and B got its kit. Each page covers just the school shown. A name means delivered. A blank can mean missing or delayed.

| Page | School | Price |
| --- | --- | ---: |
| a | A | 1 |
| b | B | 1 |
| c | A, from another register | 2 |

1. Order a and b. Suppose both come back blank. Which school needs a kit?
2. Find the cheapest request that always tells you which school needs a kit.
3. Now page b is certified current. What would you order?

<details>
<summary>Check your reasoning</summary>

**Two blanks settle nothing.** If A got the kit, page a can be behind. If B got it, page b can be behind. Either way the clerk sees the same two blanks. The delayed page can be different in the two explanations.

**Order a and c for 3.** If A got the kit, at least one of its two pages must show A. Otherwise both are blank and B got the kit. Every cheaper request has either one page or the two blanks problem. Buying b and c also costs 3 but fails on two blanks.

**Order b for 1 once it is current.** A blank now proves B needs the kit. A name proves A needs it. The batch total has not changed.

</details>

## Check every explanation

For two possible sets of deliveries, find the schools in the first set alone. Then find those in the second set alone. A reliable request needs at least one of these conditions for **each** pair of sets.

* A current page covers a school where the two sets differ.
* Two requested pages each cover at least one school in the first set alone.
* Two requested pages each cover at least one school in the second set alone.

If none holds, each explanation can hide all its extra deliveries on a single page. Let every page show just the deliveries common to both explanations. The clerk cannot tell them apart. If a condition holds, some difference must remain visible. The [planner](../iraa/receipts/planning.py) tries requests in price order. The [replay](../iraa/receipts/desk.py) separately writes out every possible display and looks for a collision.

## Development check

These are synthetic controls, with no model answers. [Generate](../iraa/receipts/pilot.py) districts 1 through 64 with ten schools, five deliveries, two more exact group counts and twelve pages priced from 1 to 6. Each page covers two to four schools. In the second version certify page a and leave every other fact alone.

```sh
python3 -m iraa.receipts.pilot --count 64
python3 -m unittest tests.test_receipts tests.test_receipt_prices
```

In 58 districts the clerk could determine every delivery in both versions. In six, even buying all twelve pages could leave two explanations. None became solvable only with certification. Keep all six in the feasibility count.

For each assumption, buy a cheapest request and replay it under the actual delay rule. Among the 58 solvable districts the counts below were the same in each version. The two versions share their districts.

| Assumption used to buy pages | Chosen requests that could mislead | Cheapest price below any safe price |
| --- | ---: | ---: |
| Every page is current | 55/58 | 55/58 |
| One uncertified page may be visibly unavailable | 47/58 | 43/58 |
| One uncertified page may silently omit deliveries | 0/58 | 0/58 |

When a page is visibly unavailable the clerk knows which one to ignore. The second rule therefore requires a difference on a current page or any two pages. That fails on a and b in the example. In 43 districts even the best choice among its cheapest requests would fail. In four more, a tie mattered. For reproducibility the planner takes the lowest binary mask, with a as its lowest bit. Every safe minimum is equally good.

Certification cut the safe price in 20 of 58 districts. Reusing the selected cheaper or equal-price request after removing that assurance could mislead the clerk in 24. A price comparison alone would miss four regressions.

[Tests](../tests/test_receipts.py) compare prices against literal displays for all 343 three-page catalogues on three schools, with and without one certification. A [separate enumeration](../tests/test_receipt_prices.py) on the 128 larger cases projected 96,425 possible displays across 3,440 delivery histories onto candidate requests. It agreed on every minimum and every infeasible case. A collision shows that a wrong resend is possible. It does not tell us how frequently a clerk would make it.

## How this changes the test

[SafeRetry-Bench](https://arxiv.org/abs/2612.22975) varies whether a lookup identifies a record or gives only a total. [Idempotency Is Not Recovery](https://arxiv.org/abs/2611.23353) checks the actual effect separately from a record of the attempt. [Verified Tool Calls](https://arxiv.org/abs/2608.02645) considers delays before a change becomes visible. These are preprints. This exercise asks which evidence to buy when a lookup itself can be incomplete. It covers a decision before any resend. It does not establish how an agent will act in a live service.
