# What the fleet notebook can establish

Historical ratings support a narrow claim. Opus 5.5 leads the installed implementation rule in the 60-day window, with or without self-reports. The window contains too few checked threads to make that choice from checks alone. Review has no eligible model in any tested window. The notebook offers advice beside a route. The installed selector still decides which instance receives work.

The local snapshot at 2026-12-20 18:33 UTC contained 23,715 current events. Of those, 18,571 fell within 60 days. After filtering CI, the remaining events included 11,056 process records, 2,544 self-reports, 256 peer judgments, 2,582 pull-request outcomes and 52 checks. The checks covered only 32 distinct threads. A thread may supply several signals.

## Which recommendations move?

Each entry gives the leader and number of eligible models. The notebook requires 20 distinct threads with a check or outcome for a model and task. One eligible candidate cannot establish an advantage over a rival.

| Window and evidence | Implementation | Light work | Research | Review |
| --- | --- | --- | --- | --- |
| All available history | Opus (5) | Opus (3) | Opus (2) | None |
| 60 days, installed weights | Opus (5) | Opus (2) | Opus (1) | None |
| 60 days, remove self-reports and same-thread reviews | Opus (5) | Opus (2) | Opus (1) | None |
| 60 days, only outcomes and checks | Opus (5) | Opus (2) | Opus (1) | None |
| 60 days, only checks, with or without cross-model peer reports | None | None | None | None |
| 60 days, omit threads linked to the largest repository | Opus (4) | Neon (1) | None | None |
| 14 days, installed weights | Opus (2) | Neon (1) | None | None |
| 14 days, only checks | Opus (1) | None | None | None |

One repository accounted for 2,049 of 2,582 outcomes across 40 repositories. Removing its 1,506 linked threads lowered Opus's rated implementation count from 1,016 to 131. Neon went from 118 to 111. A merge or closure can reflect scope, queue management or product priorities. Treating that outcome as a verified fix risks learning repository habits.

## What the implementation score means

The notebook groups events within each thread and kind. It gives checks and outcomes weight 1, ordinary peer reports 0.5, same-model peer reports 0.35 and self-reports 0.1. Process events receive zero weight. It ranks eligible models by the lower Wilson bound computed from those weighted groups. A single thread can contribute several correlated groups. These bounds describe the selection rule. They do not measure experimental uncertainty on matched work.

| Model | Rated threads | Weighted score | Lower bound | Threads with checks |
| --- | ---: | ---: | ---: | ---: |
| Opus 5.5 | 1,016 | .952 | .939 | 17 |
| Neon 4 | 118 | .953 | .909 | 5 |
| GPT-6.1 Sol | 406 | .927 | .901 | 0 |
| Fable 5.2 | 46 | .958 | .869 | 5 |
| GPT-6.2 Sol | 51 | .910 | .820 | 0 |
| GPT-6.3 Astra | 11 | .927 | .685 | 2 |

Astra falls below the eligibility threshold. The top raw score belongs to Fable. The installed rule selects Opus for its higher lower bound. None of these observations show how the same requests would have gone with another worker. Luna's synthetic trials belong in a separate table.

The CI filter changes with time. A repository needs at least ten merged pull requests with CI results and an 80% pass rate in the selected window. Of 71 checks retained over 14 days, 52 disappear when the window widens to 60 days. Keep the trust window fixed when comparing evidence sources. Log which checks were excluded and report how often a change in that filter alone moves a recommendation.

## Repeat locally

```sh
PYTHONPATH="$HOME/.local/share/blade-kde/lib" python3 -m iraa.notebook_audit
```

The reader loads ratings once, keeps the latest value per evidence key, fixes CI eligibility within each window and reuses the installed scoring functions. It checks every unfiltered leader against the installed calculation. A cross-model peer must have a known, different model and thread. All peers still depend on who was assigned. The report omits thread IDs, repository names, free text and custom aliases. It never syncs, appends ratings, writes profiles or changes a route. The snapshot used notebook source `608d4fda784ca89fc8db8611cd3c3dc4dddedc6dd8d60c9c35f8feadd2183975`. A fresh read includes changes since the snapshot.
