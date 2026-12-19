## 0.2.115 — Runtime version parity

- Correct the standalone backend version constant so API info, health and response headers report the same release as the installed add-on and frontend assets. No search behavior changes.

## 0.2.114 — Persistent search category tabs

- Add horizontally scrollable All, Songs, Artists, Albums, Playlists and Stations tabs above search results, with live category counts as progressive catalog snapshots arrive.
- Category selection filters the existing in-memory result set without a new provider request, preserves source labels and current account/service scope, and keeps the selected tab across progressive updates. Existing Filters remain for profile and service selection.

## 0.2.113 — Swipe-only keyboard dismissal and canceled-response handling

- Remove the visible Hide keyboard button after successful owner iPhone testing. Keep downward swipe dismissal, tap-to-focus, and the keyboard Search key.
- Treat a disconnected browser response separately from an upstream Music Assistant/Sonos failure. Close only the failed response, release existing request slots, never send a second error or retry a command. Keep genuine upstream failures visible.

## 0.2.112 — Visible music sources and keyboard dismissal

- Show clearly labeled Apple Music, Spotify and Library chips on search results, including consolidated recordings, before expanding source choices. Do not infer a streaming source from shared-library mappings alone.
- Swipe downward on the results area or tap Hide keyboard to dismiss the iPhone keyboard without clearing text, canceling the search, or starting playback. Tap the search field to focus again. Preserve native scrolling and automatic progressive search.

## 0.2.111 — Progressive search for the dual-service profile

- Extend existing library-first streaming to David's All-services search using exact configured account instances. Apple Music can finish independently of slower Spotify pagination; preserve full 40-result retrieval and stable ranking.
- Reuse the same native-account validation and mapped-library restoration for both search paths, disclose incomplete account coverage and excluded foreign rows, and isolate progressive cache entries by profile.
- Keep shared catalog, single-service profiles, URL search, classic search, existing single-response rollback and bounded provider requests unchanged.

## 0.2.110 — Account-scoped search response isolation

- Validate native search responses against the requested profile and service in both search engines. Require verified same-item account mappings for domain-only rows; never relabel foreign instance URIs or ambiguous shared playlists.
- Reject explicitly out-of-scope music links before dispatch, do not rewrite reference URLs as text queries, and disclose excluded native results. Preserve shared Everyone/All and existing mapped-library restoration.
- Document the official Music Assistant multi-account search fix present in 2.11.0rc6 but absent from stable 2.10.16; do not change MA authentication, credentials, providers or release channel.

## 0.2.109 — Provider description context evidence

- Use bounded native playlist descriptions already supplied by Music Assistant to fill missing contextual facets, without treating description text as acoustic or recording-year verification. Explicit decade mentions may provide description-period evidence for decade requests only.
- Preserve title and category evidence, negative-title protection, seasonal and conflicting-title period demotion, same-account selection and bounded read budgets. Do not send raw descriptions to the browser.

## 0.2.108 — Contextual playlist discovery for era requests

- Offer explicit same-account album or contextual playlist discovery for combined mood/genre/occasion and release-period requests. Keep playlist title-period evidence distinct from verified album release years.
- Rank explicit seasonal and conflicting-period titles below other context matches; expose the mismatch rather than claiming verified listening suitability. Recognize bounded soft/gentle music title aliases.
- Preserve original-first bounded retrieval, exact native identities and explicit review before playlist playback.

## 0.2.107 — Conversational search and related songs by era

- Interpret bounded conversational prefixes, familiar decade shorthand and spelled-out decades, flexible period placement and context-only era searches without inventing a genre.
- For explicit songs by similar artists, browse bounded verified album editions and their exact scoped tracks; album edition year is not original recording year.
- Recognize comparative mood refinements for similar songs while explicitly disclosing unavailable acoustic evidence. Preserve literal search and source selection.

## 0.2.106 — Explicit genre hierarchy and diversified recommendations

- Recognize specific subgenres as evidence for broader genres, keeping exact labels, narrower matching styles and combined service categories distinct.
- Improve broader related-song ranking using actual genre-family overlap and title diversity, retaining the seasonal seed/album checks and original direct recommendations introduced in 0.2.105.

## 0.2.105 — Context-aware related song ranking

