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

Run python -m platform_api.migrate (schema 21) with the deployment's database credentials before introducing this release. OCR is optional, not enabled by default. Public resources must pass the normal publication and guest access steps. Review AI provider data policies separately.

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

## Visual workflow graph increment

- The same versioned workflow JSON now supports an explicit forward connection for a regular step and distinct match/otherwise destinations for branches. Multiple End steps are allowed, with a mandatory final End. New saves validate reachability, forward-only edges, required settings, and variables defined on every incoming path (including a booking proposal before confirmation). Existing saved versions retain their original implicit next-step semantics; old definitions are not rewritten.
- The Studio workflow editor offers a selectable visual map, drag-to-reorder with edge remapping, keyboard-accessible move buttons, a step palette, named destinations, typed literal or variable values, service/assistant pickers, templates, and saved-version loading. Saving a loaded older version creates a new immutable version, not a mutation. The optional JSON view is read-only. No extra frontend graph dependency; the editor loads on demand.
- New message and set-variable steps operate on bounded scalar values. Messages appear in the run inspector, not in the public chatbot. The execution trace records input, branch decisions/destinations, messages and completion. Strict scalar comparison distinguishes boolean, integer and text. Branch and collection transitions are durable checkpoints. All live bookings still need the existing explicit confirmation.
- Studio workbench endpoints require an owner, administrator or developer, and saved-run details remain scoped to their creator. Existing runtime offload policy continues to block these endpoints for external-only workspaces. The normal workflow list now fetches versions in one batch, and the dashboard uses a compact run history that fetches full data only when selected.
- No schema migration, new model calls, arbitrary scripts, external HTTP calls or central execution. This is a bounded directed workflow editor, not a free-position graph canvas or a chatbot conversation trigger engine. Published widget execution, external connectors, arbitrary triggers and cross-session memory are still future work.

## Published conversation workflow increment

- Settings lets writers associate up to ten case-insensitive, whitespace-normalised exact starting phrases with immutable saved workflow versions from the same project. Duplicate and reserved phrases are rejected, as are graphs with unreachable steps, missing variables, or non-conversational tools. Phrases are versioned with assistant configuration; guest and authenticated chat use the current publication. Private preview uses the saved draft. A new workflow version alone does not change a live trigger. Copying or importing a portable assistant profile strips workflow references.
- Supported chat nodes: ask a text/whole-number/yes-no question, compare, branch, assign a scalar variable, display a message, and end. A visitor can type `/cancel` while a flow is active. A false validation ends the current workflow with an explanation. Invalid typed input repeats the question. Unmatched messages outside an active flow continue to the normal chat pipeline. A matched route skips retrieval, AI inference and embedding calls. Existing guest quota, conversation ownership and tenant/runtime authorization still apply.
- Schema 20 adds a single active-state row per conversation with a cascading conversation FK, pinned workflow version, cursor, bounded scalar variables, revision, and indexed expiry. State and transcript commit together. PostgreSQL locks the conversation and shares a short-lived publication lock; compare-and-swap protects state transitions. Expired states are removed by normal managed-runtime maintenance (30 minutes since last interaction); completion, cancellation, republishing detected on next input and human handoff discard paused state. Transcript retention remains governed by existing conversation deletion/export controls.
- Booking, service, knowledge-search and confirmation nodes remain Studio-only for now; public conversations cannot invoke them through workflow triggers. Existing booking action cards and explicit approvals are unchanged. No arbitrary HTTP, AI-generated intent classification, cross-conversation variables, external side effects or new scheduler. No state is written by external-only control-plane tenants.


## Low-egress intent and retrieval increment

