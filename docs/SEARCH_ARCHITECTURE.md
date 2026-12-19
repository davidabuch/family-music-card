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

## MA 2.10.15 compatibility
MA's global search already runs providers concurrently and caches provider responses.
It computes library matches even if library is not requested, then suppresses mapped
provider duplicates. V2 explicitly includes library. Everyone/All keeps library URIs;
scoped catalog matches retain eligible native instance/item identities. Do not infer
personal playlist or favorite ownership from merged mappings. MA selects one instance
per streaming domain before applying an explicit instance filter; personal catalog
completeness is not guaranteed. No silent account substitution. Playback authority
remains with MA; a catalog URI is not a guarantee of stream availability.

## Recording consolidation
Only tracks with a single valid ISRC and compatible version, credited artists,
title, duration (within two seconds for every grouped source) and explicitness
are consolidated. Albums require a single shared barcode and compatible metadata.
Missing or conflicting identifiers/edition fields remain separate. Each original
URI remains selectable; no new playback authority or automatic retry. Grouping
occurs before result limits. Search version labels distinguish editions.

MA Apple Music omits contentRating for some recordings. For otherwise matching
identities, unknown rating may group with non-explicit only when no known explicit
copy exists in the candidate set. The source rating is never inferred or rewritten.
Known explicit, non-explicit and unknown remain separate in a conflicting set.

## Latency foundation
Process-local exact-query cache: 30 seconds, 64 entries, 8 MiB serialized.
Keys include profile, provider and limit. No persistent query history, no
cross-profile reuse, no empty or explicitly partial cache entries. MA may omit
provider failures. Two HTTP searches maximum enter the shared six-slot pool.
Identical V2 searches share a pending result. Browser cancellation prevents
obsolete rendering, not guaranteed upstream cancellation. Metadata separates
origin and MA timings. Typeahead remains gated on further work.

## Progressive search
A 350 ms debounce after three characters invokes a single library-only query
(limit 8 per kind). It is a preview, not the full streaming catalog. Full
search remains explicit (button, Enter, voice or artist selection), runs in
parallel with a preview, and replaces it on success. Failure retains labeled
library matches. Both paths honor request identity and cancellation. Preview
and full cache keys are separate; library scope cannot expose another user's
personal playlist. Provider URI inputs skip preview. No per-keystroke remote
catalog requests. This is local-library typeahead, not global autocomplete.

## Candidate-backed correction
A one-token, one-edit match (including adjacent transposition) can suggest a
corroborated artist or unambiguous combined artist/title from retrieved items.
Artist evidence uses distinct credited tracks/albums, requiring at least two;
competing spellings must have a sufficient evidence gap. Exact artist/recording
matches retain priority. An exact playlist stays in its category even when a
corroborated artist is promoted. Re-rank existing candidates, do not silently
rewrite typed text or issue extra provider calls. Explicit selection submits the
suggestion. This is bounded candidate-backed correction, not a global lexicon.

## Local personalization
The shared speaker queue history does not establish who listened. Do not infer
personal ownership from recents or global favorite flags. Named profiles may
opt into a browser-local preference counter derived from their accepted search
play selections (not verified physical listening). Exact item/artist URI keys,
48 entries maximum per profile, counts capped at 10. Off by default; reset or
disable clears entries. No server persistence, additional provider calls or
cross-profile reuse. Profile selector is not an authentication boundary.
Tie-break only contiguous equal-relevance track/album runs with score >=75;
server Top Result is pinned, all URIs and recording groups unchanged. Everyone
and classic search are excluded. A later cross-device/history feature requires
authoritative individual identity and explicit design.

Alias comparison adds internal conjunction equivalence and terminal Roman/decimal
suffix equivalence (II–XX), below exact equality. Combined artist/title matching
compares full phrases in both orders in addition to existing reordered terms.
Identity, provider requests and playback URIs are not rewritten by alias scoring.