- Preserve direct recommendations unchanged. In broader artist-based discovery, prioritize actual overlapping genre labels within the bounded native relations, without treating missing metadata as negative proof.
- Avoid marked seasonal songs for unmarked seeds and alternate performances of the seed title. Keep seasonal suggestions for seasonal seeds and do not mistake the ordinary title Holiday for a seasonal recording. Maintain exact native identity and four-artist diversity.

## 0.2.104 — Broader song discovery with explicit relationship evidence

- Preserve direct Music Assistant song recommendations. When fewer than eight are returned on Apple Music, supplement separately with up to twelve top songs by up to four natively related artists.
- Resolve only a single exact credited native artist or one verified mapping from its linked library record, never a name guess. Keep selected-account playable URIs and do not silently switch provider. Interleave artists and omit repeated title/credit suggestions without merging playback identities.
- Distinguish related-artist top songs from direct song similarity, handle sparse/failed/unsupported sources, preserve explicit review and playback.

## 0.2.103 — Native genre discovery and item evidence

- Offer exact streaming account choices for genre songs, artists, albums and genre+era albums, alongside existing shared library taxonomy.
- Reuse bounded planner retrieval with explicit native identity, era validation and exact/broader/unconfirmed item genre evidence; no provider or library fallback.
- Rank library genre results by actual item metadata rather than assuming selected taxonomy proves each result. Display evidence counts and incomplete coverage.

## 0.2.102 — Playlist and spelling intent

- Recognize explicit playlist, artist, album and song search qualifiers, plus common playlist prefix/suffix requests, using the existing scoped catalog pipeline.
- Prefer independently corroborated exact playlist names with a service curator-label hint over single-service artist claims; preserve library/favorite and multi-service credited artists.
- Offer strongly corroborated one-edit artist alternatives, preserving literal short-name matches and keeping longer corrected queries' literal artists visible. No automatic playback, new account requests or fabricated popularity.

## 0.2.101 — Live audit: exact-title collisions and artist identity

- Omit known Apple Music name-only artist credit stubs from selectable Search 2.0 artist results, preserving nested credit evidence and real native identities.
- Resolve weak exact-artist/title collisions only with independently corroborated same-title and same-credit native records across two services. Keep established artist and self-titled behavior, distinct editions, existing scope and playback identities.
- Record the initial 60-case live discovery audit and targeted regression fixtures. Remaining spelling, playlist, genre coverage and mood evidence limitations are tracked separately.

## 0.2.100 — Corroborated compound artist selection

- Reuse existing Search 2.0 artist relevance and album/song credit ranking for compound related-artist seed choices.
- Gather artist, album and track candidates in one bounded selected-source search, using verified same-source native media credits only. Retain library links as a final tie-break; do not merge names or automatically select an artist.
- Preserve source isolation, native seed selection, explicit playback, and ordinary search behavior.

## 0.2.99 — Provider-aware discovery relevance

- Use Spotify's documented album release-year field and Apple album-specific retrieval phrasing before the existing genre/era and genre-only searches, under the same admission deadline.
- Rank exact verified genre evidence first, broader native genre-family labels second, and unconfirmed candidates after; broader labels never satisfy a narrower request.
- Rank exact artist names and verified shared-library links before ambiguous alternatives while retaining every native identity and explicit seed choice.
- Preserve exact provenance, provider isolation, existing search/playback behavior, and honest mood/occasion limitations.

## 0.2.98 — Scoped streaming album discovery

- Offer explicit streaming-account selection as an alternative to shared-library genre/era discovery.
- Retrieve bounded native album candidates using genre plus release period and genre-only search phrases; verify exact native mapping, album type and reported release year before ranking.
- Preserve exact URI, search provenance, supported genre metadata and unconfirmed mood/occasion. Disclose incomplete provider results; no library/account fallback, speculative evidence or playback on browse.

## 0.2.97 — Flexible compound discovery clauses

- Recognize a single explicit release period before or after supported context and artist relation clauses.
- Preserve compound listening occasions such as dinner party and quiet evening without treating album metadata as mood evidence.
- Support explicitly requested albums by related artists without inventing a genre, retaining exact scoped selection, bounds and literal search.
- Keep simple artist, genre and ordinary catalog searches on their existing routes; reject unparsed, negative and ambiguous constraints.

## 0.2.96 — Compound music discovery planner

- Interpret bounded combined genre, mood, listening context, release era and single similar-artist seed requests. Preserve the original and refuse unsupported constraints.
- Explicitly choose an account and exact artist. Browse up to three native similar artists' album listings; verify native source, release year and genre labels, keeping unconfirmed mood/style visible.
- Also support explicit shared-library genre and release-era exploration with mood and occasion unconfirmed. Never widen the selected scope automatically.
- Preserve exact native identities, per-artist coverage, separate album review and literal/classic search. No generated recommendations, account fallback or automatic playback.

