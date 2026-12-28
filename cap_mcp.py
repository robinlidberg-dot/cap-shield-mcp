"""
CAP-Shield — MCP-server
========================
Gör tjänsten upptäckbar för AI-agenter.

VARFÖR DENNA FINNS:
  /.well-known/cap-shield.json beskriver hela ytan maskinläsbart, men
  hjälper bara någon som REDAN känner till domänen. Ingen agent letar
  där spontant.

  Fyra register avgör synligheten i praktiken — mcp.so, smithery.ai,
  glama.ai och awesome-mcp-servers — och de listar MCP-servrar. Ett
  REST-API syns inte där, hur välbeskrivet det än är.

  Det här är alltså inte ett nytt API. Det är samma API med ett omslag
  som gör att en agent kan hitta det.

VARFÖR INGET MCP-SDK:
  Protokollet är JSON-RPC 2.0 över stdio. Ett SDK sparar femtio rader
  och lägger till ett beroende som måste hållas synkat med
  protokollversionen. För en server med fem verktyg är det fel affär.

KÖR:
    python cap_mcp.py

KONFIGURATION i en agents mcp-inställningar:
    {
      "mcpServers": {
        "cap-shield": {
          "command": "python",
          "args": ["/sökväg/till/cap_mcp.py"],
          "env": {"CAP_SHIELD_API_KEY": "cap_live_..."}
        }
      }
    }

Utan nyckel fungerar bara measure — och det är avsiktligt. En agent ska
kunna MÄTA innan någon registrerar sig.
"""

from __future__ import annotations

import contextvars
import json
import os
import sys
from typing import Any

BAS = os.environ.get("CAP_SHIELD_URL", "https://cap-shield.se")
PROTOKOLL = "2024-11-05"
VERSION = "0.7.11"  # 2026-12-25: api_key-argumentet (steg 255)

# Steg 141: vad en agent behöver veta om VAR datan finns och VEM som
# rör den, på det ställe den läser först. EN källa: gatewayen, upptäckts-
# dokumentet och initialize läser alla härifrån. Varje rad är
# kontrollerad mot koden (se patch_steg141.py) -- ändra inte en rad här
# utan att ändra det den beskriver.
FORTROENDE = {
    "summary": (
        "Hosted in Stockholm (Fly.io, region arn). No language model is "
        "called inside the service. GDPR consent per tenant, off until "
        "you say yes. Dictionaries trained only on your own traffic, in "
        "your isolated space. Hash-chained audit log; passes are "
        "ES256-signed and verifiable via JWKS."
    ),
    "hosting": (
        "Fly.io, Stockholm region (arn). Memory and dictionaries are "
        "stored on a dedicated volume there. Fly.io is a US company."
    ),
    "model_calls": (
        "None. Selection and compression run without a language model, "
        "so your text is not sent to OpenAI, Anthropic or any other "
        "model provider by CAP-Shield."
    ),
    "gdpr": (
        "Consent per tenant: training, aggregate_stats, auto_mature and "
        "context_reduction are each off until you say yes, and "
        "independent of each other. Export: GET /api/v1/gdpr/export. "
        "Erasure (Art. 17): POST /api/v1/gdpr/erase, after reading "
        "GET /api/v1/gdpr/erase-info."
    ),
    "own_dictionaries": (
        "With training consent, dictionaries are trained on your own "
        "traffic, stored in your isolated space and never shared with "
        "other customers. A retrained version replaces the old one only "
        "if it compresses better on held-out data neither was trained on."
    ),
    "audit": (
        "Event log hash-chained with SHA-256, metadata only, never "
        "message text. Tamper-evident, and the chain head is timestamped "
        "once a day by an independent RFC 3161 authority (FreeTSA, "
        "DigiCert as fallback); the "
        "receipts are public at /.well-known/audit-anchors.json, so a "
        "rewrite of anything before a published receipt can be detected "
        "outside our server. Passes from issue_pass are ES256-signed JWTs "
        "anyone can verify at /.well-known/jwks.json."
    ),
    "details": "/privacy",
}

# Det en klient visar modellen vid initialize (MCP-fältet
# "instructions"). Klienter som inte känner fältet ignorerar det.
INSTRUKTIONER = (
    "CAP-Shield selects the memory entries that answer a question within a "
    "token budget (assemble_context), and compresses agent traffic. Start "
    "with measure_traffic or start_sandbox; neither needs an account. "
    "Trust: " + FORTROENDE["summary"] + " Details: list_packages returns a "
    "'trust' section, and /privacy has the full statement."
)