## Availability evidence
Search-only metadata distinguishes reported_available, reported_unavailable
and unknown from exact native URI mappings, or all mappings for shared library
items. Scoped library copies use their selected mapping, not another account's
status. A reported flag is not verified playback; stale library items can still
report true. Show marked unavailable or unverified labels and preserve original
sources. Within a verified recording group prefer reported available, then
unknown, then unavailable as primary; retain every source URI. No automatic
removal, playback retry, extra provider request or persistent blacklist. Actual
provider failures may be hidden by the upstream global search API; do not infer
permanent catalog removal from temporary transport failures or empty search.

## Mobile search layout
A compact combined search/back/voice/submit row and collapsed native Filters
disclosure precede results. Filter choices remain visible as a summary; advanced
settings are nested. Focusing or editing text closes the panel, while explicit
submission blurs the input. The mobile search view uses the unzoomed visualViewport
height/top and an independent scrolling results region; resize/scroll events update
geometry. No forced zoom or global keyboard manipulation. Desktop retains normal
flow. Library previews use compact rows. Reset is not a service selector.

## Progressive shared streaming catalog
Use the supported MA 2.10.15 music/search providers argument: library only,
Apple only, Spotify only. MA still suppresses provider results mapped to the
library even when library is excluded; retain the independent full library
candidate set. Stream NDJSON snapshots through /api/search-stream, recomputing
rank/consolidation from original candidates in stable library/Apple/Spotify
interleave order. One admitted stream, two catalog worker threads; the existing
two-search HTTP admission still applies. A separate ordinary search can overlap,
so the global maximum is two search HTTP requests, not two upstream HTTP calls.
At most one aggregate alternate query after independent retrieval, never after
an explicit source failure. Short-lived isolated progressive cache, no storage
of partial or empty results. A canceled browser cannot guarantee cancellation of
already dispatched upstream work; no automatic duplicate full query on stream
failure. Legacy endpoint and explicit single-response setting remain available.
Named profiles and selected services use existing account-scoped retrieval;
no account substitutions. MA may suppress provider failures inside a successful
response: empty remote results are unconfirmed, returned results do not prove
completeness. Source timings exclude browser and proxy overhead.

## Automatic full catalog expansion
Supersedes explicit-only full retrieval for ordinary V2 text input. After 350 ms
of inactivity run the existing library preview; after its completion and a
further 550 ms expand the same query/scope if still current. Keep its local
results visible. No forced keyboard dismissal. Named profile/provider/legacy
scope and the single-response setting are unchanged; classic and shareable
URI typing do not auto-expand. A matching active full request is reused on
explicit submission. Automatic attempts retry admission HTTP 503 at most twice
(2s, 4s), not provider or stream failures. Search overview remains capped at six
additional items per category, with a See all count opening the full returned
category in place, without changing catalog scope or issuing a new search.

## Review before playback
An explicit clear button cancels the current search, empties text and results,
resets music type to All (Albums in classic mode), and restores input focus;
selected family/service remain unchanged. Search album and track cards, including
source choices, browse instead of playing. A separate in-search detail view
retains prior query, category, scope and scroll position, aborts stale detail
reads, and loads /api/search-detail using exact catalog identities. The endpoint
uses MA music/item_by_uri (allow_update_metadata=false) and album_tracks. Full
song metadata supplies parent album ID; name-only pseudo URIs are not trusted.
Named source routes require exact account mappings; merged library track results
must have same-source and same-edition proof before exposing native playback.
Shared library retains existing MA routing. Missing details show a notice;
no guessing, automatic playback or retry of playback. Explicit Play song, Play
album, and track row buttons use existing playback gateway. Playlist/radio search
and all non-search playback behavior remain unchanged. Track list capped at 200;
MA may internally update cached library track numbering during album_tracks.

