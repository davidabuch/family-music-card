# Family Music Search 2.0

Tracked by #122. Follow the canonical GitHub + HA Autonomous Engineering Workflow v3.2.

## Boundary
Standalone PWA -> Family Music HTTP backend -> authenticated MA music/search.
Preserve account-specific provider selection, original playback URI, favorite ownership,
Sonos transport and existing HA card. No separate provider credentials.

## Foundation (this commissioning branch)
Explicit engine=2 request; omission uses the unchanged legacy API, including artwork
lookups. Visible classic-search toggle. All-results view with high-confidence Top
Result and category previews; artist drill-down compares normalized aliases.
Deterministic ranking uses Unicode/article/punctuation normalization, artist intent,
combined title/artist tokens, conservative fuzzy ordering of retrieved candidates.
Original query is always sent first. At most one fallback on weak results. Retain
original results on recoverable fallback error; do not report unavailable as empty.
Deduplicate only identical URIs. Do not conflate different recordings or providers.

## Later stages (not implemented)
Evaluate provider-specific retrieval, progressive results and autocomplete against
actual 2.10.15 capabilities and rate limits. Add bounded search concurrency, profile-
scoped caches, cancellation and measured latency before enabling typeahead. Develop
identity fusion using reliable recording/edition identifiers; preserve each provider
mapping and explicit account selection. Distinguish known unavailable, unknown and
temporary failures. Add profile-specific personalization only after exact relevance
passes, then exploratory natural-language discovery. No automatic favorite deletion.
