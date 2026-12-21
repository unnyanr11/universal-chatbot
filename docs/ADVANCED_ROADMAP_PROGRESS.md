# Advanced knowledge and automation increment

This release extends the existing no-code builder; it does not complete the full long-term platform roadmap.

## Implemented

- Excel XLSX ingestion: reads worksheet names and cell values (including cached results), without calculating formulas or fetching references. Archive, XML, sheet, row, upload and extracted-text limits apply.
- Optional English OCR for PNG/JPEG and up to three image-only PDF pages. Native deployments need Tesseract with English language data and Poppler. Set OCR_ENABLED=1 on API and worker. For Compose use OCR_ENABLED=1 docker compose up --build; the optional build flag installs the binaries. For the separate worker image pass --build-arg ENABLE_OCR=1 and set the matching runtime environment variable. Without OCR, image uploads are rejected with an understandable error. Scanned PDFs should be split into short files; complex scans can exceed the worker budget.
- Sitemap discovery: up to 50 same-host HTTPS URLs or nested sitemap links are listed for manual selection and existing text-review approval. No recursive crawling or automatic public publication.
- Structured FAQ entry via the existing bounded ingestion queue.
- Improved paragraph packing, long passage overlap, BM25 length-normalised ranking within the existing scoped 5,000-chunk cap and exact same-assistant/model embedding reuse for unchanged chunks. Existing sources stay intact; they are not automatically reindexed.
- Schema 11: three query indexes for document filtering, chunk ordering and job claims; answer ratings with cascading deletion.
- Draft retrieval evaluation: up to 20 user-provided question/expected-phrase checks, with explicit results and source names. This is literal retrieval coverage, not factual answer accuracy or AI training.
- Helpful/not-helpful rating on persisted public chat responses. Only ratings are aggregated for the workspace; no conversation text is exposed in knowledge health. Preview ratings are disabled; only the conversation owner can rate an answer.
- Configuration duplication into a new private assistant in the same project. The copy does not carry knowledge, connector credentials, embedding allowlists or public access.
- Session-scoped builder step persistence and visual workflow reorder map. Reorder preserves the referenced forward branch targets or refuses invalid moves; runtime still uses existing validated bounded workflows.
- Existing versioned publication, explicit approval and workspace permission boundaries remain.

## Deployment

Run python -m platform_api.migrate (schema 16) with the deployment's database credentials before introducing this release. OCR is optional, not enabled by default. Public resources must pass the normal publication and guest access steps. Review AI provider data policies separately.

## Second increment: indexed retrieval, website revision monitoring and answer routing

- Schema 12 adds a portable relational inverted keyword index (term postings and per-chunk length), website watches and archived-source markers. Retrieval still scopes the corpus before scoring. It loads complete passage text only for competitive candidates; old, not-yet-indexed chunks use the bounded BM25 fallback. Ingestion builds the postings transactionally, and the idle worker indexes existing ready chunks in batches of 32. Terms longer than 128 characters are excluded to keep index keys bounded. Both paths retain the 5,000 visible chunk cap.
- Hybrid retrieval considers up to 20 lexical candidates and 20 semantic candidates before reciprocal rank fusion. Near-duplicate/overlapping evidence is suppressed before selecting four passages. Semantic vectors still use the existing bounded relational JSON scan, not pgvector or ANN; there is no cross-encoder reranker.
- Opt-in daily or weekly monitoring for reviewed website imports. The worker uses the original same-host public HTTPS fetch policy. A changed page produces a review with current and detected text; approval queues a new immutable revision. Successful indexing retires the old source from drafts, but the live manifest remains unchanged until explicitly republished. Failed indexing leaves the original in use. Dismissed identical changes are not repeatedly presented. Legacy website imports can attach a watch by reviewing an unchanged URL again. Retained versions consume the existing source allowance; removing a source still redacts dependent historical answers. A running worker is required.
- Automatic answer mode avoids model calls for exact, complete single-chunk structured FAQs when found in the evidence, uses the configured model for other supported questions, and falls back to sourced excerpts if inference is unavailable, times out, or returns invalid citation numbers. This mode returns a validated final result; explicit AI mode retains token streaming and explicit failure behavior. No automatic switching to other service accounts or providers is performed.
- Synthetic SQLite benchmark: 1,000 chunks, median of seven warm runs with identical result lists; one local measurement was 167.08 ms unindexed versus 26.53 ms indexed (6.30×). Run `PYTHONPATH=services/api python scripts/benchmark_lexical.py` to repeat. This is a selective-query microbenchmark, not a production or PostgreSQL latency guarantee; index storage/write overhead and workload selectivity affect results.