## Artist catalog browsing
An artist tap opens the same detail shell with a native artist listing instead
of resubmitting a name query. Verify the exact artist using music/item_by_uri;
use music/artists/artist_albums and top_tracks (artist_tracks for the saved
library). Offer only exact, unambiguous, available mapped artist identities
within the selected family/service scope. Everyone's saved artist defaults to
the first verified catalog choice in existing profile configuration order, with
that source and owner explicitly displayed; Saved library remains selectable.
No speculative artist identity or account substitution. The native artist
relation determines association; Apple may return name-based credit pseudo-URIs
which are not used as lookup IDs. Listing entries require exact selected-source
mappings; library listings retain library URIs. Preserve provider order within
release-type groups and exact editions. Limits: 200 albums, 50 songs; label
limited/empty/unconfirmed/failed responses; no claim of complete discography.
Nested album/song review retains the artist context and scroll position. Back
returns to artist then search. No playback on browsing. Admission refusals may
retry twice; no retry of playback. Related artists are a separate feature.

## Search 3.0: similar songs
Explicit on-demand discovery from a verified song uses MA music/tracks/similar_tracks (limit 25). Native songs retain exact instance scope; shared library songs require explicit verified native mapping selection. Same-instance tracks only, no unavailable mappings or duplicate seed, preserve provider order. No extra ordinary-search requests or playback. Live compatibility is a commissioning gate.

## Related artist discovery
Extend the bounded discovery endpoint to exact artist identities. Native artist discovery follows the visible artist catalog selection; saved-library seeds require explicit linked native source choice. Apple uses music/artists/similar_artists with an exact provider_filter; Spotify documents no similar-artist support and returns an explicit unsupported state, not a speculative substitute. Return only verified same-instance artists, preserve provider order, cap at 25, omit unavailable/duplicate seeds. No automatic playback or ordinary-search requests. Nested artist review/back preserves discovery; aborting pending discovery for child navigation resets the parent action. Live installed-version compatibility remains a commissioning gate.

## Conversational relation intent (0.2.88)
A conservative client-side grammar recognizes explicit plural artist/band/song/track similarity phrases (like, similar to), optional find/show/recommend prefix and reversed similar ... to phrasing. Everything else stays literal; classic disables the grammar. Use the original query and literal-mode bit for cancellation/scope keys, but pass only the seed text through the existing preview/full/progressive search paths. Show only requested seed kind (up to 40 returned), service labels and a literal-search escape. Do not personalize or automatically pick the seed; user selection opens the existing verified detail page and triggers one bounded native discovery read. Shared-library seed stays the anchor and requires explicit linked source choice even when artist catalog browsing displays a default native catalog. Preserve account/service scope, input, and Back navigation. No queue mutations or new credentials. Correction preserves relation intent. Empty seed prompts without dispatch. Era, genre, mood and unrestricted natural language remain separate milestones.

## Release-era intent (0.2.89)
Recognize a bounded explicit artist + albums + four-digit year/decade grammar in Search 2.0 (including albums by ARTIST from YEAR and YEAR albums by ARTIST). Retain the original query and existing scope/literal fallback; use the artist name as the only catalog seed, then require an explicit artist selection. Extend search-detail with validated era=YYYY-YYYY for exact years and decades; reject nonartist seeds and invalid periods before provider requests. For shared-library artists with mapped native sources, return the verified scoped catalog choices before listing; the user selects a catalog. For an exact native artist, retain its catalog. Fetch only artist_albums, using existing admission and 200-entry cap, not top tracks or a per-album scan. Filter verified catalog entries by integer reported album year; include provider-classified album/compilation/live/soundtrack, excluding explicitly single/EP versions and other types. Retain native URIs, editions, ordering and availability evidence. Count verified candidates, matches, missing/invalid year, other type and outside period; preserve original listing state, including limited/failed. Do not infer recording year from title, remaster label or album year. Provider year may refer to the original album rather than an edition; preserve and display the version. No complete discography claim, no playback or cross-account fallback. Exact range echoed by server must match before rendering. Back/source switch/retry preserve era. Track era, genre and mood are future milestones.