## 0.2.95 — Wider contextual playlist catalog

- Add an explicit wider playlist catalog action for structured contextual requests on the selected Spotify or Apple Music instance.
- Search the original phrase first and at most one bounded facet-derived alternate; preserve all request facets for title-only ranking and disclose query provenance.
- Keep native category results and Apple stations separate, with an instant return to previously loaded curated results. No account fallback or automatic playback.
- Explain Music Assistant's streaming-instance selection, mapped-library suppression and empty/partial-result limitations.

## 0.2.94 — Combined contextual discovery

- After explicit Spotify account selection, retrieve complementary native categories for structured contextual requests.
- Select up to three verified categories adding distinct facets. Read only the chosen account, with a ten-second admission budget and existing per-command timeout.
- Deduplicate exact playlist URIs, preserve observed category memberships and rank combined name evidence. Retain distinct same-name playlists.
- Present unified results before collapsible individual-category options. Show failed, empty, skipped and limited sections; keep manual browse, literal search and deliberate playback review.

## 0.2.93 — Contextual facet relevance

- Interpret supported genre, mood and listening-context phrases as separate request facets.
- Rank native curated names by distinct facet coverage, then title evidence and exactness; preserve native order on ties.
- Explain exact and bounded alias evidence, selected-category name evidence, and unconfirmed facets. No audio classification, guessed items or additional provider calls.
- Do not silently drop unsupported constraints or promote negated requests. Literal and classic escape remain available.

## 0.2.92 — Provider-curated contextual discovery

- Recognize bounded mood and occasion requests, plus Genres & Moods, Recommended stations and explicit discover: queries.
- Browse Spotify native categories/playlists or Apple Music personal recommended stations only after explicit scoped account selection.
- Separate name matches from other native browse choices; no audio, mood or genre inference and no claim of full catalog discovery.
- Select a playlist/station for review, with a separate deliberate Play action; preserve literal/classic escape.

## 0.2.91 — Native genre taxonomy compatibility

- Accept MA 2.10.15's null music/general taxonomy while rejecting explicit spoken-word taxonomies.
- Distinguish received-but-unverified genre rows from genuine empty native listings and report bounded evidence counts.
- Preserve verified identity, library scope and era filtering. No database modifications.

## 0.2.90 — Library genre discovery

- Recognize explicit genre searches and common style phrases such as classic rock from the 1970s.
- Browse Music Assistant's populated music genres, then explicitly select a verified genre identity and media category.
- Genre-plus-era queries filter reported album years; no inference of original recording dates, mood or genre membership.
- Shared-library scope only (Everyone / All services); no automatic scope widening. Literal and classic search remain available.

## 0.2.89 — Artist albums by release year

- Recognize explicit artist album queries for a year or decade.
- Choose a verified artist and scoped catalog, then retrieve matching album releases only.
- Retain separate editions and show unknown-year and other-release exclusions; no original-recording date inference.
- Preserve the release period and source through nested browsing and source switching. Literal and classic search remain available.

## 0.2.88 — Conversational similarity search

- Understand explicit requests such as Artists like the Eagles and Songs similar to Hotel California.
- Use existing catalog results to choose an exact seed, then open its native related-music discovery.
- Keep the original query, family and service filters; require explicit source choice for shared seeds.
- Offer literal search instead; classic search is unchanged. No discovery playback.

## 0.2.87 — Related artists

- Explore native similar artists from the visible Apple Music catalog selection.
- Preserve artist, source and scroll context when opening a related artist.
- Explain unsupported Spotify artist discovery without account substitution.
- Reset cancelled discovery when navigating into an album and back.

## 0.2.86 — Similar songs discovery

- Browse related tracks from a verified recording through Music Assistant.
- Choose an exact linked source for a saved-library song; no implicit account substitution.
- Open a related song for review and return to the original recording.
- No discovery playback or queue changes; bounded read-only requests.

## 0.2.85 — Artist catalog and discography

- Open a dedicated artist page with artwork, native top songs, album editions,
  singles and EPs, compilations and other returned releases.
- Browse the selected native catalog or a verified linked source. A saved
  artist can open its linked streaming catalog without a name-based search.