# ----------------------------------------------------------------------
# Verktygen
# ----------------------------------------------------------------------
# BESKRIVNINGARNA ÄR RIKTADE TILL EN MODELL, inte till en människa.
# En agent väljer verktyg på beskrivningen ensam — den ser ingen
# dokumentation, inget exempel och ingen landningssida. Därför står det
# rakt ut vad varje verktyg INTE gör, så att den inte väljer fel.
VERKTYG = [
    {
        "name": "measure_traffic",
        "description": (
            "Measure how much of your own agent traffic could be saved. "
            "NO ACCOUNT OR KEY NEEDED — use this first. Returns byte "
            "savings over the wire and, if a query is given, token savings "
            "from selective context retrieval. With 20 or more messages it "
            "also compares our curated dictionary with one trained on half "
            "of your messages, measured on the other half "
            "('own_traffic_dictionary'). Your text is never stored: it is "
            "compressed in memory and discarded, with any temporary "
            "dictionary. Only anonymous result numbers (package, rough size "
            "and format, savings) are kept, with no text and no IP address. "
            "Rate limited to 20 "
            "calls per hour per IP. The response includes a 'trust' "
            "section: hosted in Stockholm, no language model called."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "texts": {
                    "type": "array", "items": {"type": "string"},
                    "description": (
                        "Your actual messages. 200 max; 20+ to also measure "
                        "a dictionary trained on your own traffic."),
                },
                "query": {
                    "type": "string",
                    "description": (
                        "Optional. What your agent would search its memory "
                        "for. Given this, token savings are measured too."),
                },
                "dict_id": {
                    "type": "string", "default": "finance",
                    "description": (
                        "Which trained dictionary to measure against. Call "
                        "list_packages to see the options and their measured "
                        "figures."),
                },
            },
            "required": ["texts"],
        },
    },
    {
        "name": "list_packages",
        "description": (
            "List the available dictionaries with their MEASURED "
            "compression, including the ones that perform badly. Each entry "
            "says whether it works one message at a time or only batched, "
            "and how many messages came out LARGER. No key needed. Also "
            "returns 'trust': where data is stored, GDPR consent per "
            "tenant, dictionaries trained only on your own traffic, and "
            "the audit log."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "remember",
        "description": (
            "Use when something should be remembered for later: stores "
            "one memory entry. REQUIRES A KEY. "
            "This does not call any language model — it stores text in an "
            "isolated per-tenant archive. Use assemble_context to get "
            "relevant entries back."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "namespace": {"type": "string",
                              "description": "Groups related memories."},
                "text": {"type": "string"},
                "item_id": {
                    "type": "string",
                    "description": (
                        "Optional. Same id overwrites the entry. Omit for "
                        "a generated one."),
                },
                "ttl_days": {
                    "type": "integer",
                    "description": (
                        "Optional. After this many days, assemble_context "
                        "stops selecting this entry. It is not deleted, "
                        "just no longer chosen. Omit to keep it eligible "
                        "indefinitely, as before this field existed."),
                },
                "context": {
                    "type": "string",
                    "description": (
                        "Optional. Text that came just before this entry, "
                        "e.g. the question a reply answers. Used only to "
                        "find the entry later; the stored text is unchanged."),
                },
                "created_at": {
                    "type": "string",
                    "description": (
                        "Optional. When it was said, ISO 8601 (2026-12-03 or "
                        "2026-12-03T10:15:00Z). Defaults to now. Gives the "
                        "right dates when you import an older history."),
                },
            },
            "required": ["namespace", "text"],
        },
    },
    {
        "name": "remember_batch",
        "description": (
            "Use when several things should be remembered at once: stores "
            "up to 100 memory entries in ONE call. REQUIRES A KEY. "
            "Counts as one call against the rate limit and one packet per "
            "entry against the monthly quota, so prefer it over many "
            "remember calls. All or nothing: duplicate ids or a blocked "
            "entry reject the whole batch before anything is stored. "
            "Does not call any language model."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "namespace": {"type": "string",
                              "description": "Groups related memories."},
                "items": {
                    "type": "array", "minItems": 1, "maxItems": 100,
                    "items": {
                        "type": "object",
                        "properties": {
                            "text": {"type": "string"},
                            "item_id": {
                                "type": "string",
                                "description": (
                                    "Optional. a-z, 0-9, - and _, at most "
                                    "64 characters. Same id overwrites. "
                                    "Omit for a generated one.")},
                            "ttl_days": {"type": "integer"},
                            "context": {"type": "string"},
                            "created_at": {
                                "type": "string",
                                "description": (
                                    "Optional. When it was said, ISO 8601. "
                                    "Defaults to now.")},
                        },
                        "required": ["text"],
                    },
                },
                "conversation": {
                    "type": "boolean", "default": False,
                    "description": (
                        "The items are turns of one conversation, in order: "
                        "each is then also found through the turn before it. "
                        "Use it when storing chat history."),
                },
            },
            "required": ["namespace", "items"],
        },
    },
    {
        "name": "list_memories",
        "description": (
            "List what is stored, newest first, with a short preview of "
            "each entry and its item_id. REQUIRES A KEY. Omit namespace to "
            "list your namespaces instead. Use the item_id with "
            "update_memory or forget. Read-only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "namespace": {"type": "string",
                              "description": "Omit to list namespaces."},
                "offset": {"type": "integer", "minimum": 0},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100,
                          "description": "Default 50."},
                "tag": {"type": "string",
                        "description": "Only entries with this tag."},
            },
        },
    },
    {
        "name": "update_memory",
        "description": (
            "Replace the text of an EXISTING memory entry. REQUIRES A KEY. "
            "Fails with MEMORY_NOT_FOUND if the item_id does not exist "
            "(use remember to create). The previous text is kept in the "
            "entry's version history; created date and tags are kept."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "namespace": {"type": "string"},
                "item_id": {"type": "string"},
                "text": {"type": "string"},
                "ttl_days": {"type": "integer",
                             "description": "Optional. Omit to keep the current expiry."},
            },
            "required": ["namespace", "item_id", "text"],
        },
    },
    {
        "name": "forget",
        "description": (
            "Permanently delete up to 100 memory entries, including their "
            "version history. REQUIRES A KEY. Cannot be undone. Unknown "
            "ids are reported in not_found, not treated as an error."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "namespace": {"type": "string"},
                "item_ids": {"type": "array", "items": {"type": "string"},
                             "minItems": 1, "maxItems": 100},
            },
            "required": ["namespace", "item_ids"],
        },
    },
    {
        "name": "assemble_context",
        "description": (
            "Retrieve the memory entries that answer a question, within a "
            "token budget. REQUIRES A KEY. Send the returned 'context' to "
            "your language model INSTEAD of the whole history. "
            "This does not call a model itself — it selects what to send. "
            "The budget is a ceiling, not a target: selection stops where "
            "relevance runs out, often well below it. The response says "
            "how many entries were left behind and why. If the response "
            "has a 'budget_warning', the best match did not fit: call "
            "again with its suggested_token_budget."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "namespace": {"type": "string"},
                "query": {"type": "string",
                          "description": "What you need context about."},
                "token_budget": {"type": "integer", "default": 2000},
                "budget_level": {
                    "type": "string", "enum": ["low", "medium", "high"],
                    "description": (
                        "Instead of token_budget: low, medium or high, the "
                        "smallest measured budget that included all the "
                        "evidence for 80, 90 or 95 % of questions. "
                        "budget_choice in the response says what was used."),
                },
                "target_evidence_pct": {
                    "type": "number", "minimum": 1, "maximum": 100,
                    "description": (
                        "Instead of token_budget: the share of questions "
                        "that should get all their evidence, any value; the "
                        "smallest budget reaching it on the measured curve "
                        "is used."),
                },
                "entry_token_cap": {
                    "type": "integer", "minimum": 50, "maximum": 4000,
                    "description": (
                        "Optional. Entries longer than this are returned as "
                        "an excerpt (opening + best-matching passage, marked "
                        "[...]), so more entries fit in the budget."),
                },
                "spread_over_time": {
                    "type": "boolean", "default": False,
                    "description": (
                        "After the strongest matches, cover the whole "
                        "timeline: for questions about an order of events, "
                        "a progression or a summary."),
                },
                "fill_budget": {
                    "type": "boolean", "default": False,
                    "description": (
                        "Use the whole budget instead of stopping where "
                        "relevance drops."),
                },
                "include_standing": {
                    "type": "boolean", "default": False,
                    "description": (
                        "Always include the user's standing instructions "
                        "and preferences that fit this query ('Always ...', "
                        "'I prefer ...', or tagged instruction/preference), "
                        "even when worded differently from the question."),
                },
                "standing_budget": {
                    "type": "integer", "minimum": 0, "maximum": 4000,
                    "description": (
                        "With include_standing: extra tokens for the "
                        "instructions on top of token_budget, so they do not "
                        "displace memories. 0 = inside token_budget."),
                },
                "auto_spread": {
                    "type": "boolean", "default": False,
                    "description": (
                        "For questions about a progression ('in what order', "
                        "'summarize', 'over time'), cover the whole timeline "
                        "with short excerpts instead of the best matches."),
                },
                "entry_token_cap_speakers": {
                    "type": "array", "items": {"type": "string"},
                    "description": (
                        "Optional, with entry_token_cap: shorten only entries "
                        "from these speakers, e.g. [\"assistant\"]; the rest "
                        "are returned whole."),
                },
                "whole_top": {
                    "type": "integer", "minimum": 0, "maximum": 50,
                    "description": (
                        "Optional, with entry_token_cap: the N best matches "
                        "are always returned whole."),
                },
                "extra_queries": {
                    "type": "array", "items": {"type": "string"},
                    "maxItems": 5,
                    "description": (
                        "Optional. 2-5 sub-questions or imagined answers you "
                        "write yourself (e.g. for 'What recipes has Joanna "
                        "made?': 'Joanna baked a dessert', 'I cooked a new "
                        "dish for dinner'). Each is searched too and the "
                        "results combined; use it for questions whose answer "
                        "is spread over several memories."),
                },
                "speaker_weights": {
                    "type": "object",
                    "additionalProperties": {"type": "number", "minimum": 0, "maximum": 2},
                    "description": (
                        "Optional. Score multiplier per speaker label, e.g. "
                        "{\"assistant\": 0.5} to favour what the user said "
                        "over your own earlier replies."),
                },
                "order": {
                    "type": "string", "enum": ["relevance", "time"],
                    "default": "relevance",
                    "description": "time = oldest first, so the model sees what came before what.",
                },
                "reduce": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Opt-in (FAS L): shorten the assembled context "
                        "with a small, local, task-agnostic model before "
                        "it is returned, to lower your own model's token "
                        "cost. Requires tenant consent for "
                        "context_reduction (set via /api/v1/gdpr/"
                        "consent) — otherwise the call is rejected with "
                        "SAMTYCKE_KRAVS instead of silently ignoring the "
                        "request. NOT query-aware: selection is driven "
                        "by what is least informative in general, not "
                        "by this query."
                    ),
                },
                "target_tokens": {
                    "type": "integer",
                    "description": (
                        "Only relevant together with reduce=true. How "
                        "many tokens the assembled context should be "
                        "shortened to. Omit for a default halving of "
                        "what was actually retrieved."
                    ),
                },
            },
            "required": ["namespace", "query"],
        },
    },
    {
        "name": "assemble_escalation_context",
        "description": (
            "Retrieve a WIDE context for a question your model could not "
            "answer from assemble_context. REQUIRES A KEY. Use it when "
            "assemble_context returned escalate_recommended=true, or when "
            "the answer depends on dates, counts or several sessions. "
            "This does not call a model itself. Returns 'context' (up to "
            "token_budget, default 150 000 tokens: lower it if your "
            "model's window is smaller), where each stored entry starts "
            "with a header '--- Session YYYY/MM/DD (Ddd) HH:MM ---' giving "
            "when it was stored, and 'utelamnat_kontext': lower-ranked "
            "entries that were left out, in the same format. Read those "
            "only if the answer is still missing from 'context'. Python "
            "users can pass the whole response to "
            "cap_escalate_helper.answer_question()."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "namespace": {"type": "string"},
                "query": {"type": "string",
                          "description": "The question to answer."},
                "token_budget": {
                    "type": ["integer", "string"], "default": 150000,
                    "description": (
                        "Ceiling for 'context'. The default is what the "
                        "method was measured with. \"auto\": 32 000 tokens "
                        "for questions with no sign of counting, comparing, "
                        "time or several things, the default otherwise "
                        "(measured: 235 against 236 correct of 249 "
                        "LongMemEval questions, 32 % fewer tokens). The "
                        "response shows the choice in 'budget_choice'."),
                },
                "utelamnat_tokens": {
                    "type": "integer", "default": 60000,
                    "description": (
                        "Ceiling for 'utelamnat_kontext'. 0 = none."),
                },
                "selection": {
                    "type": "string", "enum": ["sessions", "turns"],
                    "default": "sessions",
                    "description": (
                        "\"turns\": build the context from individual "
                        "turns, the user's own first, under each entry's "
                        "dated header (default budget 16 000 tokens). "
                        "Measured on LongMemEval-S: 94.4 % correct at about "
                        "13 300 tokens on 251 held-out questions, against "
                        "84.2 % for whole sessions at the same budget. "
                        "Best when entries are chat transcripts with "
                        "'User:' / 'Assistant:' lines."),
                },
            },
            "required": ["namespace", "query"],
        },
    },
    {
        "name": "start_sandbox",
        "description": (
            "Only for TRYING memory without an account. Not needed when a "
            "key is configured, and not for real data. Returns a temporary "
            "sandbox_key; pass it as the sandbox_key argument to remember, "
            "remember_batch, assemble_context, list_memories, "
            "update_memory or forget. Everything is deleted after 24 hours. "
            "Limits: 200 entries, 1 MB of text. No email needed. Do not "
            "store real personal data in a sandbox."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_account",
        "description": (
            "Get an account and an API key. Requires an email address. "
            "The key is returned ONCE and cannot be shown again — store it "
            "immediately. To use it in THIS session, pass it as the "
            "api_key argument to the tools that need a key (an agent "
            "usually cannot change its own connection headers). For later "
            "sessions, tell the user to add it to the MCP client settings "
            "as the header 'Authorization: Bearer <key>'. Beta quotas are "
            "low by design; they are hard stops, never overage billing."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "email": {"type": "string"},
                "traffic": {
                    "type": "string",
                    "description": "Optional. What your agent sends.",
                },
            },
            "required": ["email"],
        },
    },
    {
        "name": "issue_pass",
        "description": (
            "Issue a short-lived (15 minute) signed credential (a JWT) "
            "stating who the caller acts for. REQUIRES A KEY. Anyone can "
            "verify it independently against /.well-known/jwks.json — "
            "without calling CAP-Shield again. 'acts_for' and 'scope' are "
            "NOT validated against reality: the pass only attests that the "
            "key holder claimed this, at this time, and that the claim is "
            "recorded in the audit chain. This is identity and claimed "
            "authorization, not a payment or access-control mechanism."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "acts_for": {
                    "type": "string",
                    "description": "Who the agent claims to act for, e.g. 'acme-corp/procurement'.",
                },
                "audience": {
                    "type": "string",
                    "description": "Optional. Who the pass is shown to.",
                },
                "scope": {
                    "type": "object",
                    "description": (
                        "Optional, freeform, NOT validated. Example: "
                        '{"can_read": "invoice_json", "max_budget_usd": 500}.'),
                },
                "verified_domain": {
                    "type": "string",
                    "description": (
                        "Optional. A domain this account has proven it "
                        "controls (DNS TXT, set up once via POST "
                        "/api/v1/pass/domains). Adds cap_verification, the "
                        "only claim CAP-Shield has actually checked."),
                },
            },
            "required": ["acts_for"],
        },
    },
    {
        "name": "verify_pass",
        "description": (
            "Check a CAP-Shield pass you were given: signature against "
            "CAP-Shield's published keys, issuer, expiry, and, if you give "
            "them, audience and required scope. No key needed. Returns "
            "valid true/false with the reason and the claims. It cannot "
            "tell you whether acts_for is TRUE, only that a key holder "
            "claimed it."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "pass": {"type": "string",
                         "description": "The JWT from issue_pass."},
                "audience": {"type": "string",
                             "description": ("Your own identifier. Omit "
                                             "only if any audience is fine.")},
                "required_scope": {"type": "object",
                                   "description": ("Key/value pairs that "
                                                   "must be in cap_scope.")},
            },
            "required": ["pass"],
        },
    },
    {
        "name": "pack_batch",
        "description": (
            "Pack several messages into ONE compressed packet instead of "
            "packing them one at a time. REQUIRES A KEY. Worth it for many "
            "small/medium messages (the per-message header cost is paid "
            "once per batch, and zstd shares context across them) — for a "
            "single message this has no advantage. Returns packet_b64 "
            "(hand it to unpack_batch to get the messages back) plus the "
            "measured byte savings versus packing each message separately. "
            "SECURITY: only batch messages that already share the SAME "
            "trust boundary (same tenant/agent — nothing attacker-"
            "influenced mixed in with a secret). Batched messages share one "
            "compression context, which can leak size-based information "
            "between them (a CRIME/BREACH-style side channel). There is no "
            "padding mitigation on this endpoint today, so trust-boundary "
            "separation is the only protection — don't rely on padding."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "texts": {
                    "type": "array", "items": {"type": "string"},
                    "description": (
                        "The messages to batch together, in order. Two or "
                        "more — a single message gets no benefit."),
                },
                "dict_id": {
                    "type": "string", "default": "finance",
                    "description": (
                        "Which trained dictionary to compress against. Call "
                        "list_packages to see the options."),
                },
                "agent_id": {
                    "type": "string",
                    "description": "Optional. A label for audit/metrics.",
                },
                "never_larger": {
                    "type": "boolean", "default": False,
                    "description": (
                        "Optional. If the packet would not be smaller than "
                        "the messages themselves, get the messages back "
                        "unchanged and unencrypted (sent_as_is: true) "
                        "instead of a packet."),
                },
            },
            "required": ["texts"],
        },
    },
    {
        "name": "unpack_batch",
        "description": (
            "Unpack a batch packet made by pack_batch (or by the "
            "/api/v1/pack-batch endpoint) back into the exact original list "
            "of messages, in order. REQUIRES A KEY. Not for a packet made "
            "by the single-message pack endpoint — that is a different "
            "format and this will reject it."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "packet_b64": {
                    "type": "string",
                    "description": "The packet_b64 returned by pack_batch.",
                },
                "agent_id": {
                    "type": "string",
                    "description": "Optional. A label for audit/metrics.",
                },
            },
            "required": ["packet_b64"],
        },
    },
]