## Shared library genre intent (0.2.90)
A bounded client grammar recognizes explicit genre: queries and common music style phrases (including a year/decade suffix and category). The recognition vocabulary is not a classification database: all actual genre identities and media membership come from Music Assistant. Ordinary text, unsupported mood/context and literal/classic rollback remain available. Genre intent takes priority over artist-era intent only for explicit or recognized genre phrases. One debounced lookup to /api/search-genre uses existing authenticated client and search admission pool, no progressive provider fan-out. Native music/genres/library_items search with content_type=music, hide_empty=True, limit=26; return at most 25 verified library genre IDs, explicit choice required even for one result. Revalidate choice against the query before reading one native music/{artists,albums,tracks}/library_items genre-filtered listing, with 100-entry cap (200 album entries for era) and one look-ahead. Verify library URIs/media type, deduplicate exact identities; do not infer genres from title, audio or artist name. Era queries use existing album year/type filter and show counts; no original-song-year inference. No provider or named-account expansion: native genre taxonomy is library-only, so require Everyone / All services, return explicit scope_unsupported without provider calls for other scopes, never imply personal favorites. Results may be partial; no full streaming catalog claim. Return selected identity, query, kind and era echo, distinguish loading/empty/failure/limited and preserve literal escape, scope cancellation, retry and nested review/back. No queue changes, new credentials or taxonomy mutation. Mood, context and provider-curated catalog discovery require separate validation.

## Provider-curated contextual discovery (0.2.92)
Recognize a narrow mood/occasion grammar and explicit discover:/mood: or native browse phrases. Keep all other requests literal; classic and literal escape preserved. /api/search-curated returns source options scoped to the existing named profile/service configuration with no MA call until explicit account selection, even for one source. No aggregate recommendation fetch or account fallback. Exact installed MA 2.10.15 Spotify browse path instance://categories supplies native category identity, name and path; revalidate selected category against that listing before reading instance://categories/{id}. Apple instance://stations returns account-specific recommended station playlists; it is not a general mood taxonomy. Verify exact provider mapping and playlist identity, reject foreign or reported-unavailable entries; cap 50 categories and 50 playlists/stations. Keep original query, scope and response generation; no stale responses or scope widening. Name-word overlap is transparent retrieval evidence only; matching and other browse choices are displayed separately. No semantic assertion that audio meets mood or occasion, no guessed category or ID. Empty upstream response may mean unsupported access, not no such music. Selecting an item opens a review panel; explicit Play uses existing playback authority. No playback on browse, no new credentials or library mutation. Live provider availability and real phone commissioning separate from fixtures.

## Contextual facet relevance (0.2.93)
Use deterministic, bounded lexical interpretation of complete supported contextual phrases. Genre, mood and occasion are separate facets. Compound genres are not reduced to broader names. Exact phrase and curated alias evidence comes only from verified native title strings and selected native category names, not track analysis or personal listening. Distinct facets count once; duplicate relaxation intent collapses. Rank by coverage, then title-supported facets, exact title evidence, and exact evidence overall; stable native order on ties. Explicit negated title evidence cannot be repaired by category inheritance. Unsupported negative/strict requests display browse choices only; unparsed requests are labeled name-only, not partially interpreted. Show title/category origin and missing facets; full name evidence is not a claim of musical suitability. No new calls, external model, credentials, or playback. Native category selection, account scope, literal/classic fallback and bounds remain unchanged. Further multi-intent constraints including year, artist relation, negative filters and multi-category retrieval need separate validation.

## Combined contextual discovery (0.2.94)
After explicit Spotify account selection for a complete structured contextual query, request combine=1 on the existing curated endpoint. No provider call until source selection; no other account, provider, guessed category or generic search fan-out. Native root verification and ranking remain authoritative. Greedily select at most three categories adding distinct uncovered request facets, breaking ties by existing rank; no redundant or unmatched category reads. Sequential retrieval shares a ten-second admission budget starting before the root; each in-flight command retains existing transport timeout, so total wall time can exceed admission budget. At most one root plus three child reads, 50 verified entries per child, 100 unique returned after ranking. Deduplicate only exact same-source playlist URI; retain first verified title/metadata, merge only actually observed native category memberships. Category-name evidence retains category ID/name, title evidence outranks category evidence, no duplicate facet credit. Section-level counts/statuses disclose partial, failed, empty, skipped-budget and limited results; successful results survive failure. Combined evidence remains name-based, not audio classification. Auto-combine only structured context with explicit Spotify selection, no unsupported/negated query expansion; Apple stations and manual category browsing unchanged. UI puts combined results first and collapses individual categories, supports refresh/retry and retains literal/classic escape. Validate returned section IDs, source, unique URI and successful category provenance before rendering. No queue changes or account fallback.