- Open an album or song from the artist page for review, then return to the
  same artist/source and scroll position. No playback until explicitly requested.
- Preserve exact account scope and label failed, limited, or unconfirmed listings.

## 0.2.84 — Search clear and review before playback

- Clear the search field and results in one tap; cancel obsolete requests,
  restore keyboard focus, preserve family profile and music service.
- Open an album detail page from an album or song search result, with artwork,
  edition, selected song, ordered track list and explicit playback controls.
- Resolve the actual parent album from full song metadata, not title searches.
  Preserve exact provider/account scope, label unverifiable or unavailable tracks,
  and keep the previous search when returning. Favorites and Now Playing unchanged.

## 0.2.83 — Automatic catalog expansion and category navigation

- Typing previews local matches after 350 ms, then automatically expands the
  settled query after another 550 ms, without dismissing the keyboard.
- Preserve local matches while the full catalog loads. Explicit Search
  reuses a matching active request; obsolete queries and scope changes cancel.
- Retry only admission refusals, at most twice, not provider failures.
- Show See all counts on truncated overview categories; reveal all returned
  albums/songs/artists without a second search.

## 0.2.82 — Progressive shared streaming catalog

- Everyone / All services full searches deliver library results, then independent
  Apple Music and Spotify snapshots as requests finish; final server ranking
  and recording consolidation use the original candidates in stable order.
- Display source progress, retain received results on interruption, and do not
  equate empty responses with permanent unavailability or guaranteed completeness.
- One progressive stream at a time, at most two concurrent catalog workers,
  bounded alternate query, separate short-lived cache, no per-keystroke remote calls.
- Named profiles, single-service searches, shared links and classic mode retain
  their existing path. Search settings offers single-response catalog rollback.

## 0.2.81 — Compact mobile search

- Collapse family profile, service and type filters into one summary row;
  move classic search and personalization controls into Search settings.
- Keep typing previews visible and independently scrollable within the
  visual viewport above the iPhone keyboard. Use compact preview rows.
- Explicit Search/Enter dismisses the keyboard; typing does not.
- Keep preference reset separate from music service selection.
- Add WebKit viewport geometry and keyboard lifecycle regression tests.

## 0.2.80 — Availability evidence and acceptance benchmark

- Distinguish provider-reported availability, reported unavailability and
  unknown evidence. Library mapping status is not verified playback.
- Prefer stronger availability evidence within a proven recording group while
  retaining every source. No automatic deletion, playback retry or provider call.
- Add 55 independent deterministic recording, availability and resilience cases
  to the existing 95 relevance cases.

## 0.2.79 — Acceptance-driven relevance corrections

- Match spoken "and" against ampersand-style names, compare terminal Roman
  and decimal numerals, and match full artist/title phrases in either order.
- Retain exact spelling priority and avoid rewriting playback identity.
- Independent synthetic 95-case relevance benchmark with explicit thresholds.
- Do not aggressively autocorrect short queries.

## 0.2.78 — Optional local search personalization

- Named profiles may opt into device-local search selection preferences.
- Tie-break equally relevant track/album results; never displace Top Result,
  promote weak matches, alter URI or change account routing.
- Store at most 48 exact item/artist IDs per opted-in profile, no queries or
  shared speaker history; reset or turn off to clear. No new provider calls.

## 0.2.77 — Candidate-backed query correction

- Recognize a single insertion, deletion, substitution or adjacent transposition.
- Promote corroborated artist matches and unambiguous artist/title combinations
  from retrieved candidates, not speculative upstream requests.
- Label likely matches; explicitly select a suggestion to submit corrected text.
- Preserve exact artist/recording hits, conflicting identities, source choices,
  and exact playlist results. Suppress URI typeahead.

## 0.2.76 — Progressive library search commissioning

- Debounced library previews after three characters, with full catalog search
  on explicit submission. Full results supersede previews, not vice versa.
- Clearly label library-only results; retain them if full catalog fails.
- Preserve provider/profile scope, bound preview size, skip URI resolution
  in previews, and keep classic search available.

## 0.2.75 — Search latency and isolation commissioning

- Bounded 30-second process-local search cache scoped to exact query, profile,
  provider and limit. Empty and explicitly partial results are not cached.
- Concurrent identical searches share work. Two-search admission protects
  other API operations. Browser cancellation prevents obsolete rendering.
- Origin and upstream timings exposed for commissioning. Cancellation does
  not guarantee that an already dispatched upstream request stops.

