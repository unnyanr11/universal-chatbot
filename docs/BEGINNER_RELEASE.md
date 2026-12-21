# Beginner-friendly assistant setup

1. Open Setup guide and personalise the assistant in Settings. Connecting an AI
   provider is optional: source-based answers work without a paid model.
2. In Knowledge, select one or more files (2 MB each), or write business
   information and FAQs directly. Wait for **ready**. Failed sources can be
   retried; invalid files still need to be removed or corrected.
3. Test the assistant in Chat. Use Integrate to apply a starter template,
   review a website page for import, or open a private draft preview.
4. Save and publish the approved draft in Settings, including the permitted
   website hostname when embedding. Enable public guest chat in Integrate and
   save. Publishing is never automatic.
5. Choose Share link, HTML, WordPress, Shopify, Wix/Squarespace or React/Next.js
   in Integrate. Use the share link in a mobile app or email, or the HTML
   loader on supported websites. WordPress has a downloadable plugin.
   Third-party website-builder instructions are a guide, not vendor-specific
   plugins or a guarantee that custom code is available on every plan.
   The HTML loader supports optional data-label, data-color and data-position
   attributes. Verify the installation before giving it to visitors.

## Performance and data boundaries

- Ready source IDs and content hashes from the approved publication manifest
  are filtered in SQL before the bounded 5,000-chunk retrieval limit.
- Keyword search exits on an empty query and counts only query-relevant words.
- Public chat chooses hybrid retrieval automatically if local embeddings are
  configured, with keyword fallback if embeddings or the index are unavailable.
  Explicit semantic/hybrid requests still report errors.
- Private previews search draft knowledge without exposing it to public guests.
- Ingestion polling is sequential, stops once no source is queued, and skips
  requests while the browser tab is hidden. Returning to Knowledge refreshes
  the source list. Resource lookups cancel when their scope changes.
- File uploads remain sequential to bound request concurrency, and failed
  ingestion jobs can be requeued only by authorized writers.
- API provider keys stay server-side. Signed identity, workspace quotas,
  domain restrictions, source approval and publication controls remain in place.

## Remaining work before a broad hosted launch

Model discovery (varies by provider), automatic sitemap crawling and
recrawling, document replacement, managed vector indexes, response
caching with publication-aware invalidation, native mobile SDKs and platform
marketplace apps are not part of this release. Account recovery, CAPTCHA,
production load testing, backups, email delivery and real third-party
installation acceptance require additional implementation or configured
hosting services. Do not advertise these as completed features.

The subsequent [advanced knowledge release](ADVANCED_ROADMAP_PROGRESS.md) adds optional OCR, Excel, sitemap discovery, BM25, embedding reuse and reviewed retrieval testing.