- Optional flexible matching strips only common request wrappers and terminal politeness, uses normalized whole-phrase or owner-entered aliases, and refuses ambiguous or negated nonliteral requests. Exact matches take priority. Up to eight alternative phrases per trigger; existing exact triggers retain their behavior. The test-matching endpoint accepts unsaved examples without executing a workflow; no model or embeddings are involved. Picker responses contain only compatible workflow names, IDs and versions (latest 500).
- Published trigger rules are cached in a bounded per-process LRU of 256 entries, keyed by database engine, assistant, and immutable publication number. Every route reads the current publication stamp, including rollback; preview reads the saved draft only. Database JSON projection avoids downloading the knowledge manifest for routing or widget configuration. No transcript, personal variables, or secrets enter this cache.
- Fully indexed lexical retrieval computes BM25 inside SQL (window document frequency, grouped score, bounded top-20), retaining the existing 5,000-chunk limit and Python legacy fallback while backfill is incomplete. Publication document/hash membership is resolved inside SQL rather than passing the full manifest across the connection twice. A synthetic fixture of 1,000 chunks and 50 matching postings changes the ranking-stage result rows from 1,050 to at most 21 (98% fewer, not measured byte or billing savings). The final passage hydration remains unchanged in size. Score rounding at exact numerical ties can differ across database engines.
- Semantic retrieval transfers only vector IDs and vectors for the bounded candidate scan, then fetches text/title/page only for the best 20. This does not remove the vector scan; lexical-only configuration has the lowest retrieval egress. Source binaries already use deferred loading. No extension, model service, new database table, scheduled job, or central workload was added.
- Existing customer-owned runtime boundaries remain. For a portal that must never execute even owner workloads, set PLATFORM_MODE=control-plane in the API and worker after confirming existing managed assistants can move to customer runtimes. This release does not change live hosting settings or claim zero egress: account metadata, authentication, explicit legacy downloads and runtime maintenance still require database requests.

## Conditional configuration and source progress increment

- Knowledge Studio polls only in-flight source IDs (up to 100), selecting just the source ID and status. Routine polling backs off from 4 to 8 to 16 seconds, avoids requests from hidden tabs, cancels obsolete requests and stops when no work remains. Terminal changes or missing sources trigger a full metadata refresh. A library with 100 sources and one pending item returns one status row instead of 100 full source rows per routine poll; this is a 99% row-count reduction, not a measured billing saving. Initial library loads and explicit view refreshes still fetch metadata.
- Authenticated configuration reads use a revision/publication ETag. On a match the API checks normal authorization and reads only the version stamp, returning HTTP 304 with an empty body. The JavaScript SDK keeps up to 16 configuration snapshots in memory, scoped to the client token, and revalidates before using them. Other endpoints and shared HTTP caches remain outside this cache (Cache-Control: no-store).
- Public widget guest session creation optionally accepts an appearance version tag. The service checks the current publication and integration state, omits the unchanged configuration, and still issues a new guest token and fresh integration flags. The browser stores at most one public appearance record in sessionStorage, not tokens, identities, drafts or chat history; disabled storage falls back to normal requests. Existing callers that do not opt in retain the original response shape. Deploy the updated widget and API together.
- No schema migration, shared cache infrastructure, extra scheduled tasks or AI processing. Runtime offload remains unchanged. Authentication, session creation and usage limits still use the database. Real production byte totals and billing have not been measured.

## Optional PostgreSQL-side semantic ranking

- Set `SEMANTIC_SQL_RANK=1` on a PostgreSQL customer runtime API to compute exact cosine ranking over the existing 5,000 eligible embedding cap inside the database, returning up to 20 IDs and scores. The query uses JSON array expansion with ordinality and a bound query vector. Passage hydration still applies the same publication/tenant checks. SQLite and default configurations keep the Python path. No extension, schema migration, model call or central workload is added.
- This is an experimental exact scan, not an approximate nearest-neighbour index. JSON expansion increases database CPU and memory work; measure query latency and resource use on representative customer data before enabling. At the cap, ranking returns at most 20 compact rows instead of 5,000 full embeddings, not counting passage hydration. Actual egress or cost savings have not been measured.
- Generation budget and token-rate writes use SQL RETURNING rather than driver-dependent row counts; conditional admission, revision checks and atomic transaction boundaries are unchanged.

## Optional customer-runtime HNSW indexing

