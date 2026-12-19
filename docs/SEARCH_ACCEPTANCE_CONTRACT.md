# Search acceptance contract

Issue #122. Search changes must not change playback, groups, volume, Pico controls,
favorite ownership, profile selection or credentials. Default legacy API callers
remain compatible. Compare using explicit engine=2 and engine=legacy.

## Foundation gates
- Eagles / The Eagles: artist and related records outrank unrelated title matches.
- Original query first, bounded alternate, same provider instance scope, no extra
  request for strong result; fallback failure preserves initial results.
- Preserve playable URIs and separate versions. No text-only cross-provider merge.
- All view, top result, category filters and artist drill-down; classic rollback.
- Profile/provider changes and input edits invalidate stale results.
- Existing full CI gates and frontend regressions must pass on exact candidate.
- Live read-only comparison and browser review before promotion.

## Full program (proposed, not achieved)
150 cases: 25 exact, 20 aliases, 25 typos, 25 combined, 20 dedup, 15 availability,
20 failure/performance. Exact/normalization 100%; typos and combined top-3 >=95%;
cached <150ms, first uncached target <1s; no regression. Separate deterministic
fixtures from live catalog observations. Do not mark complete from CI alone.

- Restore suppressed library matches without claiming personal favorite ownership or
  substituting another account. Show an explicit account completeness limitation on
  MA 2.10.15. Verify native instance URI resolution before deployment.

- Recording consolidation requires authoritative identity and compatible metadata;
  all original sources remain explicitly selectable, distinct recordings/editions
  remain separate, and favorites/recents/legacy playback remain unchanged.

- Cache hits under 150 ms at origin, bounded memory and admission, no empty or
  explicitly partial cache entries, no cross-profile reuse or stale rendering.
  Cold search under 1 second remains a target; measure origin independently.

- Preview: one bounded library-only request, scoped by profile/provider, no
  streaming fallback on typing. No stale rendering or preview overwriting
  completed full results; label partial coverage and retain preview on failure.
  Measure preview time separately from full catalog time.

- Correction: corroborated single-edit artist and combined artist/title cases,
  transpositions, ambiguity/short-query rejection, exact-match protection, no
  extra provider search solely for correction, and explicit suggestion selection.
  No claim of full typo coverage until the benchmark passes.

- Personalization opt-in, reset/off clears, bounded exact URI signals, no
  shared queue history attribution, no cross-profile reuse, no additional
  provider searches. Server Top Result and relevance tiers unchanged. No
  claim of actual listening from a play-command acceptance.

- Availability metadata is evidence only, not verified playability. Preserve
  exact identities and saved items. Source preference only within compatible
  recording groups. Do not blacklist or delete music after a transient failure.
- Independent 150-case deterministic suite: 95 relevance, 20 identity,
  15 availability-evidence, 20 resilience. Cold latency, provider failure
  attribution and actual device/playback behavior are separate live gates.

- Mobile keyboard: at narrow phone widths, collapse secondary controls while
  typing, fit search to visual viewport, expose first preview above keyboard,
  allow independent result scrolling, retain all filters/settings, and dismiss
  keyboard on explicit submission. Verify WebKit simulated geometry and actual
  iPhone PWA separately; neither substitutes for physical playback verification.

- Progressive shared catalog: library/remote independent delivery, slow source
  cannot block faster source snapshots, stable final ranking across arrival
  order, source URI preservation, explicit failed/unconfirmed states, isolated
  cache, bounded concurrency and cancellation. No scope expansion; named
  profiles/links/single-service/legacy keep existing path. Actual WebKit stream
  rendering and origin line flushing must pass; proxy/iPhone delivery separate.

- Automatic catalog expansion: two local Beatles albums must expand to the
  returned catalog without explicit submission; preserve keyboard focus, scope,
  preview and latest query identity. Enter reuses a matching active full search.
  Bounded retries only on admission rejection. See all opens the returned 40
  album fixtures without additional retrieval. Verify WebKit and iPhone.

- Clear search: one tap empties text and results, cancels outdated work,
  restores focus, preserves profile/service. Album/song search card taps are
  read-only; exact native album and track mappings, ordered track list, selected
  song indication, explicit playback, retained query/results on Back, no cross-
  account/edition substitutions, stale detail suppression. WebKit and actual
  iPhone commissioning required separately. No physical playback stimulus for
  automated commissioning without explicit authorization.