# Steg 111: titel och beteendeanteckningar per verktyg (MCP ToolAnnotations).
# Claudes connectors-katalog och ChatGPT:s pluginkatalog kräver dem, och
# en klient använder dem för att avgöra vad som får köras utan att fråga.
# readOnlyHint: ändrar ingenting som användaren äger.
# destructiveHint: kan skriva över eller ta bort (gäller bara om inte
#   readOnly). Steg 128: update_memory och forget är de enda som sätter
#   den. remember med ett id som redan finns skriver också över, men
#   utan id skapas alltid en ny post -- additivt som standard.
# openWorldHint: når andra än CAP-Shields egen tjänst. Inget gör det.
# Kvot och telemetri räknas upp av alla anrop; det räknas inte som att
# ändra användarens data.
# Steg 129: sandbox_key på alla minnesverktyg. Valfri; utan den gäller
# nyckeln ur miljön (stdio) eller Authorization-huvudet (/mcp).
SANDLADA_VERKTYG = ("remember", "remember_batch", "assemble_context",
                    "assemble_escalation_context", "list_memories",
                    "update_memory", "forget")
# Steg 255: api_key på ALLA verktyg som kräver nyckel. En agent kan sällan
# ändra sin egen anslutnings Authorization-huvud, så en nyckel från
# get_account (eller konsolen) måste kunna följa med som argument.
NYCKEL_VERKTYG = SANDLADA_VERKTYG + ("issue_pass", "pack_batch",
                                     "unpack_batch")