- Install pgvector on the customer's own PostgreSQL server and enable the extension in that runtime database (not the shared control plane). Use the runtime operator's credentials and run `python -m platform_api.vector_index --dimensions 384 --confirm-customer-runtime`, substituting the embedding model's actual dimension. The operator command refuses control-plane mode and non-PostgreSQL databases. It builds a dimension-specific concurrent expression index over existing JSON vectors; mixed dimensions are guarded by CASE and no second embedding table or re-embedding is required. Only explicit operator execution performs DDL. If a concurrent build fails and leaves an invalid index, inspect it and drop the invalid index before rerunning. The operator can repeat the command for a different dimension.
- Set `SEMANTIC_HNSW=1` on the runtime API (also supported by Compose). Use a pgvector-enabled database image for new customer runtimes, or follow the database administrator's extension installation procedure for existing data. Never replace an existing database image or enable the extension on the shared platform automatically.
- The API checks the extension and valid index in the active database, performs approximate cosine ranking with bounded candidate output, then hydrates scoped passages. The same assistant, embedding model, publication/draft and ready-source filters apply. The index spans matching dimensions in the customer database; filtering can reduce recall, especially across many assistants. Fewer than 20 positive eligible results, absent indexes or query errors revert to bounded exact PostgreSQL ranking rather than transferring vectors. A full 20 results does not guarantee exact recall. HNSW uses additional index storage/CPU on ingestion, and the approximate path can consider more than the previous 5,000-row exact cap. Benchmark latency and recall on representative customer data before enabling.
- No schema migration, model requests, shared infrastructure or live database configuration changes. The optional index is maintained by PostgreSQL as embeddings are written or deleted; old text vectors and SQLite remain supported. Actual latency/egress savings and production recall remain unmeasured.

## Incremental knowledge indexing

- Existing SHA-256 source checks avoid a new job for identical uploads and unchanged edits. Changed sources retain normal bounded extraction and immutable revision approval. Exact passage text (not approximate similarity) is matched against ready sources from the same assistant, including its retained revisions. Embeddings additionally require the same configured model; keyword metadata requires the current tokenizer version. A model identifier must continue to refer to the same embedding weights for reuse to remain valid.
- Batched lookup sends at most 64 distinct passage texts per SQL query and returns a single source chunk ID per match, never vector bytes or postings. The former arbitrary 512-row embedding lookup cap is removed; many copies of a passage cannot crowd out other matches.
- New chunks have independent citation IDs. Reused vector values, keyword lengths and term frequencies are copied with INSERT SELECT inside the customer database; only missing embeddings are requested in batches of up to 16, and unmatched passages are tokenized. The worker preserves its existing 64-chunk semantic ingestion limit and checks lease ownership before further model calls. Source deletion during processing cannot leave an incorrectly advertised partial semantic index: the new source remains lexical-ready with a warning. PostgreSQL shared chunk locks protect lexical copies from concurrent backfill or deletion; no database lock spans inference.
- No schema migration, central storage, background reindexing, or shared model service. Extraction still reads the new file and changes in passage boundaries can reduce reuse; this is exact incremental artifact reuse, not a byte-level patch extractor or permanent deduplicated storage. Existing vectors and postings are stored independently for each source, preserving deletion and publication semantics. The tests demonstrate a two-passage revision with one embedding and one tokenization instead of two, and no cached-vector transfer; actual production egress and latency have not been measured.

## Optional shared embedding storage (schema 21)