- Artist page: exact artist identity, native album and top-song relations,
  source/owner visible, source changes restricted to verified mappings and
  selected profile/service, distinct album editions preserved, partial failure
  isolated. Library-only and native catalog listing labels differ. Artist to
  album/song review to artist to original search retains context, and no browse
  action plays music. CI WebKit and live read-only commissioning required.

- Similar songs: exact scoped seed, explicit native source for library items, bounded read-only related-track call, same-instance results, failure isolation, nested review/back, no playback, live provider verification separate from CI.

- Similar artists: visible catalog selection, explicit verified mapping for library seed, same-instance returned artists, unsupported-source explanation without fallback, bounded read-only request, nested artist navigation and cancellation recovery; actual provider results and phone verification separate from fixture CI.

- Conversational relations: explicit supported grammar only, literal fallback and classic rollback; preserve original input and profile/service scope while searching only seed text. No recommendation request until explicit verified seed selection; shared seed requires explicit linked native source. Show only requested media kind; no guessing or auto playback. Correction, incomplete input, stale/cancelled responses, mobile WebKit native and shared seed review/back, existing conventional search and discovery regressions. Actual phone behavior separate from CI.

- Artist album era intent: literal/classic escape, narrow year/decade grammar, verified artist and explicit shared source selection, exact scoped album-only read, inclusive range, distinct editions, no title/recording-year inference, unknown/other/outside evidence counts, failed vs empty listing, bounded requests, no auto playback. Wrong/missing response era fails closed; source switch and nested review preserve period. Test both mobile viewports and live catalog separately.

- Genre intent: bounded explicit/common style grammar, actual music taxonomy only, verified genre choice (not auto-selected), library media association lookup and exact URI checks, bounded result counts, era album-only with reported year evidence, missing and partial disclosure, account/provider scope refusal without dispatch, literal and classic escape, late-response rejection, read-only nested browsing and media type switching. Verify actual installed MA genre schema and live genre results separately from fixtures; no claims of complete external catalog or mood inference.

- Curated contextual discovery: conservative intent grammar, literal/classic fallback, explicit profile-scoped native account choice (no provider read before choice), exact native category identity revalidation, same-source playlist/station mapping, bounds, empty/failure distinction, no speculative mood classification, no automatic playback, separate review/Play action, stale-scope cancellation, mobile navigation and source switching. Verify actual provider results separately; no universal category or catalog coverage claims.

- Context relevance: complete bounded grammar, distinct genre/mood/occasion facets and explicit aliases, no broadening compound genres, title versus verified selected-category name evidence, missing facets visible, multi-facet ranking ahead of weaker matches, stable ties, no duplicate facet credit, no invented identities, no additional provider reads. Explicit negative/strict queries are browse-only; unparsed phrases stay labeled name-only. Independent acceptance matrix, source isolation, mobile evidence and deliberate play review regressions; live relevance benchmark separately from fixtures. No acoustically verified mood claim.

- Combined contextual retrieval: explicit account choice first; bounded complementary native category selection, no redundant/unmatched/foreign dispatch; deadline stops new child reads without claiming cancellation of in-flight calls. Preserve exact URI and distinct same-name playlists, first title, observed category provenance, distinct facet ranking and bounds. Partial failures/empty/skipped categories remain explicit; no inferred audio or suitability. Verify single category, Apple stations, literal/classic escape, stale response and play-review regressions. Mobile combined results appear before collapsible individual categories; provenance validation fails closed. Live benchmark uses actual same-source category lists and counts, not fixture claims.

- Wider playlist catalog: explicit selected-account action and structured query only; original-first playlist-only query plus at most one bounded alternate, no extra source/domain fallback, no library or station reconstruction. Full original facets ranked using title evidence only, exact URI deduplication and verified query provenance; no inferred evidence from retrieval phrase. Disclose native search incompleteness, failure, empty, cap, deadline and sufficient-result skip. Preserve curated snapshot and separate Apple station/playlist review; test no refetch on Back, source isolation, malformed provenance and no playback on browse. Live exact instance availability must be reported, not inferred from another account.

- Compound planner: complete bounded request grammar with explicit unsupported state, no native read before selecting scope, preserve original genre/context/year and artist seed. Exact native source and seed selection, no cross-account fallback; native relation only, bounded related-artist album reads, reported era filtering, exact genre metadata vs broader label, missing mood/occasion explicitly shown. Exact URI deduplication and per-artist provenance, partial and budget failure disclosure, independent shared-library taxonomy scope and explicit genre selection. No playback until deliberate review action; reject mismatched year/source/provenance, preserve ordinary search and literal/classic fallback. Live native metadata verification and actual iPhone/physical audio are separate commissioning gates.