## Wider contextual playlist catalog (0.2.95)
Explicit Search wider playlist catalog action after source selection for a complete structured context query; catalog=1 on existing curated route, incompatible with combine/manual category/other modes. No automatic fan-out or source fallback. Native music/search with media_types=[playlist], providers=[exact instance], limit=20; original query first, at most one alternate formed from recognized facets (occasion or mood + genre; otherwise mood + occasion). Retain original full intent for ranking; alternate retrieval is not evidence. Skip alternate when three distinct full-title matches already exist, or admission deadline expires. Ten-second admission budget, existing transport timeout may outlast it. No library selection or reconstruction of merged library playlists, no station IDs; require exact provider mapping and matching native/domain URI, visible and not reported unavailable. Deduplicate exact URI and retain first title and observed search terms. Up to 40 results, title evidence only, no category inference. MA 2.10.15 music/search chooses one streaming instance per domain before explicit filtering, suppresses mapped library duplicates and may omit failures, so even nonempty results are incomplete and empty is unconfirmed. No implicit personal preference or ownership claim. Catalog view separate from curated categories and stations, instant scoped Back snapshot, no new read; explicit playlist review/play, retry and scope cancellation preserved. Validate response source, query sections and same-source unique playlist provenance before display.

## Compound music discovery planner (0.2.96)
The new /api/search-plan path interprets bounded complete genre/context phrases with a trailing release year/decade and/or one similar-artist seed. The original request, all parsed facets and requested era remain visible; ambiguous, negative and unsupported constraints fail closed instead of silently dropping requirements. Plan-only is read-free. Similar-artist discovery requires explicit scoped source selection, then explicit exact native artist selection. Apple Music exposes native related artists; Spotify does not through MA 2.10.15, so no fallback. One native artist-only seed search with library plus selected instance restores only verified available exact-source artist mappings, never unscoped library items or playlist mappings. Native relationship and selected-item verification reuse search_discovery. Read up to three related artists' album listings, scan at most 100 verified candidates per list, keep 60 unique exact-URI albums after ranking. A ten-second admission budget stops new album reads; existing in-flight transport timeout can outlast it. Era uses reported album release year and excludes unknown/outside/non-album releases; it is not recording date or edition proof. Exact normalized native album genre labels may support the genre facet, but broad Rock cannot prove acoustic rock. Mood/occasion remain unconfirmed on albums; no title-based audio inference. Preserve first observed metadata, exact URI, verified relationship provenance and per-artist coverage, disclose omitted/failed/skipped sections and additional unscanned related artists. Separate shared-library genre+era path requires explicit library and taxonomy selection, only Everyone/All services; selected taxonomy name must match requested genre to count genre evidence. No automatic scope change, model hallucination, queue changes or account substitution. Mobile shows facets, account and seed selection, per-album evidence and separate normal detail review; literal/classic escape preserved. This is bounded compound planning, not unrestricted free-form understanding or track/audio classification.

## Flexible compound clauses (0.2.97)
Extract at most one explicit year/decade at a supported clause boundary before parsing the remaining full context and artist seed. The route accepts era before/after context or relation and explicit albums by/from similar artists/bands, with no fabricated genre. Recognized compound occasions remain intact and unconfirmed on album metadata. The client identifies likely compound forms; the backend remains authoritative and refuses unsupported constraints. No new discovery endpoint, provider authority, account fallback or playback changes.