## 0.2.74 — Recording and edition identity commissioning

- Consolidate recordings only when authoritative ISRC and compatible version, artist,
  duration and explicitness agree. Album editions require a matching barcode.
- Preserve every original source URI and allow explicit selection; show version labels.
- Missing identity or conflicting edition metadata remains separate. Missing content
  rating may group with matching non-explicit copies absent known explicit conflicts.
- No automatic playback retries.

## 0.2.73 — Search foundation artist identity correction

- Prefer corroborating album and song artist credits when multiple artists share a name.
- Keep conflicting native artist identities separate and preserve bounded fallback.
- App-only commissioning correction; no playback changes.

## 0.2.72 — Search 2.0 foundation commissioning

- Unified search view and Top Result, normalized artist matching, deterministic
  relevance and one bounded fallback; classic search toggle.
- Include library matches suppressed by MA 2.10.15, preserve scoped catalog
  identities and warn that individual account catalogs may be incomplete.
- No changes to playback, favorite mutation, group, transport or volume authority.
- This is a foundation commissioning build, not full Search 2.0.

## 0.2.51

- Use observed player/coordinator state consistently for Play/Pause; retained queue state cannot override it.
- Reconcile accepted transport/volume commands with bounded fresh reads, preserving single-flight polling and all PR #99 grouping fixes.
- Keep focused volume sliders synchronized with external changes after dragging ends.
- Add bounded state timing diagnostics and a read-only native/MA commissioning sampler.
- See `docs/post-99-state-synchronization.md` for measured evidence, remaining upstream latency, commissioning and rollback.

## 0.2.50

- Fix grouped native pause/resume by verifying the selected speaker's actual Sonos coordinator.
- Return correlated JSON for native failures instead of dropping the HTTP origin connection.
- Reconcile delayed joins/leaves for 30 seconds after acceptance and report unknown outcomes accurately.
- Clean up only backend-owned temporary Sonos groups after 60 minutes of verified continuous inactivity.
- Add loaded-version/action diagnostics and advance frontend asset/cache versions.
- See `docs/issue-98-investigation.md` in the repository for ownership, restart and commissioning limits.

## 0.2.36

- Enforce configured Family Music destination scope on playback, transport, queue controls, native modes, mute, volume, recents, and returned queues.
- Reject browser write requests from a foreign Origin while preserving same-origin PWA use and non-browser local clients without an Origin header.
- Require application/json for all mutating API requests.
- Keep the login-free household PWA model unchanged; this release does not add authentication yet.
- No Sonos grouping algorithm, queue ownership, coordinator transfer, or playback-authority behavior changes.

## 0.2.35

- Make state polling single-flight so a slow Music Assistant response cannot accumulate overlapping 1.5-second polls.
- Back off state polling after failures, up to 12 seconds, while returning to the normal cadence after recovery.
- Remove provider artwork searches from the hot /api/state path and cache Sonos artwork fallback lookups in the browser.
- Preserve the selected destination if it temporarily disappears instead of silently switching rooms.
- Serialize and coalesce volume writes per speaker so delayed requests cannot overwrite a newer volume choice.
- Add bounded JSON request bodies, socket timeouts, Music Assistant response limits, and a small concurrency guard.
- Reliability-only hardening; no grouping algorithm, queue ownership, coordinator transfer, or playback-authority redesign.

## 0.2.34

- Move Mute out of the volume row so Volume Down is no longer adjacent to the mute target.
- Bottom action row is now Mute, Search, Destination, Speaker/Group.
- Slightly narrow the destination tile to make room while keeping the active room name visible.
- UI-only release; no Music Assistant, queue, grouping, or Sonos authority behavior changes.

## 0.2.33

- Replace the ambiguous square beside the current destination with a two-overlapping-speakers icon.
- Replace the ambiguous square group-control button with a single-speaker icon.
- UI-only release from the known-good 0.2.28 playback/grouping baseline; no Music Assistant, queue, or Sonos authority behavior changes.

## 0.2.28

- Keep the Group Speakers popup live after join/remove commands by polling authoritative Music Assistant topology until the requested membership change is visible.
- Re-render the open popup immediately after confirmation so a newly joined speaker can be removed without closing and reopening the panel.

## 0.2.27