API_KEY_SCHEMA = {
    "type": "string",
    "description": (
        "Optional. Your CAP-Shield API key (cap_live_...), from "
        "get_account or the console. Use it when the key is not already "
        "configured in the MCP client, for example right after "
        "get_account. A key passed here is visible in the conversation; "
        "for regular use, configure it as the header "
        "'Authorization: Bearer <key>' instead.")}
for _v in VERKTYG:
    if _v["name"] in NYCKEL_VERKTYG:
        _v["inputSchema"].setdefault("properties", {})["api_key"] = dict(
            API_KEY_SCHEMA)
    if _v["name"] in SANDLADA_VERKTYG:
        _v["inputSchema"].setdefault("properties", {})["sandbox_key"] = {
            "type": "string",
            "description": ("Optional. A temporary key from start_sandbox, "
                            "for trying without an account.")}
        _v["description"] = _v["description"].replace(
            "REQUIRES A KEY.",
            "REQUIRES A KEY, normally already configured. Without one, "
            "pass your key as api_key, or a sandbox_key from start_sandbox "
            "for trying.", 1)
    elif _v["name"] in NYCKEL_VERKTYG:
        _v["description"] = _v["description"].replace(
            "REQUIRES A KEY.",
            "REQUIRES A KEY, normally already configured. Without one, "
            "pass your key as api_key.", 1)