## Scoped streaming album discovery (0.2.98)
For the existing genre/era compound plan, expose explicit native account selection as an alternative to shared-library genre selection. The initial plan performs no provider reads; named scopes cannot browse the shared library, but may explicitly select an in-scope streaming account. The native route uses two bounded album-only music/search requests (genre plus year/decade, then genre), each with one exact provider instance and limit 20, subject to the existing ten-second admission budget. Do not reconstruct suppressed library mappings or switch accounts. Verify native mapping and URI, filter reported album year/type using the existing era filter, rank exact normalized native genre metadata and preserve missing mood/occasion evidence. Deduplicate only exact URI, keep first observed metadata and successful query provenance. Show per-query coverage, incomplete account catalog warning, native source selection and explicit library alternative. The full original query and all facets remain visible; retrieval text is not musical evidence. No changes to playback, credentials or provider configuration.

## Provider-aware discovery relevance (0.2.99)
The existing native album plan uses at most three queries: provider-aware first (Spotify documented year field, Apple explicit album phrase), then previous genre+era and genre-only terms. Spotify's year field is supported for albums, its genre field is not (https://developer.spotify.com/documentation/web-api/reference/search). Installed MA 2.10.15 provider source passes these queries through. The same ten-second admission deadline and 20 rows per query apply; maximum 60 unique results. All returned albums still require exact native identity and independent reported year/type validation, and retrieval phrases do not establish genre or mood evidence. For explicit narrower genres, an exact broader native taxonomy label is a separate supporting fact, not a satisfied constraint; exact match count precedes supporting count, stable native order on ties. Shared-library labels retain distinct origin. The seed list ranks existing normalized name evidence, then verified available shared-library mapping on ties, without merging identities, inferring personal ownership or auto-selecting. UI shows broader evidence and library link separately, checks exact expected query provenance, preserves literal and account scope. No playback or provider credential changes.

## Corroborated compound seed ranking (0.2.100)
The compound relation seed step reuses the existing Search 2.0 ranker with correction disabled, after the user selects an exact account. One music/search call returns at most 20 per artist/album/track kind, retaining the existing library+selected-instance request to recover exact mapped artist identities. Album and track ranking hints are restricted to exact native parent mappings/URIs and same-instance/domain or URI-absent name credits; explicitly foreign and library credits are dropped. Name-only credits remain weak relevance evidence, not identity proof. Same-name native artist IDs remain distinct; verified available library mapping is a final stable tie-break, not ownership or automatic seed selection. Only the seed list is rendered, no additional provider read, catalog expansion, playback or credentials change.

## Live-audit collision correction (0.2.101)
The MA Apple Music 2.10.15 parser emits name-only ItemMapping credits when artist relationships are unavailable. Search 2.0 omits only these recognizable Apple artist stubs from selectable artist results; nested names remain weak credit evidence. Weak exact artist matches (at most one distinct credited title) can lose Top Result to exact title and same-credit groups corroborated by actual Apple and Spotify native URIs. Independent service coverage precedes a bounded candidate count and stable retrieval order. Exclude explicitly unavailable candidates and self-titled credits from collision evidence. This is a relevance heuristic, never popularity, identity equivalence, source substitution, or an automatic playback choice. No ordinary search retrieval scope, account configuration, playback or consolidation contract changes. See the dated live audit for deficiencies and acceptance evidence.

## Media and spelling intent (0.2.102)
Explicit media query syntax is parsed in the existing ranker, with the same stripped term passed to ordinary, library preview and progressive retrieval; no new provider or parallel engine. Typed selectors are `playlist:`, `artist:`, `album:`, `song:` or `track:` and explicit find/show/recommend forms; common playlist prefix and multiword suffix recognized, `Song 2` and `The Playlist` remain literal. Keep original query as cache and intent key. Search-only curator label is a boolean hint from native playlist owner display name matching its own service branding, never raw private owner or guaranteed official identity. Two-service exact playlist corroboration can override an unsaved single-service credited artist, not established cross-service artists. One-edit artist alternative is candidate-backed: at least six distinct native credited titles and two service domains, native artist candidates from both services, no literal credited or saved artist, clear alternative. Long spelling can rank corrected name first while retaining exact typed artist choices; short ambiguous names keep literal result and offer explicit alternate. No automatic playback, external dependency, new call or account expansion.