## Third increment: user-owned execution

Public workspaces now default to external runtimes. The shared application retains workspace/account metadata and an unverified user-supplied server address, but denies public workload operations and guest sessions. Queued work for public tenants is not claimed by the worker. Existing sources remain available for explicit administrative download/removal. Users install the full Studio on their own servers and publish from that origin; the shared platform neither proxies nor forwards credentials. See [USER_OWNED_RUNTIME.md](USER_OWNED_RUNTIME.md).

## Fourth increment: guided deployment and portable assistant profiles

- Public portal generates safe, copyable setup commands for local or public server installations, selected operating system, source-only/local/cloud AI, and optional local embeddings. No passwords, API keys or hosting provisioning are handled by the portal.
- Portable profiles export only validated appearance/behavior settings from a saved assistant. Import on a runtime creates a new private draft with no allowed website domains, keys, document contents, published version or conversation data.
- Optional `PLATFORM_MODE=control-plane` makes all workspaces external-only, prevents model initialization and starter document creation on fresh bootstrap, and limits the worker to once-per-minute expiry maintenance rather than polling heavy queues. Default runtime behavior remains unchanged for trusted workspaces. Set the same value on the API and worker.
- Installer persists model-free and lexical-only choices across reruns, does not start Ollama unless local generation or embedding models are configured, and preserves existing model storage when stopping it. Docker end-to-end execution requires a real Docker host.

## Fifth increment: runtime AI request budgets

- Schema 14 adds one constant-size usage row per assistant, created lazily by its runtime. The default is 1,000 generation attempts per UTC day; owners/admins can set 0 (pause) through 100,000 from AI settings. Read-only dashboard shows current use, remaining attempts, lifetime attempts and next reset. Changing the limit does not reset usage.
- Admission uses one atomic database upsert, committed before calling a model, shared across API processes and between normal generation, streaming and provider tests. Failed, cancelled and interrupted generation attempts are counted conservatively. Source passages and exact FAQ replies are not counted; automatic mode falls back to relevant passages when the limit is reached. Explicit AI requests report a limit error. Counters roll over lazily at midnight UTC, with no scheduled jobs or per-request logs.
- This is an attempt cap, not token metering or a hard monetary budget. Embeddings, indexing, privileged deployment diagnostics and other applications using the same provider key are outside it. Provider-side spending caps are still recommended.
- The central control plane and external-only workspaces cannot access these workload endpoints or spend from these counters. The schema upgrade creates the table but no usage records for those workspaces.

## Sixth increment: safe answer reuse

- Published assistants can reuse recent automatic-mode AI answers for the same user and exact prompt, identical ordered evidence, publication version and operational provider configuration. Only first-turn questions without stored preferences qualify; private previews, draft-only assistants, explicit AI streaming, actions, source-only and FAQ responses bypass it.
- The runtime uses a thread-safe, process-local 1,024-entry LRU index with a ten-minute non-sliding TTL. Keys are keyed hashes; values are message IDs, not prompts, credentials or answer text. The original saved message remains the source of truth. Each hit checks ownership, citation IDs, negative feedback and the current session/source/publication state, so erasing that original answer, redacting a source or republishing prevents reuse. No additional database tables, cache service or scheduled task are needed.
- Cache hits skip generation admission and provider requests. They still perform retrieval and normal conversation persistence and remain subject to widget message limits. The owner can disable reuse in assistant settings and publish the change. The default is enabled for published versions, including older versions that lack the field.
- This is conservative exact-match reuse, not semantic similarity caching, cross-visitor sharing, factual entailment validation or distributed request coalescing. Workers and restarts do not share caches; deployment diagnostics and embeddings are unaffected.