# ----------------------------------------------------------------------
# Steg 132: outputSchema för verktygen vars svar agenten läser fält ur.
# Tillåtande med avsikt: bara det som alltid finns är required, och
# additionalProperties lämnas öppet. Se hantera() för structuredContent.
# ----------------------------------------------------------------------
_STR_ELLER_NULL = {"type": ["string", "null"]}
UTSCHEMAN = {
    "remember": {
        "type": "object",
        "properties": {
            "namespace": {"type": "string"},
            "item_id": {"type": "string"},
            "tokens_est": {"type": "integer"},
            "raw_bytes": {"type": "integer"},
            "wire_bytes": {"type": "integer"},
            "expires_utc": _STR_ELLER_NULL,
        },
        "required": ["namespace", "item_id"],
    },
    "remember_batch": {
        "type": "object",
        "properties": {
            "namespace": {"type": "string"},
            "stored": {"type": "integer"},
            "items": {"type": "array", "items": {
                "type": "object",
                "properties": {"item_id": {"type": "string"}},
                "required": ["item_id"]}},
        },
        "required": ["namespace", "stored", "items"],
    },
    "list_memories": {
        "type": "object",
        "description": ("With a namespace: a page of entries. Without: "
                        "'namespaces' only."),
        "properties": {
            "namespaces": {"type": "array", "items": {
                "type": "object",
                "properties": {"namespace": {"type": "string"},
                               "items": {"type": "integer"}}}},
            "namespace": {"type": "string"},
            "total": {"type": "integer"},
            "offset": {"type": "integer"},
            "limit": {"type": "integer"},
            "next_offset": {"type": ["integer", "null"]},
            "items": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "string"},
                    "created_utc": _STR_ELLER_NULL,
                    "updated_utc": _STR_ELLER_NULL,
                    "expires_utc": _STR_ELLER_NULL,
                    "expired": {"type": "boolean"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "preview": _STR_ELLER_NULL,
                },
                "required": ["item_id"]}},
        },
    },
    "update_memory": {
        "type": "object",
        "properties": {
            "namespace": {"type": "string"},
            "item_id": {"type": "string"},
            "version": {"type": "integer"},
            "previous_version": {"type": "integer"},
            "created_utc": _STR_ELLER_NULL,
            "updated_utc": _STR_ELLER_NULL,
            "expires_utc": _STR_ELLER_NULL,
        },
        "required": ["namespace", "item_id", "version"],
    },
    "forget": {
        "type": "object",
        "properties": {
            "namespace": {"type": "string"},
            "forgotten": {"type": "array", "items": {"type": "string"}},
            "not_found": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["namespace", "forgotten", "not_found"],
    },
    "assemble_context": {
        "type": "object",
        "properties": {
            "context": {"type": "string",
                        "description": "Send this to the model."},
            "item_ids": {"type": "array", "items": {"type": "string"}},
            "tokens_used_est": {"type": "integer"},
            "escalate_recommended": {"type": "boolean"},
            "budget_warning": {"type": ["object", "null"]},
            "possible_conflicts": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "item_ids": {"type": "array", "items": {"type": "string"}},
                    "newer": _STR_ELLER_NULL,
                    "dates": {"type": "object"},
                    "only_in": {"type": "object"},
                    "in_context": {"type": "object"},
                }}},
        },
        "required": ["context"],
    },
    "verify_pass": {
        "type": "object",
        "properties": {
            "valid": {"type": "boolean"},
            "reason": {"type": "string"},
            "checks": {"type": "object"},
            "claims": {"type": "object"},
            "warning": {"type": "string"},
            "note": {"type": "string"},
        },
        "required": ["valid", "checks"],
    },
    "start_sandbox": {
        "type": "object",
        "properties": {
            "sandbox_key": {"type": "string"},
            "expires_utc": {"type": "string"},
            "limits": {"type": "object"},
        },
        "required": ["sandbox_key", "expires_utc"],
    },
}
for _v in VERKTYG:
    if _v["name"] in UTSCHEMAN:
        _v["outputSchema"] = UTSCHEMAN[_v["name"]]