- Compound clause order: preserve exactly one explicit period and full supported occasion before or after the artist relation; explicit related-album requests need no invented genre. Preserve original query, read-free plan, explicit selection, account isolation, exact year evidence, literal/classic escape, and simple search routes. Unsupported constraints and competing periods fail closed. Independently verify live grammar and provider evidence.

- Scoped streaming album discovery: explicit account choice, no reads on initial plan, no scope fallback, at most two album-only searches with selected-instance mapping and URI verification. Filter actual reported release era and album type; rank native genre evidence over unconfirmed genre, never infer mood/occasion from retrieval phrase. Preserve distinct editions and exact-query provenance; disclose empty, failed, capped or skipped sections; keep explicit shared-library selection and review-before-play. Validate stale/foreign responses, wrong years, provenance and mobile behavior separately.

- Provider-aware relevance: at most three distinct exact-instance album searches under existing deadline, first Spotify documented year filter (no album genre field filter) or Apple album-specific phrase; validate all returned actual year/type metadata. Check exact ordered query provenance, 60-item maximum, partial coverage and no source substitution. Broader taxonomy support remains distinct from full genre evidence and cannot verify mood/occasion. Exact seed name relevance then verified shared-library mapping tie-break; retain ambiguous identities, never auto-select. Preserve Search 2.0 and mobile review-before-play.

- Compound artist disambiguation: one bounded artist/album/track lookup after exact account selection; rank seeds using existing Search 2.0 credit evidence only from verified same-source native parent records, rejecting foreign/library nested credits. Keep same-name native identities separate, no automatic seed/correction, and shared-library mapping as stable final tie-break. Verify ordinary Search 2.0 unchanged, same-source exact and name-only credit ordering, absent metadata, foreign scope and live same-name case.

- Live media-collision gate: never expose an Apple artist credit whose nonnumeric item ID is exactly its own name as a browseable artist. Keep nested credit names. An exact artist with zero or one distinct credited title may be displaced by exact same-title/same-credit native album or track evidence from two distinct services (not two accounts on one service); preserve supported artists, self-titled records, original identities, unknown/limited results, and exact Search 2.0 regression baseline. Require live replay on the fixed audit cases; do not equate corroboration with popularity or identity deduplication.

- Media and spelling intent: explicit singular media qualifier (colon or find/show/recommend), and conventional playlist prefix/multiword suffix, retrieve the stripped name within unchanged source scope and present only the selected media type. Bare exact playlist collision requires native exact names on two services, at least one service-branded curator display label, and no saved or cross-service corroborated exact artist. Owner labels are hints, not verified curator identity. Strong one-edit alternate requires actual native artists and at least six distinct credited titles across two services, unsupported literal artist, unique or clear lead; preserve short literal top with optional suggestion, preserve literal artist after longer corrected top, no spelling override of strongly corroborated title. Retest progressive/ordinary scope, original relevance gates, source identities and playback protections.

- Native genre route: named scopes return source choices without shared-library reads; Everyone/All retains existing taxonomy and offers native accounts. Exact source and genre ID are mutually exclusive. Reuse bounded native planner retrieval (two media-specific searches without era, existing three album searches with era), exact native identity and actual metadata/era evidence. Reject foreign and library native records, name-only Apple artist stubs, stale/wrong scope and provenance; rank exact then broader then unconfirmed. Shared library items expose their own genre labels separately from taxonomy membership. No browse playback; native result review remains explicit.

- Sparse song discovery: preserve existing direct recommendations and status, prefer chosen account with upstream lookup disabled, acknowledge MA may internally fall back among mapped providers. For Apple lists with fewer than eight direct tracks, allow an additional clearly labeled artist relation path only from one exact credited artist/native ID or one verified available exact-account mapping on that explicitly linked library artist. No name guess, broad library query, account substitution or Spotify fallback. Up to four native related artists, three top songs per artist, ten-second admission deadline for extra requests, exact available source mappings, exclude seed/direct URI and repeated title+credit suggestions, interleave artist groups. Separate result counts, provenance, partial status and browse-only UI; no acoustic similarity claim or queue mutation. Test failed/ambiguous/foreign mappings, time budget, full native lists, independent result navigation and actual live audit cases.

