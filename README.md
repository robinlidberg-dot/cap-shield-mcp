# CAP-Shield

**Your agent's memory, without the bloat.** CAP-Shield stores what your
agent has seen and, when a question comes in, hands back only the entries
that answer it. You send those to your model instead of the whole history:
fewer tokens per call, and an answer that is measured, not assumed.

- **The problem:** an agent's history grows with every turn, and the whole
  thing is sent to the model on every call. It costs more each day, and
  more context does not make the answer better.
- **What CAP-Shield does:** remembers, selects what answers the question
  within a token budget, and says when the selection is not enough.
- **What it does not do:** it never calls a language model and never sees
  your model key. Your text is not sent to OpenAI, Anthropic or anyone
  else by us.

Memory is the main part. Compression of agent traffic and a portable,
verifiable agent pass come with the same key; see
[Three parts](#three-parts-each-on-its-own).

Built and tested for Swedish and English: a question in one language finds
a memory written in the other.

## In one minute

**From Claude (Claude.ai, Desktop, Cowork):** Settings → Connectors → Add
custom connector, URL `https://cap-shield.se/mcp`. Then ask Claude to
"start a CAP-Shield sandbox and remember …". No account needed to try.

**From Python:**

```bash
pip install cap-shield openai
```

```python
from cap_shield import CapShield
from cap_escalate_helper import answer_question

cap = CapShield()   # CAP_SHIELD_API_KEY: your key, or a sandbox key
cap.remember("demo", "Anna prefers SMS, not email.")
q = "How should we contact Anna?"
print(answer_question(cap.escalation_context("demo", q), q)["answer"])
# answer_question uses your own model key (OPENAI_API_KEY)
```

**From anything else:** plain HTTP, see [Any model, any language](#any-model-any-language-plain-http).

Try it in the browser first: https://cap-shield.se/#memory-try

## Three parts, each on its own

CAP-Shield is three services behind one key. Use one, two or all three.

| Part | What it does | Saves or gives |
|---|---|---|
| [Memory](#1-memory) | stores what the agent has seen, hands back only what answers the question | tokens in the model's context |
| [Compression](#2-compression) | packs agent traffic with dictionaries trained per domain, encrypted | bytes over the wire and in storage |
| [Portable pass](#3-portable-pass) | a short-lived signed pass saying who your agent acts for | a verifiable claim another party can check for free |

### 1. Memory

Your agent stores what happens (`remember`). When a question comes in,
`assemble_context` returns only the entries that answer it, within a token
budget, and you send that to your model instead of the whole history. When
that is not enough (dates, counts across sessions), the response says so
and `assemble_escalation_context` returns a wider, date-headed context.

**Use it when** the agent gets worse as the conversation grows and the
misses look like missing information, when context is built by "include
everything, just in case", or when someone asks what the context costs.

**Not for** short conversations that fit comfortably in the budget (there
is nothing to leave out), or prose where every sentence matters.

Measured, with method and misses, at
https://cap-shield.se/.well-known/cap-shield.json (fetch that rather than
trusting this file):

| What | Result | Data |
|---|---|---|
| Finds the sessions that hold the answer | **97.3 %** of them in the top 10 (word matching alone: 92.7 %); all of them for 94 % of questions | LongMemEval-S, 500 questions |
| Right answer, your model reading the context | **481 of 500 (96.2 %)**, judged as in the LongMemEval paper; 98.6 % after review of disputed answer keys | LongMemEval-S |
| Right answer on questions never used in development | **653 of 702 (93.0 %)** with the judge Mem0 publishes, 0.6 points under the about 93.6 % a perfect system can reach (part of LoCoMo's answer key is wrong); 78.9 % with our strict judge | LoCoMo, sealed questions |
| Fewer tokens, all the evidence | turn selection (`selection="turns"`): **13 668 instead of 104 652 tokens (86.9 % fewer)** at a 16 000 budget, every answer-bearing turn included | LongMemEval-S, 50 questions |
| Energy for the model to read the context | **98.4 % less** with turn selection at 8 000 tokens, all evidence included for 95.8 % of questions | 50 questions, RTX 4070, `llama3.2:1b` |
| Smaller wide context | `token_budget="auto"`: **32 % fewer tokens**, 235 against 236 correct | LongMemEval-S, 249 questions |

Caveats that belong next to those figures: the answer rules were written
while studying misses on the same 500 LongMemEval questions (LoCoMo was
never read), the answer model is our choice (`gpt-6-luna`), and the
figures depend on that model.

`assemble_context` ends its answer with a receipt line, for example
"sent 3 100 of 41 000 tokens in this namespace (92 % fewer)", computed from
the response's own fields.

### 2. Compression

Packs messages with zstd dictionaries trained per domain (data schemas,
e-commerce, code, finance, support, logs), encrypted with AES-256-GCM
with keys per tenant. With consent, dictionaries are retrained on your own
traffic, and a new version replaces the old only if it does better on
data it was not trained on.

**Use it when** agents or services send structured traffic to each other
(JSON tool responses, API payloads, logs) or store it, and bandwidth or
storage matters. The best packages save about 80 % one message at a time.

**Not for** lowering your model bill: packets are unpacked before a model
reads them, so compression does not reduce tokens. Also not for single
short messages: under about 100 bytes the packet's fixed part costs more
than it saves, so batch them (commit messages, for example, save 53 % in
batches of 50 and nothing alone).

`measure_traffic` measures your own messages with no account, and
`list_packages` shows every package's current figures, including how many
messages came out larger.

### 3. Portable pass

`issue_pass` gives your agent a signed pass (an ES256 JWT, valid for 15
minutes) that states who it acts for (`acts_for`), and optionally what it
claims to be allowed to do (`scope`) and who the pass is for (`audience`).
The issuing is recorded in the hash-chained audit log.

**Use it when** your agent calls a partner's API or another agent, and the
other side wants to know who the agent acts for, with a record that the
claim was made and when.

**Not for** access control or payments on its own. The pass proves that the
holder of a CAP-Shield key made the claim at that time. It does not check
that the claim is true, and there is no revocation list: the short lifetime
is the limit.

**Verified domain (optional).** One thing we do check: that the account
controls a domain. Set it up once:

1. `POST /api/v1/pass/domains` with `{"domain": "example.se"}` returns a
   TXT record, `_cap-shield.example.se` with the value
   `cap-shield-verify=<code>`.
2. Add it at your DNS provider.
3. `POST /api/v1/pass/domains/verify` with the same domain.

After that, `issue_pass` with `verified_domain: "example.se"` adds
`cap_verification` to the pass: `{"level": "domain", "domain": "example.se",
"method": "dns_txt", "verified_at": ...}`. The record is checked again after
30 days. `acts_for` and `scope` are still not checked; only the domain is.

**Standards and key binding.** The pass follows OAuth standards: the
RFC 8693 token-exchange layout (`profile="rfc8693"`), `scope` carried as
RFC 9396 `authorization_details`, and, with `holder_jwk`, binding to the
agent's own key so the pass is only valid with a DPoP proof (RFC 9449); a
copied pass is useless. The EU digital identity wallet and the IETF work
on agent identity build on the same OAuth base, so a link to a verified
company or person (for example via BankID or the EU wallet) can be added
later as an extra claim. That part is planned, not built.

**Examples.** An agent orders from a supplier, who sees a verified buyer
domain and a spending limit in `scope`. A support agent asks another
company's system about a case. An agent books or cancels on a customer's
behalf, and the booking system can show afterwards who it acted for.

**Verifying is free, for anyone, in three ways:**

1. The MCP tool `verify_pass`, with no key.
2. `POST https://cap-shield.se/api/v1/pass/verify` with `{"pass": "...",
   "audience": "..."}`, with no key (120 checks per hour per IP).
3. Offline, with any JWT library, against our public keys. No call to us
   at all, and no limit:

```python
import jwt   # pip install "pyjwt[crypto]"

keys = jwt.PyJWKClient("https://cap-shield.se/.well-known/jwks.json")
claims = jwt.decode(token, keys.get_signing_key_from_jwt(token).key,
                    algorithms=["ES256"],
                    issuer="https://cap-shield-robin.fly.dev",
                    audience="your-service-id")  # omit if the pass names none
print(claims["cap_acts_for"], claims.get("cap_scope"),
      claims.get("cap_verification"))   # None unless a domain was verified
```

The issuer stays `https://cap-shield-robin.fly.dev`, so that passes already
issued stay valid after the move to cap-shield.se.

A ready-made verifier that also checks scope and, if you ask for it, a
verified domain (`require_verified_domain="example.se"`), and refuses passes
addressed to someone else: [cap_pass_verify_referens.py](cap_pass_verify_referens.py),
also at https://cap-shield.se/cap_pass_verify_referens.py. It needs only
`pyjwt[crypto]` and `requests`.

## When it helps, and when it helps less

So you know what to expect before you plug it in.

**Fits well**

- **One agent that does many things.** Its history mixes topics; each task gets only what concerns it.
- **Context rebuilt for every call:** agents, RAG, memory that changes between steps. Without selection the model rereads everything each time.
- **Content and support loops.** Remember what has already been published or answered, and find earlier similar items before writing the next.
- **Long histories per customer or case,** where only a small part answers today's question.

**Helps less**

- **Short histories.** With little stored, the automatic mode sends all of it; there is little to remove.
- **Prompts that start the same every time.** Your model provider's cache, or Ollama's, already saves most of that cost.
- **Questions about everything at once** (summarise it all, count every case). Use the wide escalation context or a larger budget.
- **Compression** saves bytes on the wire and in storage, not model tokens. Single short messages compress poorly; send them in batches.
- **The agent pass** shows who an agent acts for and with what mandate. It is not a verified identity of the KYC kind.

## All tools

Fifteen tools. Four work with no account at all.

| Part | Tool | Use it to | Key |
|---|---|---|---|
| Memory | `remember` | store something to recall later | yes |
| Memory | `remember_batch` | store up to 100 entries in one call | yes |
| Memory | `assemble_context` | get only the entries that answer a question, within a token budget | yes |
| Memory | `assemble_escalation_context` | get a wider, date-headed context when the narrow one was not enough | yes |
| Memory | `list_memories` | see what is stored | yes |
| Memory | `update_memory` | replace an entry (the old text is kept as history) | yes |
| Memory | `forget` | permanently delete entries | yes |
| Memory | `start_sandbox` | try memory for 24 hours without an account | no |
| Compression | `measure_traffic` | measure what your own messages would save | no |
| Compression | `list_packages` | see the dictionaries and how each performs | no |
| Compression | `pack_batch` / `unpack_batch` | compress several messages into one packet, and back | yes |
| Pass | `issue_pass` | give your agent a 15-minute signed pass | yes |
| Pass | `verify_pass` | check a pass someone gave you | no |
| Account | `get_account` | get an API key (needs an email address) | email |

The memory tools also accept a `sandbox_key` from `start_sandbox`. The full
descriptions are what `tools/list` returns; they are written for the model
that chooses between tools, and we test that choice: in our latest run
(`gpt-6-luna`, 20 tasks three times each, our tools mixed with ten common
agent tools) the model picked the right CAP-Shield tool for 40 of 42 tasks,
and left our tools alone for 18 of 18 tasks they did not fit.
[SKILL.md](SKILL.md) tells an agent when to use each tool, and when not.

## Connect

**Claude Code, as a plugin** (server plus skill):

```
/plugin install cap-shield --marketplace robinlidberg-dot/cap-shield-mcp
```

**Gemini CLI, as an extension** (server plus skill):

```
gemini extensions install https://github.com/robinlidberg-dot/cap-shield-mcp
```

The free tools and `start_sandbox` work at once. To use your own key, add
the server to your Gemini settings with the `Authorization` header below.

**Any agent that reads skills**, via [skills.sh](https://skills.sh):

```
npx skills add robinlidberg-dot/cap-shield-mcp
```

The skill tells the agent when CAP-Shield helps, when it does not, and how
to report the measured figures.

**Cline:** add this to `cline_mcp_settings.json` (MCP Servers → Configure),
then start a new task:

```json
{
  "mcpServers": {
    "cap-shield": {
      "type": "streamableHttp",
      "url": "https://cap-shield.se/mcp"
    }
  }
}
```

Keep `"type": "streamableHttp"`: without it Cline assumes the older SSE
transport, which this server does not offer. The same applies to any client
that asks which transport to use.

**Any MCP client that takes a remote server:** `https://cap-shield.se/mcp`.
The free tools need nothing more. For the rest, add a request header:

| Header | Value |
|---|---|
| `Authorization` | `Bearer YOUR_KEY` |

The `Bearer ` prefix is required. An agent that gets its key in the middle
of a session (from `get_account`) and cannot change its own headers can pass
it as the `api_key` argument to the tools that need one instead. OAuth sign-in with a CAP-Shield account is
also supported (metadata at `/.well-known/oauth-protected-resource`): a
tool that needs an account, called without a key, answers 401 with where
to sign in.

**Locally, over stdio:** `pip install cap-shield` gives the command
`cap-shield-mcp`, or take the single file, which needs only Python 3.9+:

```bash
curl -O https://cap-shield.se/cap_mcp.py
```

```json
{
  "mcpServers": {
    "cap-shield": {
      "command": "python",
      "args": ["/absolute/path/to/cap_mcp.py"],
      "env": {"CAP_SHIELD_API_KEY": "your key"}
    }
  }
}
```

Keys: from `get_account`, or the console at https://cap-shield.se/console.

## Answers from memory, with your own model

For questions the narrow selection cannot answer (dates such as "last
Saturday", counts across sessions, a detail that ranked low),
`assemble_escalation_context` returns a wider context with a date header on
every session. `cap_escalate_helper.py` (with `cap_fokuslasare.py`) answers
from it with **your** model key, from your machine. Both files are in this
repository and in the `cap-shield` package. They use only the standard
library and import `openai` or `anthropic` when used. Defaults:
`gpt-6-luna` and `claude-sonnet-5-5`; pass `model=` to choose.

**Smaller context, optional:** `token_budget="auto"` sends 32 000 tokens
for questions with no sign of counting, comparing, time or several things,
and the full budget otherwise. The response shows the choice in
`budget_choice`. The default stays the full budget, because the three
answers lost were about time or order.

**Cost:** the helper puts the context first with an explicit prompt-cache
breakpoint, so repeated reads are billed at the cached rate: 0.612 to
0.158 USD per 100 questions with `gpt-6-luna` (−74 %), 229 correct against
231 without the cache, on 300 held-out questions.

## If CAP-Shield does not answer

Your agent keeps working. The Python SDK takes `fallback=`: the text to
use instead, or a function that returns it. If the service cannot be
reached, does not answer in time, or answers with a server error,
`context()` returns your fallback with `method="fallback"`. Mistakes in
your own request (key, namespace, budget) still raise, so they are never
hidden.

```python
ctx = cap.context("support", question,
                  fallback=lambda: "\n".join(last_messages[-20:]))
```

## Any model, any language: plain HTTP

CAP-Shield returns the context as text; you send it to whichever model you
use. This needs `curl` and `jq`, and no account: the sandbox key lasts 24
hours.

```bash
CAP=https://cap-shield.se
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
Ollama. For dates and counts across many sessions, use
`/api/v1/memory/assemble-escalation` with the same body (without
`token_budget`).

## Trust and compliance

- **Where it runs:** Stockholm (Fly.io, region `arn`), on a dedicated
  volume. Fly.io is a US company.
- **No model calls:** selection and compression run without a language
  model.
- **GDPR consent per tenant:** training, aggregate statistics, automatic
  retraining and context reduction are each off until you say yes. Export
  and erasure (Art. 17) have their own endpoints; see
  https://cap-shield.se/privacy
- **Isolation:** each tenant's memory and dictionaries are stored
  separately and never shared.
- **Audit:** SHA-256 hash-chained event log, metadata only. The chain head
  is timestamped daily by an independent RFC 3161 authority, and the
  receipts are public at `/.well-known/audit-anchors.json`. Passes are
  ES256-signed and verifiable by anyone at `/.well-known/jwks.json`.

## Batching, numbers and portability

Selection saves **tokens in the context**. Compression saves **bytes over
the wire** and in storage. They are different mechanisms; adding them
together gives a number that means nothing.

**Batching has a security condition.** Messages packed together share one
compression context, which opens a CRIME/BREACH-style side channel: someone
who can place chosen text in the same batch as a secret, and see the batch
size, learns something about the secret. Only batch messages that already
share a trust boundary. The REST endpoint offers optional padding that
closes the leak (off by default); the MCP `pack_batch` tool has none.
Packing one message at a time does not have this problem.

**Portability:** dictionary versions are never deleted, and the export
carries the dictionary binaries. A standalone unpacker runs with no
gateway, no network and no account: https://cap-shield.se/cap_unpack.py

## Try it on Glama

[![robinlidberg-dot/cap-shield-mcp MCP server](https://glama.ai/mcp/servers/robinlidberg-dot/cap-shield-mcp/badges/score.svg)](https://glama.ai/mcp/servers/robinlidberg-dot/cap-shield-mcp)
[![CAP-Shield MCP connector](https://glama.ai/mcp/connectors/io.github.robinlidberg-dot/cap-shield/badges/score.svg)](https://glama.ai/mcp/connectors/io.github.robinlidberg-dot/cap-shield)

CAP-Shield is listed on Glama, both as a
[server](https://glama.ai/mcp/servers/robinlidberg-dot/cap-shield-mcp) and
as a [remote connector](https://glama.ai/mcp/connectors/io.github.robinlidberg-dot/cap-shield).
There you can browse the tools, see their quality score and endpoint
health, and try the server in the
[MCP Inspector](https://glama.ai/mcp/inspector) before connecting it.

## Status

Beta. Current versions: [PyPI](https://pypi.org/project/cap-shield/) and
the [MCP Registry](https://registry.modelcontextprotocol.io) entry
`io.github.robinlidberg-dot/cap-shield`.

Docs: https://cap-shield.se/docs/quickstart ·
Console: https://cap-shield.se/console ·
Contact: robin@cap-shield.se

## Licence

MIT — see [LICENSE](LICENSE).
