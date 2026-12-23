# Architecture Decision Records

One file per decision. Each records the options that were on the table, what was chosen,
why, and what it costs us. When a decision changes, write a new ADR that supersedes the
old one instead of editing history. (This is the same idea the memory system itself uses
for facts.)

Each ADR ends with an **"In an interview"** line: the one-breath answer to "why did you do
it this way?"

| # | Decision | Status |
|---|---|---|
| [0001](0001-postgres-single-store.md) | Postgres + pgvector as the only datastore | Accepted |
| [0002](0002-lexical-search-portable.md) | Native `tsvector` for lexical search, BM25 opt-in | Accepted |
| [0003](0003-facts-as-keys-turns-as-values.md) | Index extracted facts, return the source turns | Accepted |
| [0004](0004-bitemporal-facts-and-hard-forget.md) | Keep history with `valid_to`, plus a real hard delete | Accepted |
| [0005](0005-rrf-fusion.md) | RRF (k=60) first, convex fusion as an experiment | Accepted |
| [0006](0006-embeddings-fastembed.md) | `bge-small-en-v1.5` through fastembed (ONNX) | Accepted |
| [0007](0007-provider-agnostic-llm.md) | Provider-agnostic LLM layer, cheap model for extraction | Accepted |
| [0008](0008-experimentation.md) | Offline paired evaluation first, in-house online A/B | Accepted |
| [0009](0009-deploy-cloud-run-neon.md) | Cloud Run + Neon for the public deployment | Accepted |
| [0010](0010-plain-sql-migrations.md) | Plain SQL migrations, no ORM | Accepted |
| [0011](0011-keyword-query-and-then-or.md) | Keyword query: all words first, any word as a fallback | Accepted |
| [0012](0012-haiku-for-every-role-for-now.md) | Haiku for every LLM role during development | Accepted |
| [0013](0013-labels-not-text-and-guarded-targets.md) | Reconcile LLM returns a label + target, code guards the target | Accepted |
| [0014](0014-one-service-two-interfaces.md) | One service, two thin interfaces; forget by id; fixed user over MCP | Accepted |
| [0015](0015-eval-harness-choices.md) | LongMemEval harness: official prompts, cached calls, fair comparison rules | Accepted |
| [0016](0016-use-based-importance-and-archiving.md) | Importance comes from use; rerank by importance and recency; forgetting archives, never deletes | Accepted |
| [0017](0017-locomo-as-a-second-benchmark.md) | LoCoMo as a second benchmark, converted into the LongMemEval shape | Accepted |
| [0018](0018-telemetry-load-test-and-retrieval-only-search.md) | OpenTelemetry without content; load test separates the LLM from retrieval | Accepted |
| [0019](0019-sqlite-local-mode.md) | SQLite is the local default (FTS5 BM25, exact numpy vectors); Postgres stays for servers | Accepted |
| [0020](0020-background-saving-and-leases.md) | Saving returns at once; a worker processes turns under a per-user lease | Accepted |
| [0021](0021-scopes-episodes-profiles.md) | Facts have a scope; sessions get summaries; scopes get profiles | Accepted |
| [0022](0022-claude-code-plugin.md) | Claude Code: a plugin with three hooks and a detached worker, plus the MCP server | Accepted |
| [0023](0023-product-side.md) | Products: tenant keys, a client-only install, bulk import | Accepted |
| [0024](0024-scope-safe-reconcile-and-backoff.md) | Project facts never close user-wide ones; failed turns wait before a retry | Accepted |
| [0025](0025-search-turns-and-pack-excerpts.md) | Recall searches the original turns too, and packs excerpts of long ones | Accepted |