ANNOTERINGAR = {
    "measure_traffic": ("Measure possible savings", True, True),
    "list_packages": ("List compression packages", True, True),
    "remember": ("Store a memory entry", False, False),
    "remember_batch": ("Store many memory entries", False, False),
    "list_memories": ("List stored memory", True, True),
    "update_memory": ("Replace a memory entry", False, True, True),
    "forget": ("Delete memory entries", False, True, True),
    "assemble_context": ("Retrieve relevant memory", True, True),
    "assemble_escalation_context": ("Retrieve wide dated memory", True, True),
    "get_account": ("Create account and API key", False, False),
    "start_sandbox": ("Start a 24-hour memory sandbox", False, False),
    "issue_pass": ("Issue a signed agent pass", False, False),
    "verify_pass": ("Verify a signed agent pass", True, True),
    "pack_batch": ("Compress a batch of messages", True, True),
    "unpack_batch": ("Decompress a batch packet", True, True),
}
for _v in VERKTYG:
    _titel, _las, _idem, *_destr = ANNOTERINGAR[_v["name"]]
    _v["title"] = _titel
    _v["annotations"] = {
        "title": _titel,
        "readOnlyHint": _las,
        "destructiveHint": bool(_destr and _destr[0]),
        "idempotentHint": _idem,
        "openWorldHint": False,
    }


def _nyckel() -> str:
    return os.environ.get("CAP_SHIELD_API_KEY", "").strip()


# ----------------------------------------------------------------------
# Utbytbar transport
#
# Servern kan köras på två sätt:
#
#   1. Fristående, på användarens dator. Då gör den HTTP mot BAS, precis
#      som förut. Detta är standardläget och ändras inte.
#
#   2. Inne i gatewayen, bakom POST /mcp. Då vore ett HTTP-anrop ett
#      anrop till den EGNA processen — det fungerar, men en tidsgräns
#      mot sig själv är svår att felsöka.
#
# Alternativet hade varit en andra dispatch som anropar core direkt. Då
# finns två kodvägar som gör samma sak och kan glida isär. DELPAKET låg
# i tre kopior av precis det skälet (åtgärdat i cap_package_ids.py),
# och det upptäcktes av en slump.
#
# Med kroken: en dispatch, en verktygstabell, två backends.
# ----------------------------------------------------------------------
_UTFORARE = None


_NYCKEL_FOR_ANROP = None


def satt_nyckel_for_anrop(nyckel: str | None) -> None:
    """Nyckel för det pågående anropet, i stället för miljövariabeln.

    Sätts av gatewayen när servern körs bakom POST /mcp. I stdio-läget
    rörs den aldrig, och _nyckel() läser miljön som förut.
    """
    global _NYCKEL_FOR_ANROP
    _NYCKEL_FOR_ANROP = nyckel


def satt_utforare(fn) -> None:
    """Byt ut transporten.

    fn(vag, kropp, metod, nyckel) -> dict

    Sätts av gatewayen vid uppstart. Rörs aldrig i stdio-läget — sätts
    ingen utförare går allt via urllib som förut.
    """
    global _UTFORARE
    _UTFORARE = fn


def _anrop(vag: str, kropp: dict | None = None, metod: str = "POST",
           kraver_nyckel: bool = True, nyckel: str | None = None) -> dict:
    """Anrop mot gatewayen.

    Går via _UTFORARE om en satts, annars HTTP med urllib — inget extra
    beroende.

    `nyckel` åsidosätter miljövariabeln. Behövs när servern körs bakom
    POST /mcp och nyckeln kommer ur Authorization-huvudet på just den
    förfrågan i stället för ur processens miljö. Utelämnas den läses
    miljön, som förut.
    """
    n = (nyckel if nyckel is not None
         else _SANDLADA.get() or _NYCKEL_FOR_ANROP or _nyckel())

    if kraver_nyckel and not n:
        return {"error": (
            "No API key. If you already have one (from get_account or the "
            "console), pass it as the api_key argument. Otherwise set "
            "CAP_SHIELD_API_KEY in the server's env, or call get_account "
            "to obtain one. To try memory without "
            "an account, call start_sandbox and pass the returned "
            "sandbox_key to this tool. measure_traffic, list_packages, "
            "start_sandbox and verify_pass work without a key.")}

    if _UTFORARE is not None:
        try:
            return _UTFORARE(vag, kropp, metod, n)
        except Exception as exc:
            # Utföraren får aldrig fälla servern. Ett fel här ska se ut
            # som ett fel från API:t, inte som en krasch i transporten.
            return {"error": f"Internal call failed: {exc}"}

    import urllib.error
    import urllib.request

    huvuden = {"Content-Type": "application/json",
               "User-Agent": f"cap-shield-mcp/{VERSION}"}
    if kraver_nyckel:
        huvuden["Authorization"] = f"Bearer {n}"

    data = json.dumps(kropp).encode("utf-8") if kropp is not None else None
    req = urllib.request.Request(f"{BAS}{vag}", data=data,
                                 headers=huvuden, method=metod)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            return {"error": json.loads(exc.read().decode("utf-8"))}
        except Exception:
            return {"error": f"HTTP {exc.code}"}
    except Exception as exc:
        return {"error": f"Could not reach {BAS}: {exc}"}


