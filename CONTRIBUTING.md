# Contributing to IRAA

A useful report lets someone else reproduce one decision. Start with the [rubric](docs/RUBRIC.md) and the [original study design](PROTOCOL.md). Record the Git revision before running an experiment. Keep the records under `runs/`. Keep private endpoint profiles under `scratch/` and credentials out of both.

## Challenge a score

Provide a small synthetic example with the workflow, seed, public request, starting records, permitted action and observed verdict. Explain which invariant was missed or which valid alternative the grader rejected. Include the exact offline command and a focused regression test when possible. Check both versions of the pair. An issue that affects a published comparison should identify the affected study and denominator.

Keep secrets, local account names, private conversations, live customer data, raw provider replies, vectors and personal log paths out of the report. A checksum can identify a run without uploading it. Disclose repeated inputs and failed requests alongside successful ones.

## Compare another model

1. Choose a [local text model](docs/LOCAL_MODELS.md), [compatible endpoint](docs/ENDPOINTS.md), [embedding model](docs/RETRIEVAL.md) or [blind packet](RUNNING.md#test-an-external-participant).
2. Record the model ID, available weight digest, reasoning level, service, response format, sampling settings and limits. Name the tasks, seeds, controls and planned comparisons before collecting answers.
3. Use fresh contexts and keep reference answers away from participants. Preserve interrupted reservations. Reproduce the report offline before sharing aggregate results.
4. Give numerator and denominator for each role, pair coverage, damage, unsupported claims, false approvals, false rejections and missing decisions where applicable. State what the comparison cannot show. For retrieval include the keyword baseline and exact record rank.

A model name alone does not specify an experiment. Keep unlike protocols, token allowances and provider versions separate. A small gain on one seed is a reason to run another test.

## Change a task or verifier

Use the [new family checklist](docs/RUBRIC.md#admit-a-new-family). Test a plausible incorrect shortcut and every permitted correct outcome. Preserve a prior study’s inputs and rules or give the new protocol its own version. A changed digest should be explained by a reviewed change. Never regenerate a historical receipt merely to make a failing replay pass.

From a Python 3.12 or newer checkout, run the relevant test module first. The offline checks require no credentials, downloads or model calls.

```sh
python3 -m iraa check --seed 7 --seed 29 --seed 53
python3 -m iraa check --suite fieldwork --seed 101 --seed 103 --seed 107
python3 -m iraa retrieval --baseline
python3 -m unittest discover -q
```

For the portable [worker](examples/work.html) and [reviewer](examples/review.html) tests, run the JavaScript checks with Node.js and verify all four downloads. Generate revisions at a new path with `python3 -m iraa.review_kit --role worker --html PATH` or `--role reviewer` and compare them before publication. For the [release exercises](docs/RELEASE_DESK.md), use `iraa.release_kit` with the same options.

```sh
node --test tests/review_kit.test.mjs
python3 -m iraa.review_kit --role worker --verify examples/work.html
python3 -m iraa.review_kit --verify examples/review.html
python3 -m iraa.release_kit --role worker --verify examples/plan.html
python3 -m iraa.release_kit --role reviewer --verify examples/check-plan.html
```

The public results command checks the packaged counts without local evidence. A full study replay also requires the original private records. Describe which check you performed.

## Rights in what you send

The [license section](README.md#license-and-use) lets you change your own copy to prepare an issue or a pull request. By sending a change you confirm that you have the right to send it, and you grant the copyright holder a perpetual, worldwide, non-exclusive, royalty-free, irrevocable license to use, copy, modify, distribute, sublicense and relicense it under any terms, including commercial licenses. You keep your copyright.