- Additive migration creates `embedding_payloads` and a nullable indexed foreign key on `embeddings`. No legacy vectors are rewritten, no extensions installed and no large backfill is scheduled. Back up and migrate before deploying this release. Shared writes are disabled by default; set `EMBEDDING_DEDUP=1` on a customer-owned runtime's API and worker after migrating. The control plane does not perform ingestion.
- The payload identity hashes the assistant ID, exact passage text and embedding model. This matches the existing reuse semantics (keep the model identifier bound to the same weights). Each chunk/model keeps its own embedding row and citation ID, referencing one stored vector and using an empty JSON array in the legacy inline column. First reuse of a legacy vector copies it into the payload table inside SQL. No cross-assistant reuse; existing inline rows remain unchanged, including older duplicates. Turning off shared writes keeps both formats readable and can copy a pooled vector into a new inline record.
- PostgreSQL and SQLite exact retrieval resolve both storage formats using scoped joins. PostgreSQL uses SQL ranking automatically when deduplication is enabled; keep SEMANTIC_SQL_RANK on when disabling shared writes if minimizing transfer is important. The explicit HNSW build command now creates both legacy and payload indexes for the requested dimension; existing indexes remain valid. If either eligible storage group underfills or lacks an index, bounded exact SQL ranking is used rather than silently excluding it. HNSW recall and resource use remain workload-dependent.
- Source deletion and shared ingestion serialize ownership changes per assistant in a short transaction, without holding a database lock over extraction or provider calls. Deleting one source retains any payload that another source still references; the last deletion removes the orphan. No shared-cache retention or background cleanup job. A source disappearing during ingestion preserves lexical-only fallback. Operators should use the normal delete API, not manually delete embedding rows from SQL.
- Three occurrences of the same passage in three deduplicated sources now require three small reference rows but only one stored vector payload, compared with three inline vector values. Unique passages add reference/table overhead; actual disk, WAL, egress and latency savings depend on repetition and remain unmeasured. This is prospective deduplication, not compression or automatic historical compaction.

### Query embedding reuse and semantic-only cost reduction

- Optional `QUERY_EMBED_CACHE=1` enables a process-local, assistant/model/server-scoped exact
  embedding cache on the runtime. Two-minute TTL, 512 entries, 4 MiB vector budget; no raw
  queries, retrieval results, database writes, shared cache services or control-plane allocation.
- Semantic-only search and chat skip lexical scoring, while hybrid/automatic modes preserve
  ranking and fallback. Every hit still performs fresh publication-scoped retrieval, so deletion
  and publication changes cannot be bypassed by cached vectors.
- Default off for retention-sensitive installations; actual model-call and egress savings depend
  on repetition and runtime configuration. No schema change.

### Local load admission

- Optional `RUNTIME_RESOURCE_GUARD=1` samples available memory and cgroup v2 CPU pressure
  locally every five seconds. Busy worker loops defer indexing, website checks and lexical
  backfill, preserving queued attempts while keeping periodic maintenance and webhook delivery.
- Local generation and semantic retrieval respect pressure; automatic lexical fallback remains.
  API query embedding misses additionally share the existing per-process generation semaphore
  even when the guard is disabled. Admission and total model-call deadlines are bounded.
- Doctor reports observed pressure locally; no new table, external telemetry, extra DB calls or
  central data transfer. This is advisory admission, not a GPU monitor or cross-container quota.

### Visual runtime health

- Lazy-loaded, manager-only dashboard provides explicit snapshot refresh, local resource pressure,
  scoped active knowledge counts, indexing warnings, AI connection checks and optimization settings.
- One grouped SQL aggregate per snapshot (no document content); hosted public tenants cannot read
  system resources, including in legacy managed mode. No provider request in the snapshot, no
  polling, external telemetry, history writes or migration.
- The AI check distinguishes configured cloud metadata from locally available models. Worker
  status reflects job leases, not a heartbeat; no GPU, remote resource or latency measurement.

### Guided setup and troubleshooting

- Runtime managers receive actionable resource, indexing, AI, budget and public installation
  checks, with navigation to the relevant Studio screens. Resource and indexing checks reuse
  the already loaded snapshot. Three existing read-only endpoints are requested only on manual
  run; partial failures are independent, and switching assistants cancels pending checks.
- Cloud metadata, source-only mode, intentionally paused limits and private drafts are not
  mistaken for verified public deployment. No write, paid generation, automatic fix or polling.
- Existing installation diagnostics aggregate active source status and issue count in SQL and
  return only the 20 newest issue titles/messages, not every document model.

### Browser-only workflow draft preview

- Three additional built-in starting templates: permission before collecting a request,
  support request triage, and conversational feedback. All use bounded conversational nodes
  and are editable drafts; none automatically creates tickets, sends notifications, activates
  triggers or publishes. Feedback is conversation text, not the separate rating counter.
- The builder's variable picker now offers only variables guaranteed on every incoming path.
  Local checks also identify missing final End, invalid step connections and oversized/unsafe
  scalar values. Existing server validation remains authoritative on save.