- Allow removing the original Sonos coordinator when other dynamic group members remain; Music Assistant transfers the active sync session to a survivor.
- Follow the surviving speaker automatically after coordinator removal.
- Add Speaker Balance directly to dynamic groups so member prominence can be adjusted without switching destinations.
- Keep the existing Less / Neutral / More balance model and direct per-speaker volume path.

## 0.2.26

- Add dynamic ad-hoc Sonos grouping for physical speakers in the standalone Family Music app.
- Join and leave through Music Assistant's native Sonos grouping commands so playback remains one synchronized Sonos session.
- Confirm membership from authoritative Music Assistant player topology; pending UI never becomes a phantom joined state.
- Preserve permanent Music Assistant sync-group presets; this slice does not mutate their membership.

# Changelog

## 0.2.25

- Crop approved originals to full-bleed squares without borders, padding, pre-rounded corners or distortion.
- Add public Apple touch and precomposed icon routes, versioned v2 references, and refreshed PWA/favicons.
- Verify unchanged originals, pixels, dimensions, local/remote handler equality and existing security regressions.

## 0.2.24

- Use the verified approved artwork for Apple touch icons, browser favicons and 192/512px PWA icons.
- Serve identical icon bytes on local and remote origins; preserve authentication and controls.


## 0.2.19

- Show standard Repeat and Shuffle icons in their correct left/right positions.
- Cycle Repeat off, one, all and reflect active mode.
- Support Sonos-native playback modes when the Music Assistant queue is inactive.
- Grey out Previous when physical Sonos AVTransport reports it unsupported.
- Avoid using stale Music Assistant queue modes for external Sonos sources.

## 0.2.18

- Use actual physical Sonos track position for restart-first Previous behavior.
- Surface unsupported previous navigation as an error instead of silent success.
- Add a regression test for Music Assistant media elapsed time remaining zero.

## 0.2.17

- Restart the current track when Previous is pressed after three seconds of playback.
- Navigate to the preceding track when already within the first three seconds.
- Handle unsupported native Sonos Previous at the beginning of a queue without a dropped HTTP connection.
- Refresh installed PWA assets for the updated playback behavior.

## 0.2.7

- Discover native Sonos Favorites directly over the LAN using SoCo, without HA Core authentication.
- Resolve Sonos favorites to playable Music Assistant URIs and deduplicate them against MA favorites.
- Degrade gracefully when Sonos discovery is unavailable.

## 0.2.6

- Restore the animated three-bar playing indicator from the HA Family Music card in the standalone destination picker.
- Derive destination activity directly from Music Assistant player/queue state.
- Refresh playing indicators in place while the picker is open without rebuilding the menu or disturbing scrolling.

## 0.2.5

- Hide the persistent bottom navigation while speaker selection or Speaker Balance overlays are open so it can never cover selectable rows or controls.
- Restore the navigation immediately when the overlay closes.

## 0.2.4

- Align the persistent Now/Recents/Favorites/Search bar to the same centered footprint as the player instead of spanning the full browser width.
- Reduce the player footprint another ~9% so the whole control surface fits more comfortably on-screen.
- Tighten vertical spacing while preserving the existing interaction targets and functionality.

## 0.2.3

- Fix the restored bottom navigation so Now, Recents, Favorites, and Search are actually clickable.
- Remove duplicate tab-bar markup and duplicate tab-bar CSS introduced by the 0.2.2 fix.
- Add regression coverage for one tab bar only and working tab navigation wiring.

## 0.2.2

- Restore the persistent Now, Recents, Favorites, and Search navigation bar lost during the HA-card parity redesign.
- Keep navigation above the iPhone safe area while preserving the compact player footprint.

## 0.2.1

- Reduce the standalone Now Playing footprint by about 20% so the complete player fits comfortably within the screen.

## 0.2.0

- Rebuild standalone Now Playing to mirror the Home Assistant Family Music card.
- Add seek/progress, shuffle, repeat, volume nudges, destination picker, and group Speaker Balance.
- Use Music Assistant group volume for grouped destinations while preserving direct MA control.

## 0.1.2

- Keep the speaker picker stable during live polling.
- Add real optimistic mute/unmute control through Music Assistant.

## 0.1.1

- Fix Home Assistant Supervisor Web UI placeholder syntax for App Store discovery.

## 0.1.0

- Initial standalone Family Music PWA.
- Direct authenticated Music Assistant API backend.
- Player selection, Now Playing, Favorites, Recents and Search.
- Play/pause/next/previous and master volume.
- Immediate selection/transport feedback.
- Installable iPhone/iPad PWA.
