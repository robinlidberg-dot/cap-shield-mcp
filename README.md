# CAP-Shield MCP server

AI optimization for agents: send your model only the memory entries that
answer the question, not the whole history — measured in tokens, money
and energy, with the misses published. Compression of agent traffic comes
with it. Built and tested for Swedish and English.

- **Retrieval** (LongMemEval-S, 500 questions, 2026-12-04): at least one
  session holding the answer among the top 10 for **99.4 %**; Recall@10
  **97.3 %** against 92.7 % for word matching alone.
- **Answers** (your own model reads the context): **96.2 %** on
  LongMemEval with the benchmark's own judge; **93.0 %** on held-out
  LoCoMo questions with the judge Mem0 publishes.
- **Energy**: **93.6 % less** for the model to read the context, with all
  the evidence included for 90 % of questions.

One file. No dependencies. No SDK required.

## Trust & compliance

- **Where it runs:** Stockholm (Fly.io, region `arn`). Memory and
  dictionaries are stored on a dedicated volume there. Fly.io is a US
  company.
- **No model calls:** selection and compression run without a language
  model, so CAP-Shield does not send your text to OpenAI, Anthropic or
  any other model provider.
- **GDPR consent per tenant:** training, aggregate statistics, automatic
  retraining and context reduction are each off until you say yes.
  Export and erasure (Art. 17) have their own endpoints; see
  https://cap-shield-robin.fly.dev/privacy
- **Dictionaries trained on your own traffic:** with consent, in your
  isolated space, never shared with other customers. A retrained version
  replaces the old one only if it compresses better on held-out data.
- **Audit:** SHA-256 hash-chained event log, metadata only — tamper-evident,
  and the chain head is timestamped once a day by an independent RFC 3161
  authority (FreeTSA, with DigiCert as fallback). The receipts are public at
  `/.well-known/audit-anchors.json`, so a rewrite of anything before a
  published receipt can be detected outside our server. Passes from
  `issue_pass` are ES256-signed and verifiable by anyone at
  `/.well-known/jwks.json`.

`list_packages`, `measure_traffic` and `/.well-known/cap-shield.json`
return the same statement as `trust`.

## Why

More context makes agents worse. ETH Zurich found context files LOWER
task success versus giving the agent no repository context at all, while
raising inference cost by over 20 %. Around two thirds of production
agent failures trace to context problems, not to the model being
incapable.

So the question is not how much you cut. It is whether what you kept was enough — and that is measured on a benchmark we did not choose: LongMemEval-S, the figure at the top. Figures update as retrieval does; fetch `.well-known/cap-shield.json` for the current number rather than trusting this file.

Recall@10 is the strict measure: a question counts only when ALL gold
sessions were found. Finding half the answer means the agent answers
confidently on half a basis.

**Four of the fifteen tools need no account**, and `start_sandbox` lets an agent try memory for 24 hours before anyone signs up.

## Install

```bash
curl -O https://cap-shield-robin.fly.dev/cap_mcp.py
```

```json
{
  "mcpServers": {
    "cap-shield": {
      "command": "python",
      "args": ["/absolute/path/to/cap_mcp.py"]
    }
  }
}
```

Python 3.9+. Nothing else.

The optional [SKILL.md](SKILL.md) tells an agent *when* to use these
tools — and when not to.

## Install as a Claude plugin (server and skill together)

This repository is also a Claude plugin: the remote MCP server plus the
skill that tells Claude when to use each tool, and when not to.

In Claude Code:

```
/plugin install cap-shield --marketplace robinlidberg-dot/cap-shield-mcp
```

The plugin connects to `https://cap-shield-robin.fly.dev/mcp`.
`measure_traffic`, `list_packages`, `start_sandbox`, `verify_pass` and
`get_account` work without a key; the other tools need one or a
`sandbox_key` from `start_sandbox` (see below). Privacy policy:
https://cap-shield-robin.fly.dev/privacy

## Use it from Claude (Claude.ai, Claude Desktop, or Cowork) — no download

The server is also reachable directly over HTTP, so a hosted Claude
client can connect to it without installing anything locally.

In Claude: **Settings → Connectors → Add custom connector**, and enter
the server URL:

```
https://cap-shield-robin.fly.dev/mcp
```