## Native genre discovery (0.2.103)
Extend the existing `/api/search-genre` with an explicit exact-account `source`; no separate search engine. Everyone/All retains its bounded shared taxonomy lookup, named scopes offer in-scope source choices without any library read. Native selection and library genre ID are mutually exclusive. The compound album planner and genre route share `_plan_catalog_items`: two media-specific native requests (genre plus media name and genre alone) without era, existing provider-aware three album requests for era, exact instance/URI/mapping verification, bounded deadline, no fallback. Explicit unknown genre terms use exact normalized label evidence, not inferred synonyms. Item metadata uses existing plan evidence/ranking; library items identify their own metadata as distinct from the selected taxonomy. Display exact/broader/unconfirmed counts; broader remains unconfirmed for the narrower requested genre. No audio classification or invented proof from search strings. Native artist stubs remain excluded. Explicit review and playback/account boundaries retained.

## Sparse song discovery (0.2.104)
MA 2.10.15 Apple recommendation manager calls one `me/stations/next-tracks/ra.{id}` batch and caches similar-track requests 24h. Do not bypass that cache or modify station playback. Preserve direct native-result mappings and status. Use preferred provider instances and disable additional cross-provider lookup; MA's controller may internally try other mapped providers, so result mapping is not proof of recommendation origin. For sparse Apple lists, reuse exact native artist relations and top-track listings. One credited artist only, numeric native ID or unique available mapping on its exact linked library record (which MA uses as a native-track credit); no free-text identity resolution or broad library search. Four related artists maximum, three songs each, request-admission deadline shared with direct call. MA's native artist controllers resolve results to library equivalents where available; verify a single available chosen-account mapping before displaying the native URI. Filter repeated URI/title+credit for recommendation diversity only, never consolidate or change playback identity. Separate `related_tracks`, `related_anchor`, `related_sections` and `related_status`; direct recommendations remain their own list. Browse both lists without playback, and label artist-based suggestions as such. Spotify's unsupported similar-artist capability remains unchanged.

## Related song context ranking (0.2.105)
Live 0.2.104 confirmed 12 additional songs per four Apple audit seeds, but December artist top lists included holiday recordings and repeated Take Five performances. Apply a separate contextual relevance policy only to `related_tracks`: prioritize positive exact normalized genre-label overlap among already natively related artists and their native top songs, exclude generic Music/unknown/other labels, keep stable provider order on ties. Omit repeated seed titles and explicit seasonal markers (metadata or title/album phrases) for unmarked seeds; seasonal seeds retain and prioritize seasonal tracks. Report per-section counts. No extra provider requests, audio classification, identity merging, artist-specific rules or change to direct recommendations.

## 0.2.106 — Explicit genre hierarchy and recommendation diversity
One bounded normalized taxonomy supports genre evidence and related-song relevance. Known child labels verify the requested broad genre as a subgenre, not exact label; shared umbrella labels such as R&B/Soul provide broader support. Rank related native artists and their top songs using item metadata family overlap, keep unknown metadata distinct from mismatch; preserve seasonal seed priority and explicit title/album/genre holiday checks. Omit duplicate canonical titles within supplemental discovery (including seed and direct titles) without merging identities or changing direct recommendations. No new upstream requests. The original #156 repair merged concurrently during consolidation; this follow-up is based on the actual merged main and carries a distinct version.

For supplemental diversity only, ignore normalized title spacing variants. This may omit same-spelling unrelated songs from discovery suggestions; it never merges native records or affects normal search/browsing.


## Conversational phrasing and related track plans

The bounded frontend intent router and authoritative compound parser normalize
common conversational scaffolding and decade syntax only for recognized discovery
phrases. Context-only era plans use exact native catalog selection rather than
inventing a shared genre. Explicit related-track plans reuse the native related
artist and album edition pipeline, bounded exact-source album track reads and
parent identity checks. Preserve album release evidence separately from track
recording year. Comparative mood on simple song relations is displayed as
unverified; direct and related-artist song recommendations remain distinct.


## Context-era playlist alternative