## Seventh increment: owner-configured model failover

- Schema 15 adds an optional single backup provider record per assistant. Owners/admins can connect, test, edit and disconnect it from the AI settings. It uses the existing endpoint allowlist, explicit cloud disclosure consent and independently encrypted credentials bound to the assistant and backup slot. It never inherits the primary or deployment key. External-only workspaces and the central control plane cannot use these routes.
- Automatic mode attempts the primary first. Only an eligible availability, rate-limit, timeout, unconfigured or generic local inference failure triggers a single backup attempt. Authentication failures, invalid provider output, request rejection and exhausted budgets do not trigger fallback. Explicit AI mode/streaming, diagnostics, FAQs, cached answers, and source-only replies do not route to a backup. Saving the connection enables failover immediately; disconnecting disables it.
- With a backup configured, the primary inference deadline is 35 seconds within the existing 65-second combined deadline. Each admitted attempt and standalone connection test counts against the same runtime daily quota; both providers may charge even if one times out. There are no parallel speculative requests or provider retries. The backup is resolved only after a qualifying failure, with fresh session, membership, workspace policy, source visibility, conversation, support handoff and configuration checks.
- Backup responses use the same citation validation and source access checks as primary responses and are not inserted into the primary answer cache. If neither model can answer, automatic mode uses approved source passages (or a retry notice when access/knowledge changed). This is bounded failover, not automatic model benchmarking, prompt-complexity classification, price-aware routing or a monetary budget.

## Eighth increment: token telemetry and owner-entered cost estimates

- Schema 16 adds up to two constant-size aggregate rows per assistant (primary and backup). The runtime records provider-reported input/output tokens, reported and unreported admitted attempts, priced attempts and flat-rate cost estimates for the UTC day and lifetime. No prompt, response, credential or request log is stored by the meter. Existing admission limits remain authoritative; a cache hit or source/FAQ answer makes no generation attempt. A missing report is unknown, not zero tokens.
- OpenAI-compatible JSON responses use prompt/completion totals when provided. OpenAI streaming explicitly requests the final usage frame; other compatible providers are parsed when they voluntarily report usage. Claude cumulative streaming usage is collected from message events, including cache read/creation input tokens in the input total. Ollama uses generation count fields. Malformed or incomplete reports are not guessed. Both failover attempts, standalone provider tests and interrupted generation are tracked separately; interruption may prevent a report.
- Owners enter both standard flat input/output USD rates per million tokens (0–1000, up to three decimal places) on the runtime dashboard. Rates are model/endpoint-bound and applied at recording time, using integer nano-USD arithmetic; changing the model deactivates mismatched rates. Historical estimates are not repriced. Explicit zero rates differ from missing rates.
- The estimate is partial, not a provider invoice, currency budget or hard spending cap. Cache-token pricing tiers, discounts, other fees, embeddings, deployment diagnostics, readiness probes and pre-upgrade traffic are outside this estimate. Unreported attempts, runtime crashes and telemetry storage failures may leave coverage gaps. No provider billing API, price scraper, extra background job or central workload is introduced.

## Remaining roadmap

- Actual semantic/pgvector or ANN indexing, database-native PostgreSQL FTS, cross-encoder reranking and broader multilingual/hallucination evaluation. The portable keyword index is implemented; PostgreSQL production benchmarking remains.
- Recursive scheduled crawling, bulk document replacement, richer metadata, content diff filtering and authorised cloud connectors. Reviewed website revisions and per-page schedules are implemented.
- Fully persisted unsaved drafts, generated templates, model discovery, quality/price-aware routing, provider billing reconciliation and token/monetary hard budgets, governed automatic improvement proposals.
- Free-form graph editor, new workflow nodes, approved external API and OAuth connectors; the current visual map reorders the existing forward sequence.
- Native SDK distribution, vendor marketplace apps, messaging/voice integrations, realtime inbox, external calendars/CRM, notifications.
- Production security, account recovery/MFA, backups with restore drills, monitored hosting and real external-service acceptance. These require implementation/testing/configuration, not merely interface labels.
