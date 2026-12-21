# Test a Chat Completions service

A text service can run IRAA’s matched worker and reviewer tasks when it supports non-streamed Chat Completions, system and user messages, one assistant reply, a response model ID and integer usage counts. The [Chat Completions reference](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) and [Ollama compatibility reference](https://docs.ollama.com/api/openai-compatibility) describe the request fields. Implementations vary. Test a small batch before a large run.

The [interface check](INTERFACES.md) runs a native and a compatible service on matching inputs. For embedding services see [record selection](RETRIEVAL.md).

## Try a loopback endpoint

This [example profile](../examples/ollama-chat.json) expects a local server with the named model installed. Change the model list in your own copy. Profiles contain no keys. Keep private profiles under the ignored `scratch/` directory.

```sh
python3 -m iraa models --endpoint examples/ollama-chat.json
python3 -m iraa benchmark runs/chat --endpoint examples/ollama-chat.json --configured --seed 7 --freeze-only
python3 -m iraa benchmark runs/chat --endpoint examples/ollama-chat.json --resume --limit 2
python3 -m iraa benchmark runs/chat --report
python3 -m iraa benchmark runs/chat --endpoint examples/ollama-chat.json --resume
python3 -m iraa benchmark runs/chat --verify
```

The optional first command makes one request to `/models`. A service can list IDs it cannot run, including embeddings or aliases. This check makes no generation calls. If the service lacks a catalog, supply known IDs directly. The benchmark never expands the list based on a catalog.

Freezing makes no requests. A single seed schedules 30 worker assignments and 56 reviews per setting. Expect up to 116 generation requests per setting in this design. After collection, open `runs/chat/guide.html`. Offline verification uses the retained records and the frozen profile digest. It needs no API credentials.

## Choose the settings

```json
{
  "name": "lab",
  "base_url": "https://service.example.org/v1",
  "models": ["worker-1", "worker-2@low", "worker-2@high"],
  "reported_models": {"worker-1": "worker-1-2026-01-15"},
  "output": "schema",
  "token_field": "max_completion_tokens",
  "seeded": false
}
```

| Field | Meaning |
| --- | --- |
| `name` | A lowercase identifier for this service. It also selects the credential variable. |
| `base_url` | Base path before `/chat/completions`. Use HTTPS. HTTP is accepted only on `127.0.0.1` or `[::1]`. Credentials, queries, redirects and URL fragments are excluded. |
| `models` | Explicit settings for `--configured`. Use repeated `--model` arguments instead to choose a subset. If the profile omits this list, name each setting on the command line. |
| `reported_models` | An exact expected response ID for a requested alias. The default is the requested ID. Two different IDs in a cohort cannot name the same reported model. |
| `output` | `schema` requests the strict JSON schema. `json` requests a JSON object. `prompt` uses the instructions alone. There is no automatic fallback or JSON repair. |
| `token_field` | Choose `max_completion_tokens` or `max_tokens`. Each request carries the same study allowance. |
| `seeded` | When true, send the trial seed and temperature 0.2. Otherwise omit both and use server defaults. |
| `auth` | Bearer authentication. Defaults to true for HTTPS outside loopback and false for loopback. |

Omit the effort suffix to use provider defaults. With a suffix, `off` requests `none`. The levels `low`, `medium`, `high` and `xhigh` are sent verbatim as `reasoning_effort`. Use only levels the service supports. The request records what was asked for. A service can ignore parameters or change the weights behind a stable name.

## Live hosted calls

For the example above, configure `IRAA_LAB_API_KEY` in the process environment through your own secret manager. Each provider name uses its own uppercased variable. Never put a credential in the profile, a command argument or a result file. This adapter never opens the grant file or falls back to a general API key.

Inspect the profile's address, model list and provider prices first. Replace the example address with the intended service. Supply its exact host and optional port again for each hosted or authenticated request. Live collection on those services also requires an assignment limit.

```sh
python3 -m iraa benchmark runs/lab --endpoint scratch/lab.json --configured --freeze-only
python3 -m iraa benchmark runs/lab --endpoint scratch/lab.json --trust-host service.example.org --resume --limit 2
python3 -m iraa benchmark runs/lab --report
```

A limit counts new assignments per invocation. A worker can make several requests. A local proxy can forward requests to a paid service. Use a provider-side cap to control charges. This adapter does **not** debit the [separate grant ledger](GRANT.md). Keep that key confined to the grant adapter.

## What can be compared

The manifest commits to the address digest, service label, adapter source, expected IDs, response format, sampling options and token field. It stores no credentials or base URL. Resuming requires the matching profile. A service ID binds the observed label. Only [native local discovery](LOCAL_MODELS.md) also checks weight digests. Keep service and native results separate.

A missing usage count, model substitution, extra choice or transport failure halts the batch with an ungraded assignment. A valid refusal, attempted tool call or malformed answer consumes its assignment and fails the output contract. A deadline counts against the model. Resume only untouched assignments after resolving a service problem. Never reissue an uncertain request.

This interface measures structured text interaction. It does not test multimodal capabilities, execute returned tools or store reasoning fields. Keep generated text and evidence directories private. Use [blind packets](../RUNNING.md#test-an-external-participant) for systems without a compatible API.