Under **Authentication**, **No sign-in** works: the free tools below need
no key at all, and the rest take an API key in a request header (see
below) or a `sandbox_key`. Claude will warn that anyone with the URL can
use the connector without sign-in — that warning is accurate, and is
exactly why only the free tools work that way.

The server also supports **OAuth sign-in with a CAP-Shield account**
(MCP authorization; metadata at
`https://cap-shield-robin.fly.dev/.well-known/oauth-protected-resource`).
A tool that needs an account, called without a key, answers 401 with
where to sign in, so a client that supports MCP sign-in can start it
itself.

**`measure_traffic`, `list_packages`, `start_sandbox` and `verify_pass`
work immediately**, with no header and no account — nothing more to
configure. To try memory without an account, call `start_sandbox` and
pass the returned `sandbox_key` to the memory tools; everything in a
sandbox is deleted after 24 hours.

**To use the account tools** (`remember`, `remember_batch`,
`list_memories`, `update_memory`, `forget`, `assemble_context`,
`assemble_escalation_context`, `pack_batch`, `unpack_batch`,
`issue_pass`): get a key first
(`get_account`, or the console at
https://cap-shield-console.lovable.app), then add it under **Request
headers** in the same connector dialog:

| Header | Value |
|---|---|
| `Authorization` | `Bearer YOUR_KEY_HERE` |

The `Bearer ` prefix is required — a bare key without it is rejected
with `NYCKEL_KRAVS`. This is a standard bearer-token header, so the same
two fields should work in any MCP client that lets you add a custom
request header to a remote server, not just Claude — that is just the
one this has actually been tested against.

## Tools

### `measure_traffic` · *no account*

Measure how much of your own agent traffic could be saved. NO ACCOUNT OR KEY NEEDED — use this first. Returns byte savings over the wire and, if a query is given, token savings from selective context retrieval. With 20 or more messages it also compares our curated dictionary with one trained on half of your messages, measured on the other half ('own_traffic_dictionary'). Nothing is stored: the text is compressed in memory, any temporary dictionary is discarded with it. Rate limited to 20 calls per hour per IP. The response includes a 'trust' section: hosted in Stockholm, no language model called.

### `list_packages` · *no account*

List the available dictionaries with their MEASURED compression, including the ones that perform badly. Each entry says whether it works one message at a time or only batched, and how many messages came out LARGER. No key needed. Also returns 'trust': where data is stored, GDPR consent per tenant, dictionaries trained only on your own traffic, and the audit log.

### `remember` · *requires a key*

Store a memory entry for later retrieval. REQUIRES A KEY (or a sandbox_key from start_sandbox). This does not call any language model — it stores text in an isolated per-tenant archive. Use assemble_context to get relevant entries back.

### `remember_batch` · *requires a key*

Store up to 100 memory entries in ONE call. REQUIRES A KEY (or a sandbox_key from start_sandbox). Counts as one call against the rate limit and one packet per entry against the monthly quota, so prefer it over many remember calls. All or nothing: duplicate ids or a blocked entry reject the whole batch before anything is stored. Does not call any language model.

### `list_memories` · *requires a key*

List what is stored, newest first, with a short preview of each entry and its item_id. REQUIRES A KEY (or a sandbox_key from start_sandbox). Omit namespace to list your namespaces instead. Use the item_id with update_memory or forget. Read-only.

### `update_memory` · *requires a key*

Replace the text of an EXISTING memory entry. REQUIRES A KEY (or a sandbox_key from start_sandbox). Fails with MEMORY_NOT_FOUND if the item_id does not exist (use remember to create). The previous text is kept in the entry's version history; created date and tags are kept.

### `forget` · *requires a key*

Permanently delete up to 100 memory entries, including their version history. REQUIRES A KEY (or a sandbox_key from start_sandbox). Cannot be undone. Unknown ids are reported in not_found, not treated as an error.

### `assemble_context` · *requires a key*

Retrieve the memory entries that answer a question, within a token budget. REQUIRES A KEY (or a sandbox_key from start_sandbox). Send the returned 'context' to your language model INSTEAD of the whole history. This does not call a model itself — it selects what to send. The budget is a ceiling, not a target: selection stops where relevance runs out, often well below it. The response says how many entries were left behind and why. If the response has a 'budget_warning', the best match did not fit: call again with its suggested_token_budget.

### `assemble_escalation_context` · *requires a key*

Retrieve a WIDE context for a question your model could not answer from assemble_context. REQUIRES A KEY (or a sandbox_key from start_sandbox). Use it when assemble_context returned escalate_recommended=true, or when the answer depends on dates, counts or several sessions. This does not call a model itself. Returns 'context' (up to token_budget, default 150 000 tokens: lower it if your model's window is smaller), where each stored entry starts with a header '--- Session YYYY/MM/DD (Ddd) HH:MM ---' giving when it was stored, and 'utelamnat_kontext': lower-ranked entries that were left out, in the same format. Read those only if the answer is still missing from 'context'. Python users can pass the whole response to cap_escalate_helper.eskalera_om_behovs_v6().

### `start_sandbox` · *no account*

Try memory WITHOUT an account. Returns a temporary sandbox_key; pass it as the sandbox_key argument to remember, remember_batch, assemble_context, list_memories, update_memory or forget. Everything is deleted after 24 hours. Limits: 200 entries, 1 MB of text. No email needed. Do not store real personal data in a sandbox.

### `get_account`

Get an account and an API key. Requires an email address. The key is returned ONCE and cannot be shown again — store it immediately. Beta quotas are low by design; they are hard stops, never overage billing.

### `issue_pass` · *requires a key*

**Agent identity / agent passport.** Issue a short-lived (15 minute) signed credential (a JWT) stating who the caller acts for. REQUIRES A KEY. Anyone can verify it independently against /.well-known/jwks.json — without calling CAP-Shield again. 'acts_for' and 'scope' are NOT validated against reality: the pass only attests that the key holder claimed this, at this time, and that the claim is recorded in the audit chain. This is identity and claimed authorization, not a payment or access-control mechanism.

### `verify_pass` · *no account*

Check a CAP-Shield pass you were given: signature against CAP-Shield's published keys, issuer, expiry, and, if you give them, audience and required scope. No key needed. Returns valid true/false with the reason and the claims. It cannot tell you whether acts_for is TRUE, only that a key holder claimed it.

### `pack_batch` · *requires a key*

Pack several messages into ONE compressed packet instead of packing them one at a time. REQUIRES A KEY. Worth it for many small/medium messages (the per-message header cost is paid once per batch, and zstd shares context across them) — for a single message this has no advantage. Returns packet_b64 (hand it to unpack_batch to get the messages back) plus the measured byte savings versus packing each message separately. SECURITY: only batch messages that already share the SAME trust boundary (same tenant/agent — nothing attacker-influenced mixed in with a secret). Batched messages share one compression context, which can leak size-based information between them (a CRIME/BREACH-style side channel). There is no padding mitigation on this endpoint today, so trust-boundary separation is the only protection — don't rely on padding.

### `unpack_batch` · *requires a key*

Unpack a batch packet made by pack_batch (or by the /api/v1/pack-batch endpoint) back into the exact original list of messages, in order. REQUIRES A KEY. Not for a packet made by the single-message pack endpoint — that is a different format and this will reject it.

The descriptions above are copied verbatim from the server. If they ever
differ from what `tools/list` returns, the server is right and this file
is stale.

## Answers from memory, with your own model

Retrieval and compression above never call a model. For questions the
narrow selection cannot answer — dates ("last Saturday", "how many days
ago"), counts and sums across sessions, a detail that ranked low —
`assemble_escalation_context` (REST: `POST /api/v1/memory/assemble-escalation`)
returns a much wider context with a date header on every session, plus the
sessions that were left out.

`cap_escalate_helper.py` (with `cap_fokuslasare.py`) answers from it with
**your own** model key, from your machine. CAP-Shield never spends your
tokens and never sees your key. Both files are in this repository and in
the `cap-shield` package on PyPI (0.6.0 and later). Standard library only;
`openai` or `anthropic` is imported when it is used.

```bash
pip install cap-shield openai     # or: anthropic
export OPENAI_API_KEY=...
```

```python
from cap_shield import CapShield
from cap_escalate_helper import eskalera_om_behovs_v6

cap = CapShield(api_key="cap_live_...")
fraga = "Which bike did I fix last weekend?"
ctx = cap.escalation_context("support", fraga)
svar = eskalera_om_behovs_v6(ctx, fraga, modell="openai",      # or "anthropic"
                             modell_namn="gpt-6-luna",
                             dagens_datum="2026/11/16")       # when the question is asked
print(svar["svar"])
```

Over MCP, call `assemble_escalation_context` and let your own model read
the result.

**Smaller context, optional.** Pass `token_budget="auto"` (REST and MCP:
`"token_budget": "auto"`) and questions that show no sign of counting,
comparing, time or several things get 32 000 tokens of context instead of
the full budget. Measured on 249 LongMemEval-S questions with the official
judge (2026-12-10/11): **235 against 236 correct, 32 % fewer tokens**. The
three answers lost were all about time or order, so the default stays the
full budget; the response shows the choice in `budget_choice`.

### How often the answer is right

Answers produced 2026-11-16 with `gpt-6-luna`; official judging run
2026-11-22. The full method, the
answer to every question type, and each answer that was reviewed by hand
are published under `memory_layer.answer_benchmark` in
https://cap-shield-robin.fly.dev/.well-known/cap-shield.json — fetch the
current figures there rather than trusting this file.

Judged exactly as in the LongMemEval paper (GPT-4o as judge, the
official judge prompts), LongMemEval-S, 500 questions, `gpt-6-luna`
answering: **481 of 500 correct (96.2 %)**. Our own automatic judging
of the same answers gives 96.6 % (previous helper version 88.0 %), and
98.6 % after manual review of ten answers, each listed in the
measurement file.

Re-measured with the current version on a stratified half (249
questions, 2026-12-07): 94.8 %, against 95.6 % for the published version
on the same questions, within run-to-run variation.

**LoCoMo, 900 questions never read during development** (three sealed
samples of 300): **717 correct (79.7 %)** with our own strict judge,
which counts an answer vaguer than the gold answer as wrong. The same
answers judged with the LoCoMo judge Mem0 publishes (gpt-4o-mini,
categories 1-4, as in published LoCoMo scores): **653 of 702 (93.0 %)**.
LoCoMo's own answer key has known errors: an audit by Penfield Labs
(April 2026) found 99 of 1 540 gold answers wrong and puts the most a
perfect system can score at about 93.6 %.

**Cost:** the helper puts the context first with an explicit prompt-cache
breakpoint, so repeated reads of the same context are billed at the
cached rate. Measured on 300 held-out questions with `gpt-6-luna`: 0.612
-> 0.158 USD per 100 questions (-74 %), with 229 correct against 231
without the cache. A model eight times the price (`gpt-6.1-terra`) got
235 correct, the same as `gpt-6-luna`.

Three caveats, which belong next to those figures wherever they are
quoted:

- **Developed against the same 500 LongMemEval questions.** The rules in
  the helper were written while studying misses on that set; the LoCoMo
  figures are from questions that were never read.
- **The answer model is our own choice**, so the judging is comparable
  with other published LongMemEval scores but the setup is not identical.
- **They depend on the answer model.**

Six of the ten reviewed answers meet the official preference rubric but
were rejected by the judge model. In four, the benchmark's gold answer
contradicts the conversation history; we keep the answer the history
supports and list the case, rather than teach the model to agree with a
wrong key.

### Energy and time

A model spends energy and time on every token it reads. Measured
2026-12-09 with the current selection and the GPU's own energy counter
(NVIDIA GeForce RTX 4070, `llama3.2:1b`, idle power subtracted), 50
LongMemEval-S questions, against the whole history (median 104 652
tokens): **93.6 % less energy and 92.9 % less time** for the model to
read the context, with the selection at budget 32 000 and every
session holding the answer included in 90 % of questions.

| The model reads | Tokens (median) | Less energy | Less time | All evidence included |
|---|---:|---:|---:|---:|
| Selection, budget 64 000 | 17 478 | 92.6 % | 91.7 % | 92 % |
| Selection, budget 48 000 | 17 478 | 92.8 % | 92 % | 92 % |
| Selection, budget 32 000 | 17 478 | 93.6 % | 92.9 % | 90 % |
| Selection, budget 16 000 | 12 426 | 96.2 % | 95.4 % | 82 % |
| Selection, budget 8 000 | 6 214 | 98.2 % | 97.1 % | 52 % |
| Selection, budget 4 000 | 2 969 | 99.1 % | 97 % | 24 % |
| Selection, budget 2 000 | 820 | 99.5 % | 98.3 % | 14 %, 18 empty |
| Escalation context | 75 124 | 34.5 % | 32.4 % | 100 % |

Above 32 000 the selection stops where relevance falls, so a larger
budget adds almost no tokens.

Per reading of the context, on one GPU with a small model; larger models
have not been measured. A shorter history leaves less to remove. The
escalation helper reads its context at least twice per question. If the
budget is too small for the best match, the response says so in
`budget_warning` and suggests a budget that fits it.

## Any model, any language: plain HTTP

CAP-Shield returns the context as text; you send it to whichever model you
use. Your model key goes only to your model, never to CAP-Shield. This
needs `curl` and `jq`, and no account: the sandbox key lasts 24 hours.

```bash
CAP=https://cap-shield-robin.fly.dev
KEY=$(curl -s -X POST $CAP/api/v1/sandbox | jq -r .sandbox_key)

# 1. Store memories (Swedish and English can be mixed)
for t in "2026-12-01: The customer prefers invoices by email, not by post." \
         "2026-12-03: Kunden vill bli kontaktad på telefon när något är brådskande."; do
  jq -n --arg t "$t" --arg id "m$RANDOM" '{namespace:"demo",item_id:$id,text:$t}' |
  curl -s $CAP/api/v1/memory/put -H "Authorization: Bearer $KEY" \
       -H "Content-Type: application/json" -d @- > /dev/null
done

# 2. Get only what answers the question
Q="How does the customer want invoices?"
CTX=$(jq -n --arg q "$Q" '{namespace:"demo",query:$q,token_budget:2000}' |
  curl -s $CAP/api/v1/memory/assemble -H "Authorization: Bearer $KEY" \
       -H "Content-Type: application/json" -d @- | jq -r .context)

# 3. Ask your own model (any OpenAI-compatible chat endpoint)
jq -n --arg m "$MODEL" --arg c "$CTX" --arg q "$Q" \
  '{model:$m, messages:[{role:"system", content:("Answer from this context only.\n\n"+$c)},
                        {role:"user", content:$q}]}' |
curl -s "$MODEL_URL/chat/completions" -H "Authorization: Bearer $MODEL_KEY" \
     -H "Content-Type: application/json" -d @- | jq -r '.choices[0].message.content'
```

Set `MODEL_URL`, `MODEL` and `MODEL_KEY` for your provider, for example
`https://api.openai.com/v1`, `https://api.mistral.ai/v1`,
`https://openrouter.ai/api/v1`, or `http://localhost:11434/v1` for a local
Ollama (any key). For dates and counts across many sessions, use
`/api/v1/memory/assemble-escalation` with the same body (without
`token_budget`): it returns a wider, date-headed `context`.

## What the numbers mean

Compression saves **bytes over the wire**. Selection saves **tokens in
the context**. Two different mechanisms — adding them together produces
a number that means nothing.

Compressed packets are decompressed before a model sees them, so this
does **not** reduce inference cost. Saying otherwise is the easiest way
to be wrong about this project.

Every figure is published live, including what has *not* been measured
and which packages perform badly:

https://cap-shield-robin.fly.dev/.well-known/cap-shield.json

Fetch that rather than trusting this file. It goes stale; the document
does not.

## Measuring without MCP

```bash
pip install cap-shield
```

```python
from cap_shield import measure, print_measurement
print_measurement(measure(texts=[...], query="..."))
```

No account, nothing stored. The response includes the degraded share —
how many of your messages came out **larger**.

## Batching has a security condition

Batching compresses several messages in the same context, which opens a
CRIME/BREACH-style side channel: someone who can place chosen text in the
same batch as a secret, and observe the batch size, learns something
about the secret.

Only batch messages that already share a trust boundary. Optional padding
closes the leak for under two bytes a message, and it is **off by
default** — we say so rather than let you assume otherwise.

Individual packing does not have this problem at all.

## Portability

Dictionary versions are never deleted, and the guarantee does not rest on
us still being here: the archive export carries the dictionary binaries,
and a standalone unpacker runs with no gateway, no network and no other
part of the system.

https://cap-shield-robin.fly.dev/cap_unpack.py

It is served without a token, because whoever needs it most is whoever no
longer has an account.

## Status

Beta. MCP server 0.7.7, Python package 0.6.3.

Docs: https://cap-shield-robin.fly.dev/docs/quickstart
Console: https://cap-shield-console.lovable.app

## Licence

MIT — see [LICENSE](LICENSE).