- Preview conversational draft paths using typed example inputs, before saving a version.
  Shows actual matched/otherwise destinations, visited steps, messages, waiting inputs and
  failed validation. No API request, model call, workflow history write or database migration.
  Inputs and results live in component memory and are invalidated by draft edits.
- The preview is intentionally not the public chat transport: no trigger matching,
  live publication, provider calls, response-length limits or external tools are simulated.
  Booking and knowledge/service lookup nodes require the existing saved dry run.

### Customer-owned REST connectors (read-only)

- Operator-approved project-scoped catalog with fixed HTTPS destinations and optional
  environment-owned bearer credentials. No central storage, migration or polling.
- Studio connection test and workflow lookup with scalar result projection and conditional
  branching. Only explicit live Studio execution can make requests; dry runs stop, and
  public workflow choices exclude external lookup graphs.
- Reuses DNS-pinned public HTTPS transport, disables redirects, caps responses at 64 KiB,
  limits concurrency to two per API process and releases the database connection before
  network I/O. Owners should select non-sensitive fields, since live runs store variables
  in customer-owned history.
- First release intentionally does not support arbitrary URL entry, public-chat execution,
  write requests, dynamic URL parameters or OAuth.

### Visual integration marketplace

- Six local setup recipes for spreadsheet, CRM, commerce, calendar, customer support,
  and custom HTTPS JSON endpoints, with a visual connection configuration wizard.
- Connection ID collision check against the approved project catalog, fixed URL validation,
  credential-slot selection, synthetic response shape checker and JSON entry export.
- No secret entry, configuration write, external request, polling, migration, or central
  infrastructure usage beyond the existing approved-connection list. The downloaded
  entry must be appended and approved by the customer runtime operator.
- Recipes describe compatible customer-hosted bridges; native platform OAuth, direct
  third-party connectors, write operations and public-chat REST execution are not implemented.

### Native Google Sheets adapter

- Direct one-cell Sheets API reads using customer-owned service account authorization,
  with a visual URL/ID, tab, cell and credential-slot configuration recipe.
- Uses Google's official authentication library and fixed, DNS-pinned HTTPS endpoints,
  the read-only scope, and a bounded per-process short-lived token cache. Cell responses
  are not cached, credentials never enter Studio, and tests/dry runs never silently
  use mocked provider data in production.
- Reuses the project catalog, two-request concurrency gate and explicit live Studio
  workflow path. No database migration or change in central request execution.
- Service account setup and spreadsheet Viewer sharing require the customer operator;
  no interactive user OAuth, ADC/workload identity, whole-sheet reads, public-chat triggers
  or write operations.

### Native calendar and commerce adapters

- Native Google Calendar free/busy boolean for a fixed approved calendar and
  bounded rolling window (5–1,440 minutes), using the restricted free/busy scope.
- Native WooCommerce public product stock boolean using the Store API and field
  projection, no credentials or checkout access. Protected/missing or mismatched
  products fail closed.
- Browser-only configuration recipes, dedicated calendar credential slots, fixed
  destinations, scope-separated Google token cache, bounded payloads, no retries,
  and existing project/concurrency restrictions. No database schema changes.
- No event details, booking creation, public-chat actions, purchases, orders,
  inventory mutations, or native Shopify integration.

### Opt-in native public reads

- Native connectors may explicitly opt in with a UTC-day lookup allowance and
  bounded TTL; generic REST, central/control-plane and legacy hosted public accounts
  remain blocked. Only boolean/safe-integer results are accepted for visitors.
- Exact-phrase pinned single-turn workflows must start with the one approved
  lookup, then use local deterministic nodes with no collection or other tools.
  Approval is checked at save, publish, picker and runtime.
- Shared customer-side durable conditional budget reservation using existing
  IntegrationCounter, process-local bounded cache/miss deduplication, and off-loop
  provider I/O outside database transactions. Rechecks authorization, publication
  and handoff after network I/O; failures return a generic unavailable reply.
- Visual opt-in configuration, limits, cache duration and approved-workflow picker
  labels. Browser setup, matching tests and dry runs remain network-free.