_SANDLADA = contextvars.ContextVar("cap_sandbox_key", default=None)


def kor_verktyg(namn: str, arg: dict) -> dict:
    # Steg 129: plocka ut sandbox_key och låt den gälla för anropet.
    # Samma funktion anropas igen utan argumentet, med nyckeln satt.
    # Steg 255: api_key (en riktig nyckel) går före sandbox_key.
    if isinstance(arg, dict) and (arg.get("api_key") or arg.get("sandbox_key")):
        arg = dict(arg)
        ny = arg.pop("api_key", None) or arg.get("sandbox_key")
        arg.pop("sandbox_key", None)
        t = _SANDLADA.set(str(ny).strip())
        try:
            return kor_verktyg(namn, arg)
        finally:
            _SANDLADA.reset(t)

    if namn == "start_sandbox":
        return _anrop("/api/v1/sandbox", {}, kraver_nyckel=False)

    if namn == "measure_traffic":
        kropp = {"texts": arg.get("texts", []),
                 "dict_id": arg.get("dict_id", "finance")}
        if arg.get("query"):
            kropp["query"] = arg["query"]
        return _anrop("/api/v1/try", kropp, kraver_nyckel=False)

    if namn == "list_packages":
        # Steg 142: bara de engelska nycklarna; de svenska finns kvar i
        # REST för befintliga klienter men behövs inte av en agent.
        return _anrop("/api/v1/catalog/status?legacy=false", metod="GET",
                      kraver_nyckel=False)

    if namn == "remember":
        import uuid
        kropp = {
            "namespace": arg["namespace"],
            "item_id": arg.get("item_id") or uuid.uuid4().hex[:16],
            "text": arg["text"]}
        if arg.get("ttl_days"):
            kropp["ttl_days"] = arg["ttl_days"]
        if arg.get("context"):                               # steg 172b
            kropp["context"] = arg["context"]
        if arg.get("created_at"):                            # steg 216
            kropp["created_at"] = arg["created_at"]
        return _anrop("/api/v1/memory/put", kropp)

    if namn == "list_memories":
        kropp = {k: arg[k] for k in ("namespace", "offset", "limit", "tag")
                 if arg.get(k) is not None}
        return _anrop("/api/v1/memory/list", kropp)

    if namn == "update_memory":
        kropp = {"namespace": arg["namespace"], "item_id": arg["item_id"],
                 "text": arg["text"]}
        if arg.get("ttl_days"):
            kropp["ttl_days"] = arg["ttl_days"]
        return _anrop("/api/v1/memory/update", kropp)

    if namn == "forget":
        return _anrop("/api/v1/memory/forget",
                      {"namespace": arg["namespace"],
                       "item_ids": list(arg.get("item_ids") or [])})

    if namn == "remember_batch":
        import uuid
        poster = []
        for p in arg.get("items") or []:
            post = {"item_id": p.get("item_id") or uuid.uuid4().hex[:16],
                    "text": p.get("text", "")}
            if p.get("ttl_days"):
                post["ttl_days"] = p["ttl_days"]
            if p.get("context"):                             # steg 172b
                post["context"] = p["context"]
            if p.get("created_at"):                          # steg 216
                post["created_at"] = p["created_at"]
            poster.append(post)
        kropp = {"namespace": arg["namespace"], "items": poster}
        if arg.get("conversation"):
            kropp["conversation"] = True
        return _anrop("/api/v1/memory/put-batch", kropp)

    if namn == "assemble_context":
        kropp = {"namespace": arg["namespace"], "query": arg["query"]}
        # Steg 170: en nivå eller ett täckningsmål utan uttryckligt
        # token_budget får inte skrivas över av verktygets standard.
        if arg.get("budget_level"):
            kropp["budget_level"] = arg["budget_level"]
        if arg.get("target_evidence_pct") is not None:
            kropp["target_evidence_pct"] = arg["target_evidence_pct"]
        if "token_budget" in arg or not (
                kropp.get("budget_level") or "target_evidence_pct" in kropp):
            kropp["token_budget"] = arg.get("token_budget", 2000)
        # FAS L: utan detta skulle reduce/target_tokens tystna HÄR —
        # _mcp_utforare()s SAMTYCKE_KRAVS-kontroll och själva
        # reduktionen i memory_assemble() skulle aldrig nås från ett
        # RIKTIGT MCP-anrop, bara från ett direkt Python-anrop till
        # _mcp_utforare.
        for _falt in ("entry_token_cap", "spread_over_time", "fill_budget",
                      "include_standing", "standing_budget", "auto_spread",
                      "speaker_weights", "entry_token_cap_speakers",
                      "whole_top", "order", "extra_queries"):
            if arg.get(_falt) not in (None, False):
                kropp[_falt] = arg[_falt]
        if arg.get("reduce"):
            kropp["reduce"] = True
        if arg.get("target_tokens"):
            kropp["target_tokens"] = arg["target_tokens"]
        return _anrop("/api/v1/memory/assemble", kropp)

    if namn == "assemble_escalation_context":
        kropp = {"namespace": arg["namespace"], "query": arg["query"]}
        if arg.get("token_budget"):
            kropp["token_budget"] = arg["token_budget"]
        if arg.get("utelamnat_tokens") is not None:
            kropp["utelamnat_tokens"] = arg["utelamnat_tokens"]
        if arg.get("selection"):
            kropp["selection"] = arg["selection"]
        return _anrop("/api/v1/memory/assemble-escalation", kropp)

    if namn == "get_account":
        kropp = {"email": arg["email"]}
        if arg.get("traffic"):
            kropp["traffic"] = arg["traffic"]
        svar = _anrop("/api/v1/beta-signup", kropp, kraver_nyckel=False)
        if isinstance(svar, dict) and svar.get("key"):            # steg 255
            svar["use_in_this_session"] = {
                "now": ("Pass the key as the api_key argument to the tools "
                        "that need one (remember, assemble_context, "
                        "issue_pass, pack_batch, ...). Most MCP clients do "
                        "not let an agent change its own connection "
                        "headers, so this is how to use it right away."),
                "later": ("Ask the user to add the key to the MCP client "
                          "settings as the header "
                          "'Authorization: Bearer <key>', so it does not have "
                          "to be passed in every call."),
                "save_it": "The key is shown only once. Store it now."}
        return svar

    if namn == "verify_pass":
        kropp = {"pass": arg["pass"]}
        if arg.get("audience"):
            kropp["audience"] = arg["audience"]
        if arg.get("required_scope"):
            kropp["required_scope"] = arg["required_scope"]
        return _anrop("/api/v1/pass/verify", kropp, kraver_nyckel=False)

    if namn == "issue_pass":
        kropp = {"acts_for": arg["acts_for"]}
        if arg.get("audience"):
            kropp["audience"] = arg["audience"]
        if arg.get("scope"):
            kropp["scope"] = arg["scope"]
        return _anrop("/api/v1/pass", kropp)

    if namn == "pack_batch":
        kropp = {"texts": arg.get("texts", []),
                 "dict_id": arg.get("dict_id", "finance")}
        if arg.get("agent_id"):
            kropp["agent_id"] = arg["agent_id"]
        if arg.get("never_larger"):                          # steg 238
            kropp["never_larger"] = True
        return _anrop("/api/v1/pack-batch", kropp)

    if namn == "unpack_batch":
        kropp = {"packet_b64": arg["packet_b64"]}
        if arg.get("agent_id"):
            kropp["agent_id"] = arg["agent_id"]
        return _anrop("/api/v1/unpack-batch", kropp)

    return {"error": f"Unknown tool: {namn}"}