Compound context/era plans now offer explicit album and playlist paths on each
in-scope native account. Playlist mode reuses the existing native playlist search
with a maximum of three distinct original-first queries and the existing deadline.
Title evidence includes explicit period labels; conflicting periods and seasonal
titles are demoted and visibly marked. No playlist title proves the individual
tracks' recording years or acoustic features. Album evidence and the shared-library
route are unchanged. Playlist review precedes explicit playback.


## Provider description context evidence

Music Assistant 2.10.16 Apple playlist parsing retains native description text;
Spotify playlist parsing does not. Use bounded sanitized description only for
verified exact-source playlist catalog rows. Fill missing contextual facets,
respect negative titles, allow explicit description decade mentions only as
description evidence, not verified track dates. Keep title conflicts visible,
preserve original retrieval budgets, and return extracted facet evidence only.
MA global search selects a unique instance per streaming domain before applying
explicit account filters; non-selected accounts can return empty despite
successful native browse. No cross-account substitution is permitted.


## Phase 2 account routing

MA 2.10.16 global search filters requested instances after deduplicating streaming
domains. Upstream music-assistant/server PR #7848 (merged 2026-11-25,
fdb405663385bf2a3dd412023d5dc7694f9deb09) corrects explicit account selection;
the exact implementation is present in 2.11.0rc6 and absent from 2.10.16.
Family Music already sends exact instance IDs. Do not use another user's
credentials, impersonation, provider-filter mutations or an experimental MA
upgrade as a workaround. Recommission after an authorized supported release
containing the fix. Independently enforce native response scope in both search
engines, bind domain-only rows only using exact mapping evidence, and reject
wrong-service or wrong-instance reference links before dispatch. No URL text
fallback. The global service token and profile selector are not authentication;
full per-user access control remains issue #89.


## Dual-service profile streaming

David's All-services ordinary text search now uses the existing three-source
progressive architecture: scoped library snapshot followed by one exact Apple
and one exact Spotify search in parallel. Candidate normalization is shared with
the single-response path. No domain substitution, no personal playlist inferred
from a library row; scope-filtered responses are partial. The existing final
aggregate alternate remains bounded and uses the same exact account IDs.
Single-service profiles and filters retain the original path. MA 2.10.16 Spotify
provider.search fetches at most ten rows per page and loops serially to limit 40;
Apple media.search makes one request capped at 25. No direct provider bypass,
new credentials, altered default result cap or additional Spotify page preview.


## Mobile search result source labels and keyboard dismissal

Search rendering derives service chips only from primary and consolidated
source URI schemes. It leaves existing source review controls and search
scope unchanged. The keyboard dismissal gesture uses passive touch listeners
on the stable search view, only while the search input is focused, and does
not intercept text editing or ordinary horizontal/upward scroll. The owner
confirmed the gesture on iPhone and requested no separate dismissal button.
Dismissal blurs only the input; the actual visualViewport resize restores
the results area. No automatic blur on arriving snapshots.


## Downstream response lifecycle

Wrap writes to HTTP response headers, JSON, static/assets, artwork and NDJSON
frames in a dedicated downstream-disconnect exception. Endpoint handlers
propagate it past generic error translation; the request boundary closes the
connection, and existing finally blocks release admitted request slots.
Only response-socket failures are classified as client disconnects; upstream
MA/SoCo failures still produce error responses or an error stream frame.
Never retry a playback/volume command because its acknowledgment could not
be delivered. No changes to command routing, provider access or request limits.


## Persistent result category tabs

The ordinary catalog renderer prepends a sticky horizontally scrollable tab
strip to the existing result list. It derives counts from the current data
snapshot (tracks→Songs, artists, albums, playlists, radio→Stations). Tab
selection updates the existing searchType view state and rerenders locally;
it does not cancel, repeat or mutate the in-flight provider search. Progressive
snapshots therefore refresh counts and content while preserving the selected
category. All retains Top Result and mixed category sections; category views
reuse existing ranking, result consolidation, service labels, and play/detail
wiring. The existing Filters panel remains authoritative for profile and
service selection. Special conversational and taxonomy result views retain
their dedicated interfaces.
