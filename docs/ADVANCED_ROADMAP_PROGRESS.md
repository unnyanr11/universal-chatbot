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

Run python -m platform_api.migrate (schema 11) with the deployment's database credentials before introducing this release. OCR is optional, not enabled by default. Public resources must pass the normal publication and guest access steps. Review AI provider data policies separately.

## Remaining roadmap

- Actual semantic/pgvector indexing, PostgreSQL FTS, reranking and broader multilingual/hallucination evaluation; no benchmark speedup is claimed.
- Scheduled crawling/recrawl, document revisions/replacement, richer metadata and source synchronisation, authorised cloud connectors.
- Fully persisted unsaved drafts, generated templates, model discovery/routing, cost budgets, governed automatic improvement proposals.
- Free-form graph editor, new workflow nodes, approved external API and OAuth connectors; the current visual map reorders the existing forward sequence.
- Native SDK distribution, vendor marketplace apps, messaging/voice integrations, realtime inbox, external calendars/CRM, notifications.
- Production security, account recovery/MFA, backups with restore drills, monitored hosting and real external-service acceptance. These require implementation/testing/configuration, not merely interface labels.