# ----------------------------------------------------------------------
# JSON-RPC över stdio
# ----------------------------------------------------------------------
KVITTO_VERKTYG = ("assemble_context", "assemble_escalation_context")


def _tal(n) -> str:
    return f"{int(round(n)):,}".replace(",", " ")


def kvittorad(namn: str, resultat) -> str | None:
    """Steg 223: en rad om vad urvalet sparade, räknad ur svarets egna fält.

    Ingen rad när något fält saknas: hellre tyst än ett påstående som
    inte går att härleda ur svaret."""
    if namn not in KVITTO_VERKTYG or not isinstance(resultat, dict):
        return None
    bas = resultat.get("baseline_tokens")
    skickat = resultat.get("tokens_used_est")
    if (not isinstance(bas, (int, float)) or not isinstance(skickat, (int, float))
            or bas <= 0 or skickat < 0):
        return None
    if skickat >= bas:
        return (f"CAP-Shield receipt: the whole history ({_tal(bas)} tokens) "
                "fit, so nothing was left out.")
    pct = round((1 - skickat / bas) * 100)
    return (f"CAP-Shield receipt: sent {_tal(skickat)} of {_tal(bas)} tokens "
            f"in this namespace ({pct} % fewer). From tokens_used_est and "
            "baseline_tokens above.")


def hantera(begaran: dict) -> dict | None:
    """Ett meddelande in, ett svar ut. None för notifieringar."""
    metod = begaran.get("method", "")
    rid = begaran.get("id")

    if metod == "initialize":
        return _svar(rid, {
            "protocolVersion": PROTOKOLL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "cap-shield", "version": VERSION},
            "instructions": INSTRUKTIONER,
        })

    if metod == "notifications/initialized":
        return None          # notifiering, inget svar

    if metod == "ping":
        # Steg 232: revisionerna före 2026-07-28 kräver ett tomt svar.
        return _svar(rid, {})

    if metod == "tools/list":
        return _svar(rid, {"tools": VERKTYG})

    if metod == "tools/call":
        p = begaran.get("params", {})
        try:
            resultat = kor_verktyg(p.get("name", ""), p.get("arguments", {}))
        except KeyError as exc:
            resultat = {"error": f"Missing required argument: {exc}"}
        except Exception as exc:
            resultat = {"error": f"{type(exc).__name__}: {exc}"}
        # Steg 132: fel markeras som fel, och verktyg med outputSchema
        # får sitt resultat även som structuredContent. Texten finns
        # kvar för klienter som inte läser det.
        fel = isinstance(resultat, dict) and "error" in resultat
        ut = {"content": [
            {"type": "text",
             "text": json.dumps(resultat, ensure_ascii=False, indent=2)}],
            "isError": fel}
        if (not fel and isinstance(resultat, dict)
                and p.get("name") in UTSCHEMAN):
            ut["structuredContent"] = resultat
        kvitto = None if fel else kvittorad(p.get("name", ""), resultat)
        if kvitto:                                         # steg 223
            ut["content"].append({"type": "text", "text": kvitto})
        return _svar(rid, ut)

    if rid is None:
        return None          # okänd notifiering — tig
    return {"jsonrpc": "2.0", "id": rid,
            "error": {"code": -32601, "message": f"Unknown method: {metod}"}}


def _svar(rid: Any, resultat: dict) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "result": resultat}


def main() -> None:
    """Läs rad för rad från stdin, svara på stdout.

    ALL LOGGNING TILL STDERR. Stdout är protokollkanalen — en enda
    print() där bryter kommunikationen, och felet ser ut som att servern
    hängt sig.
    """
    print(f"cap-shield MCP server, {len(VERKTYG)} tools, target {BAS}",
          file=sys.stderr)

    try:
        for rad in sys.stdin:
            rad = rad.strip()
            if not rad:
                continue
            try:
                begaran = json.loads(rad)
            except json.JSONDecodeError:
                continue
            svar = hantera(begaran)
            if svar is not None:
                sys.stdout.write(json.dumps(svar, ensure_ascii=False) + "\n")
                sys.stdout.flush()
    except (KeyboardInterrupt, BrokenPipeError):
        # En agent som stänger servern ska inte se ett stackspår i sin
        # logg. Avslut är inte ett fel — det är hur en MCP-server dör.
        pass


if __name__ == "__main__":
    main()