- Related song relevance: direct list is untouched. For broader discovery, prefer positive overlapping reported genre labels (excluding generic Music/unknown labels) within existing bounded native artist/song candidates, with stable provider order on ties. Omit the seed's normalized title across artist performances and explicit seasonal-context markers in candidate metadata/title/album for unmarked seeds; seasonal seeds may retain and prioritize seasonal tracks. Ordinary title Holiday alone is insufficient. These are conservative discovery policies, not proof of acoustic similarity, recording identity or complete genre coverage. Expose omission counts, preserve selected-source identities, request cap, deadline and artist interleaving.

- Genre hierarchy: explicit known subgenres can satisfy a broader genre request with distinct subgenre evidence, combined service categories provide broader support only, sibling genres do not verify a narrower request. Preserve original genre/era/relationship facets. Related-song ranking uses genre-family metadata affinity without asserting song-level similarity; omit repeated canonical titles in supplemental results only. Preserve original seasonal-context checks including album titles and seasonal-seed priority. Exact native identities, source scope, request budget, explicit review and playback unchanged.


- Conversational discovery: bounded prefixes and decade aliases only within recognized
  intent, preserve literal search escape and original plan query, explicit native
  source choice, no invented genre for context-only era. Explicit related songs
  use verified exact-account album editions and track parent mappings, at most
  two albums and ten tracks per album per related artist within the existing
  deadline; reported album release year is not original recording year.
  Comparative mood refinements remain explicit and unverified; no acoustic claim.


- Context-era playlist alternative: explicit account and media path selection, at
  most three distinct original-first playlist-only queries within the existing
  deadline. Native account identity and exact query provenance, no stations or
  library substitution. Report title period evidence separately from album
  release years, conflicting title periods and explicit seasonal context; do not
  infer track dates, mood or suitability. Preserve original album path, literal
  escape, stale-response protection and explicit review before playback.


- Provider description context: use only bounded description text already returned
  for the verified native playlist. Fill missing facets, preserve title/category
  evidence and explicit negative-title protection; description decade mention
  may support a decade request, never an individual recording year. Conflicting
  title periods remain disqualifying for full evidence. Show description origin
  distinctly, no raw description transmission or extra provider calls.


- Account response isolation: both ordinary search engines verify native response
  service and account rather than trusting MA's request filter. Named domain-only
  rows require exact same-item mapping; foreign explicit instance URIs and
  ambiguous domain-only playlist/station mappings must be rejected. No native
  dispatch for known mismatched reference service/instance; no text fallback
  for reference URIs. Disclose filtered results; preserve Everyone/All, mapped
  library restoration, existing profile-scoped cache and playback review.
  This is result-routing isolation, not user authentication (issue #89).


- Dual-service named progressive search: David/All may use the existing streaming
  route; derive exactly one Apple and one Spotify instance from the configured
  profile. Library-only snapshot restores only verified mapped catalog items,
  not personal playlists. Independent native requests use exact instance IDs,
  shared normalization and foreign-row rejection. Preserve stable final rank,
  40-item retrieval, bounded aggregate alternate, cache and stale-response
  isolation, single-service and reference search routes, single-response
  rollback. Test fast Apple before slow Spotify, failure and account switch.
  No claim of faster Spotify completion from earlier Apple visibility.


- Search result service labels must remain visible in top results, rows, grids
  and discovery lists. Deduplicate labels across actual URI and consolidated
  source URIs; do not use a shared-library mapping as proof of native catalog
  coverage. Keep the exact existing source choices and ranking. Downward
  single-touch swipe on results dismisses focus without a separate button.
  Preserve the query and pending results without dispatching
  search/playback. Upward/horizontal/multi-touch gestures and editing controls
  retain native behavior. Verify reduced viewport, source labels, dismissal,
  re-focus and no duplicate requests in WebKit; real iPhone owner acceptance
  is separate.


- Ordinary catalog search shows persistent All, Songs, Artists, Albums, Playlists
  and Stations category tabs above the results. Counts reflect each current
  snapshot and update as providers complete. Selecting a tab filters the exact
  current in-memory result set without another API/provider request; All restores
  Top Result and mixed sections. Tabs remain sticky during result scrolling,
  horizontally scroll on narrow screens, expose pressed state accessibly and
  retain selection through progressive snapshots. Existing filter controls,
  special conversational/genre/curated flows, source labels, account scope,
  ranking, playback and search cache remain unchanged.
