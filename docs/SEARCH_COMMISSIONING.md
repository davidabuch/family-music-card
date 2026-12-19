# Search 2.0 commissioning baseline — 2026-12-09

Issue #122. Main 49bcbd35a3d6aabb9a4a4aa77de70e3dbd689d32;
live standalone 0.2.71, MA 2.10.15 started. Version observed via Supervisor,
not runtime commit SHA. Live read-only /api/search provider=all profile=all:
Eagles and The Eagles each returned 40 artists, 40 albums, 38 tracks, 40 playlists,
0 radio, HTTP 200. Repeated projected calls approximately 1.5 and 1.6 seconds
including connector overhead; not a controlled latency benchmark. Both returned
relevant band results alongside unrelated titles and duplicates. Original empty
PWA symptom NOT REPRODUCED. Code inspection: literal pass-through, album default,
literal artist filter. Root cause of historical empty screen remains unconfirmed.

Candidate foundation: tests authored, NOT RUN at creation. CI, browser and HA
candidate acceptance pending. No production changes. No physical playback stimulus.
Full benchmark, provider fusion, typeahead and availability resolution remain pending.

## Additional live evidence (2026-12-09)
David/Apple/Eagles: one artist (Don Henley), 15 albums, 24 tracks, 6 playlists.
David/Spotify/Eagles: zero results. Both Spotify instances were loaded in MA's
providers API; Alexis Apple Music absent. MA 2.10.15 controller source confirms
unique streaming-domain selection precedes explicit instance filtering and library
duplicate suppression occurs even when library is omitted. Direct library search
returned Eagles artist, two albums and two tracks; library+David Apple search
restored the artist. These are demonstrated retrieval defects, independent of the
historical PWA blank-screen report. First CI failed test discovery; repair
1b1e4dda82d56b3b0543820ade40ca76d720fdf9 passed workflow 48473640259.

## Foundation CI and native URI resolution
Candidate b16f6b8aecfce322fc08febd5adb1fe0762b771d passed all checks in workflow
48474157321 (including scoped library restoration regressions). Direct read-only MA
item_by_uri resolved the David Spotify instance's Eagles artist and Hotel California
track and David Apple album to the corresponding library records. MA may normalize
native instance URIs to library objects; this verifies resolution, not account-specific
stream routing or physical playback. Version 0.2.72 is the proposed standalone
commissioning build. Existing HA custom integration version is unchanged.

## 0.2.72 live commissioning
PR #123 merged at 220c802f95c78b6395e93653aecae16b9b658b0b with tree
281530eff0429ae00b6f4b912ae1563ea9880dff equal to tested candidate. All CI green
(run 48474468100). Supervisor and live /api/info and /api/health reported 0.2.72,
19 players. Live Eagles Everyone and David Apple correctly ranked the band first;
David Spotify recovered one artist and one track (Hotel California) from library,
where old search returned zero. The Eagles Everyone returned an unrelated same-name
artist first despite credit evidence for the correct Eagles. FAILED identity gate;
fix-forward on commissioning line. Fleetwood Mak retrieved correct artist but slow
(~8.1 seconds connector wall time) and no Top Result; performance remains pending.
0.2.73 proposed because Supervisor updates remote apps by increasing version.

## 0.2.73 live verification
PR #124 merged e6d921c117ee47ff58c47f483dfc571341bf281a; tested tree
398a73058677a8e35a07f8cb933af4378ced42b9, CI run 48475173837 green.
Supervisor and /api/info and /api/health confirmed 0.2.73, 19 players.
Eagles Everyone: library artist 147; The Eagles Everyone: Spotify artist
0ECwFtbIWEVNwjlrfc6xoL, matching the real band's known library mapping.
David Apple and David Spotify also returned correct artist. Backend identity gate
HA OBSERVED; actual iOS browser and speaker playback not physically commissioned.
Roam unavailable at baseline, other eight native speakers available; no stimulus.

## 0.2.74 design evidence
Live Hotel California metadata: Apple studio ISRC USEE11300195 and Spotify
2013 remaster USEE11300353, both 391s, distinct; Apple and Spotify MTV 1994
ISRC USWWW0202466, both 432s, matching version. Spotify repeats remaster on
multiple compilations. Albums lack Spotify barcodes in observed sample, so
unknown editions remain separate. Never collapse by title alone.

Pre-release metadata probe: matching MTV 1994 ISRC USWWW0202466, 432s, same
version; Apple explicit=null, Spotify explicit=false. MA 2.10.15 Apple parser
sets explicit only when contentRating is present. Added conservative unknown-rating
compatibility and regression tests; no source metadata rewritten.

## 0.2.74 live verification
PR #125 merged f2bd749d05646c53a56560d32e5008d47b09d2d0; tested candidate
0c600e4b4c54b424ac657a59d1478667155aa00d and merge tree
63f125754666261459a81c9b75d072cfc3fc63df matched. CI run 48477172660 green.
Supervisor and live /api/info and /api/health verified 0.2.74, 19 players.
Hotel California Eagles: V2 returned 24 track cards; legacy returned 39 tracks
(separate request, different library inclusion). V2 MTV 1994 recording grouped
Apple Music and Spotify (same ISRC, 432s); 2013 Remaster grouped 10 sources;
studio recording grouped 4. Different live performances and version conflicts
remained separate. Eagles and The Eagles retained correct Top Result; David Spotify
returned correct artist and one track, with existing account completeness warning.
Eagles 33 track cards retained 38 source URIs; The Eagles 32 cards retained 38.
Backend recording grouping HA OBSERVED. Actual iOS source-choice interaction and
physical playback NOT RUN. No playback stimulus or MA configuration changes.

## 0.2.75 latency candidate
Bounded cache, in-flight sharing, search admission, browser abort and timing
metadata implemented. Cold upstream latency and progressive delivery outstanding.
Candidate CI and live measurements pending.

## 0.2.75 live evidence
PR #126 merged 22259e2e0171d85101b45f97e3f951243426f05e, matched tested tree
fd974bf38e0e10381a09a07be2e9901c22b7c922, CI run 48481135533 green. Supervisor,
/api/info and /api/health 0.2.75, 19 players. Five repeated search cache hits
0–1 ms at application; prior queried app misses 7–236 ms, MA possibly warm.
New catalog queries Norah Jones Come Away With Me, Dire Straits Sultans of Swing,
Miles Davis Kind of Blue, Daft Punk Digital Love: origin 6582, 6855, 6847,
6716 ms; MA 6514, 6775, 6775, 6652 ms, respectively. Correct top results all
four. Cold catalog latency FAILED subsecond target, dominated by MA. Connector
wall time not browser latency. Read-only MA library-only Eag returned Eagles and
other local items, confirming supported preview path. No playback stimulus.

## 0.2.76 candidate
Library-only typeahead and progressive full submission implemented. Full catalog
still waits on MA. Candidate CI and live verification pending. iOS browser
interaction and physical playback remain NOT RUN.

## 0.2.76 live evidence
PR #127 merged f1b5bcb99e5d3306bbb2ae853c769ae6ee5f2f8b; tested tree
22ff6696c36b5d9f06cb585bbca5f7908f72799c, CI run 48481780167 green.
Supervisor and /api/info and /api/health confirmed 0.2.76, 19 players.
Library preview Eag/Eagles Everyone 11/7 ms; Eag David Spotify 6 ms,
Kaelah Spotify 6 ms, David Apple 9 ms (origin request_ms). Distinct scoped
native artist IDs returned. Full Eagles and The Eagles correctly ranked;
Hotel California Eagles retained 24 cards and 39 source URIs. Library-only
preview API HA OBSERVED, not actual iPhone interaction. Connector overhead
and typing debounce excluded. Full cold latency remains outstanding.

## 0.2.77 baseline and candidate
0.2.76 Fleetwood Mak: correct candidate but no Top Result, two calls, 208 ms
with warm MA. Beatls: exact unrelated playlist promoted, Beatles retrieved,
6962 ms. Hotel Californa Eagles: expected track retrieved, no Top Result,
14673 ms and two upstream calls. Candidate corrects from existing retrieved
items, preserves original query until explicit selection, adds regressions for
ambiguous names and exact-match protection. CI/live evidence pending.

## 0.2.77 live verification
PR #128 merged b045aaadaff95447f451501efeaad43027e5d968; exact tested tree
fb058677d37d28ed8d13c0a51d182a074dccd3af matched; CI 48482973441 green.
/api/info and /api/health confirmed 0.2.77, 19 players. All five live full
searches returned expected Top Result: Fleetwood Mak -> Fleetwood Mac;
Beatls -> The Beatles; Hotel Californa Eagles -> Eagles Hotel California;
Eagles and The Eagles -> correct band, no correction. Each used one MA call.
Warm MA origin 90–147 ms. Candidate-backed correction HA OBSERVED, not full
25-case typo benchmark or actual iOS interaction. No playback stimulus.

## 0.2.78 candidate
Inspected queue-based recents and provider-scoped favorites. Queue history
cannot prove individual identity; no use of shared history or inferred favorites.
Opt-in local selection counters and relevance-tier tie-breaker implemented.
CI and live asset/metadata verification pending; actual browser opt-in and
physical playback remain NOT RUN. No preference data collected by commissioning.

## 0.2.78 live verification
PR #129 merged 6db59fd257442cfc1aac3d79f9b2257959a2e37e; tested tree
3a1a0a0753a012deb2588bcc16a6c9b63750140a matched, CI 48483518766 green.
/api/info and /api/health confirmed 0.2.78, 19 players. Live Eagles and The
Eagles retained correct Top Result and relevance 110 for artist-related tracks.
Hotel Californa Eagles retained correct track/suggestion, relevance 120 and
consolidated source counts. Eag library preview 8 ms at origin. Backend relevance
HA OBSERVED; opt-in UI, actual selection recording and device-local preference
behavior CODE TESTED/CI GREEN, not physically commissioned. No music played or
preference data collected. Full cold catalog latency and profile-specific catalog
completeness remain unresolved. The full 150-case acceptance benchmark is pending.

## 0.2.79 benchmark-driven candidate
PR #130 synthetic 95-case relevance benchmark: baseline failed aliases 17/20
and combined 21/25. Generic alias/phrase changes produced 25/25 exact, 20/20
aliases, 24/25 typos, 25/25 combined (CI 48484274626 Python passed; Ruff
fixture-line failure repaired). Proposed release 0.2.79; final CI and HA
verification pending. No production promotion of failing candidate.

## 0.2.79 release gate
PR #130 merged b94099320287d994f1a3aa6936e698ef98d55962; tested tree
199be686cf955cff7058b84ca50595e4644276cc matched. CI 48484528733 green.
Oliver's Room actively playing; app-only update deferred to avoid interrupting
bedtime playback. Production remained 0.2.78 at this check. No live alias
commissioning yet.

## 0.2.80 availability candidate
Read-only MA library search returned Sleeping Baby Lullabies Vol.III,
library://album/2066, Apple mapping l.JXomtau, available=true; top-level
available absent. Earlier observed playback failure and missing Apple catalog
page do not agree with the saved mapping. Do not mark it permanently removed
based on the mapping or an empty query. New evidence labels preserve item and
source identities; no extra upstream probe or playback stimulus. Independent
55-case acceptance tranche added; final CI and live tests pending.

## 0.2.80 release gate
PR #131 merged ef5453977c0f90f0edf0bcc064f943fc3e016e0f; tested tree
4f5fabef55c2cd3834f8da6a31146ef21c640dd8 matched, CI 48485664823 green.
149/150 deterministic cases passed, all category gates met; 260 pytest tests,
16 subtests passed. Deployment deferred during active Oliver/Alexis playback.

## 0.2.81 mobile commissioning candidate
User iPhone screenshot showed filter rows and advanced settings occupying the
available space above the keyboard and obscuring functioning library previews.
Reorganized controls into compact header and collapsed filters, nested settings,
visual viewport fit and independent scrolling results. Corrected reset button
provider selector collision. WebKit simulated reduced-viewport and frontend
regressions added. CI, actual iPhone confirmation and live deployment pending.

## 0.2.81 mobile release
PR #132 merged 4a9e5a60c571f025b8488c69b2408f4a184b2f51, tested tree
 a8395d9b81c1dbb0ae43a1f990600a339d713a20 matched, CI 48487324149 green.
WebKit simulated reduced viewport at 320/390 px passed; live 0.2.81 app healthy,
19 players; user confirmed improved actual iPhone layout. No physical playback
stimulus. 0.2.79/80 included in deployed build.

## 0.2.82 progressive candidate
Read MA 2.10.15 controller: independent providers selection supported, global
search gathers all provider coroutines, deduplicates against library and omits
failed responses. Live Joni Mitchell A Case of You read-only source probe:
library empty, Apple 25 tracks, Spotify 40 tracks. Connector parallel call wall
times were identical (~12.4s); not independent source latency evidence. Implemented
NDJSON stream, bounded worker/admission, source states and stable final fusion.
Scope initially Everyone/All services ordinary explicit full search only. Named
account completeness still unresolved. Exact candidate CI, live source timing
and actual PWA interaction pending; no production changes or playback stimulus.

## 0.2.82 live evidence
PR #133 merged 3d4614e01e365bcd846c1af360b02f2a841924e9, exact tested tree
 a8731a1b8f97caa3c825fc0897e9298bbaedec03, CI 48569015032 green. App 0.2.82
healthy, 19 players. New Fleetwood Mac and Carole King combined searches showed
correct Apple snapshot at 292/294ms; final at 6887/6958ms, Spotify upstream
6628/6673ms. Origin timings, not phone display timing. User reports improvement.

## 0.2.83 baseline and candidate
User reported typing Beatles returned only two album choices. Live library
preview returned The Beatles 1 and Past Masters Vols. 1 & 2, 2 albums; ordinary
full API returned 40 albums and 39 tracks, including Abbey Road and Revolver.
Live progressive endpoint returned both remote sources and correct final artist.
Cause: explicit-only catalog expansion, plus overview cap of six per category.
Implemented automatic debounced expansion and See all category access. No new
provider/account configuration. CI, deployment and actual phone validation pending.

## 0.2.83 release
PR #134 merged 56ef4c6fef1b9c2a94f131ec4eb719d7e846c88a; exact tree
98ca4e8ad57e34628e5dd4e1192e2633e917be84; CI 48572338088 green. App updated
idle, 19 players; Beatles library 2 albums (9ms), full 40 album cards and
39 tracks (89ms warm). Actual auto expansion on iPhone not independently observed.

## 0.2.84 candidate
User requests clear-text X and browse album/song before playing. Live MA
Apple search summary for Here Comes the Sun 1441164589 contains name-based
album URI; full item returns actual Abbey Road Remastered 1441164426.
Spotify full item 6dGnYIeXmHdcikdzNNDMm2 returns album 0ETFjACtuP2ADo6LFhL6HN.
Live album_tracks probe returned 17 Abbey Road 2019 Mix tracks and 27 shared
Beatles 1 library tracks (some flagged unavailable). New read-only detail
endpoint verifies selected account and album identity before offering play;
no title guess or queue mutation. Added scoped unit and WebKit regression
coverage. CI, deployment and actual iPhone confirmation pending.

## 0.2.84 release
PR #135 merged ffd7f46506e8e22170375b8644b0c31fe54f785e, tree
b29e65ce5e71aff87251e8d70e1cf898f8dea608; CI 48579315641 green. App deployed
idle; 19 players. Live Apple Abbey Road 2019 Mix 17 tracks, Apple song
18 Remastered tracks with selected song, Spotify 17 tracks with selected song;
shared Beatles 1 27 returned tracks, 18 reported unavailable. No play stimulus.

## 0.2.85 artist catalog candidate
Native read-only MA Beatles probe: Spotify artist 3WrFJ7ztbogyGnTHbHJFl2,
42 albums and 10 top tracks; Apple artist 136975, 74 albums and 10 top tracks.
Shared artist library/40 maps Apple David and Alexis to 136975; another
name-only Apple mapping is not a valid catalog ID. Native Apple credits may
use name pseudo-URIs. Implemented verified source selection and native artist
relations, nested review and album category grouping. Completeness and actual
playback unverified. CI/deployment/live acceptance pending.

## 0.2.85 live verification
PR #136 main 2a7ae9d95cc6b6a37a3b291d54cbf2945318f7bc; PR CI 48581303601 and main CI 48581648958 successful. Live version 0.2.85 healthy, 19 players. Beatles Apple 74 albums/10 songs, Spotify 42/10, library 2/10. Abbey Road 2019 Mix 17 tracks, In My Life parent Rubber Soul 15 tracks. Alexis account disconnected per owner; repair deferred. Physical iPhone and playback NOT RUN.

## 0.2.86 candidate
Bounded native similar-track discovery through existing authenticated backend. Direct MA websocket requires authentication; live endpoint compatibility and recommendations remain unverified. No credential changes or playback.

## 0.2.86 release and live verification
PR #137 exact head 8bc426c492b84196680e34638d2f3fb37f2ace4a CI 48589340628 success; squash main 735149bce509256968822c9c57d9082204d8e74b CI 48589801737 success. Seven changed application and regression file blobs match. Supervisor and /api/info, /api/health, app.js, index asset reference and service-worker.js all 0.2.86; 19 players. No active playback; paused room preserved. Native Spotify Here Comes The Sun 25 same-source recommendations. Apple In My Life, Here Comes the Sun, Hey Jude, and All You Need Is Love (shared-library seed with explicit source) each returned one accepted recommendation; cause of limited breadth unverified. Foreign account and unlinked catalog requests rejected. No playback or credential changes. Actual iPhone and physical playback NOT RUN. Evidence also recorded in PR #137 comment 7592477719.

## 0.2.87 candidate
Generalize explicit discovery to exact related artists using documented Apple native similar_artists API. Spotify unsupported, no substitution. Existing song discovery contract preserved. Native installed API and real artist results pending; no new credentials or playback stimulus.

## 0.2.87 release
PR #138 exact corrected head df01d6671694ad330bc71205cc40e14259124bfc CI 48591540378 green; main 870715b38d4c10fa40771bb27cd3b9fd207bda88 CI 48591923730 green. App and test blobs matched. Supervisor, health/info, frontend assets and worker 0.2.87, 19 players. Apple Beatles 10 similar artists, shared explicit Apple source same 10, Spotify unsupported without fallback. Beach Boys 98 albums, 10 top tracks, 10 related artists. Spotify track discovery retained 25. Paused room preserved; no playback. PR #138 comment 7592752968 records live evidence. Actual iPhone NOT RUN.

## 0.2.88 candidate
Narrow conversational relation grammar, original input and literal fallback, seed-only catalog retrieval, explicit seed and source selection, automatic read-only discovery after verified selection. Node and WebKit regression tests. CI, deploy and live path verification pending.

## 0.2.88 release
PR #139 head 2b3599387f5716168ff479b99c036a8f522dffd6 CI 48593563876 success (294 tests, 16 subtests, frontend and WebKit); exact main 2a495009930f20253b228ea8b7b856ad308f468a CI 48593944054 success; eight app/test blobs matched. Supervisor and runtime assets 0.2.88, 19 players. Eagles correct shared artist, explicit Apple source 9 verified related artists (limited); Hotel California top three Eagles recordings, shared remaster explicit Spotify source 25 songs. Read-only API equivalents and fixture WebKit separate from actual iPhone NOT RUN. PR #139 comment 7593054064. Paused room unchanged; no playback or credential changes.

## 0.2.89 candidate
Artist album-era grammar and validated server-side filtering. Live preflight confirms Apple Eagles 20 artist album entries with integer reported years, including 1970s albums, distinct deluxe editions, later compilations and an explicitly Single version classified as album. No original recording-year claim. Shared artist requires explicit catalog; no top-song request. Exact range and candidate evidence counts verified in tests; CI, deployment and live era API pending.

## 0.2.89 release
PR #140 corrected head 2dc4000f582031d63a6973a6a4b4a46de8e0e887 CI 48596192341 green (304 Python tests, 16 subtests, Node and WebKit); exact main 0b405a2bc49bc28db9bbb1f8e2e72923d309b5bf CI 48596523131 green; eight app/test blob identities matched. Supervisor/runtime/index/JS/worker 0.2.89, 19 players. Live era results: shared Eagles explicit source selection; Apple David 9/20 albums in 1970–1979, Spotify David 8/16; Apple Beatles 1969 6/74; Eagles 1900 zero, successful catalog listing. No top tracks in era responses; nested exact Hotel California expanded album 19 tracks; Spotify related song regression 25. Invalid period and foreign account refused. PR #140 comment 7593401278. Original album year may differ from edition year. Paused room preserved, actual iPhone/physical playback NOT RUN.

## 0.2.90 candidate
Native MA genre documentation and the installed MA frontend show genre library listing and integer genre-filtered media listing capabilities. The genre taxonomy is shared-library only, not all remote catalog music. Candidate adds exact verified genre choices, bounded library item listing and genre/era album filtering; no scope widening or playback. Installed backend schema and live genre coverage must be demonstrated after CI and safe deployment. No direct credential extraction. Mood/context deferred pending evidence.

## 0.2.90 commissioning and 0.2.91 fix-forward
PR #141 head a66fffb63c1932a881e2fa9464e8f0b204358d32 CI 48600217053 success (311 Python tests, 16 subtests, Node and WebKit); main cd842ec8f7977e7b42b7e26961c16a9b818d236b CI 48600533349 finalized success; eight app/test blobs matched. Installed 0.2.90, healthy 19 players, JS/index/worker verified, Oliver paused session preserved. Live classic rock, jazz, rock, acoustic folk and blues all returned no verified choices. Exact upstream MA server 2.10.15 tag music_assistant/controllers/music/media/genres.py confirms music/general taxonomy stored as NULL and explicitly selected by content_type=music. Candidate incorrectly excluded returned null taxonomy. Fix-forward 0.2.91 accepts null or explicit music, rejects conflicting spoken-word metadata, retains strict library identity, records received/rejected/verified counts, distinguishes unverified from truly empty listings. Live result breadth still requires verification; no taxonomy writes or credential changes.

## 0.2.91 release
PR #142 head df4c14656c5a02753577f114a8c0647ef43649d3 CI 48611006488 green (312 Python tests,16 subtests,Node/WebKit); main e3dab607e6041b0a445fab210c0b6dfa91b64f7c CI 48614392224 green; seven app/test blobs matched. Supervisor/runtime/index/JS/worker 0.2.91,19 players. Actual native genre taxonomy accepts NULL: classic rock maps to broad Rock; jazz 14 choices, exact Jazz 69 songs/8 artists; blues 10 albums; Rock 1970s 8/200 scanned (29 unknown,154 outside,9 other); acoustic folk genuinely zero raw rows. Invalid genre and named scope rejected; exact Hotel California album review 9 tracks. PR #142 comment 7596059926. No playback or credential changes; paused room preserved. Actual iPhone NOT RUN.

## 0.2.92 candidate
Exact MA 2.10.15 source confirms Spotify native categories path (global session availability may vary) and Apple personal station browse. Candidate explicit source choices, verified category and playlist mappings, contextual name evidence only, separate review and playback action. No unrelated-account fetch, inferred mood or credentials changes. Live native schema/results and CI remain commissioning gates.

## 0.2.92 release
PR #143 corrected head 8896a6309d9f4b180960ceca03087d076ab0178e CI 48618454766 green; exact main 530b82dec9c05af9ea3efe61d0ed6b9783f0f1e5 CI 48618706717 green (316 Python tests,16 subtests,Node/WebKit); nine app/test/workflow blobs matched. Original mobile install stalled; workflow split pinned package/browser setup with bounded retries/timeouts, no test relaxation. HA 0.2.92 health/info/index/JS/worker verified, 19 players. Spotify David/Kaelah 50 categories each, David Jazz 45 playlists/32 name matches, Chill 48/4; Kaelah Party 44/12. Apple David 14 exact-source personal station playlists, no dinner-jazz title matches. Foreign account and fabricated category rejected, incompatible scope explicit, shared Jazz 69 tracks. Read-only probes; Oliver paused unchanged; physical iPhone and playback NOT RUN. PR #143 comment 7596612173.

## 0.2.93 candidate
Baseline live category names gathered on 0.2.92: Jazz contains Easy Jazz, Smooth Jazz Chill, Jazzy Christmas Dinner and unrelated titles; Party includes Dance Party and Party Hits; Sleep includes Deep Sleep and Sweet Lullabies. Existing literal word overlap misses alias evidence. Candidate complete-phrase facets, bounded lexical aliases, coverage ranking and explanation without changing provider reads or identities. CI and live relevance pending; no musical suitability or physical commissioning claim.

## 0.2.93 release
PR #144 corrected head 49ca13560265b151466a303d5564f9b975f5f3d2 CI 48621407767 green (366 Python tests,16 subtests, Ruff/Node/WebKit); exact main b654c3b5da6cbe2fd1d858d1748aa6d83ce6b6d3 CI 48621687545 green; ten app/test blobs matched. Supervisor/runtime/index/JS/worker 0.2.93,19 players. Initial test loader import corrected. Live David Spotify Jazz 45: 4 two-facet,41 one-facet,0 three-facet; Chill 48:5 two-facet,43 one-facet,0 three-facet. Party 44 one-facet, upbeat unconfirmed; Sleep 38 bedtime name evidence. Apple David 14 stations, zero dinner-jazz facets. Negative request unsupported; year+context name_only. PR #144 comment 7597044235. No playback/credential changes, paused room preserved, actual iPhone NOT RUN.

## 0.2.94 candidate
Combined same-account native category retrieval and exact-URI deduplication; per-category provenance and bounded request/return limits. Baseline live Jazz and Chill lists show complementary candidates and overlapping identities; no all-facet matches in either single list. Candidate must verify actual union and evidence independently after CI and safe deployment. Apple and manual category regressions; no physical playback or account modifications.

## 0.2.94 release
PR #145 head a6bfff4026bde0cfec4376a82aed3526521ef13f CI 48623456948 green (370 Python tests,16 subtests,Ruff/Node/WebKit); main 4491662d3d3fea96b82c570d7b6bb618d8ab85dd CI 48623835850 green; ten app/test blobs matched. Supervisor/runtime/index/JS/worker 0.2.94,19 players. Independent 0.2.93 Jazz/Chill baseline 45+48=90 exact-URI unique,3 overlaps,9 two-facet/81 one-facet/0 three-facet. 0.2.94 reproduced exact union and provenance. Party44, Sleep38; manual Jazz45 and Apple stations14 unchanged; account/unsupported/conflicting request checks passed. PR #145 comment 7597288345. Actual iPhone and playback NOT RUN; Oliver paused preserved.

## 0.2.95 candidate
Exact MA 2.10.15 music/search controller deduplicates streaming domain instances before instance filter; internal library search suppresses mapped results and soft failures may yield incomplete data. Existing live search probes: David Spotify original and dinner jazz returned zero playlists; David Apple original returned 25; Kaelah Spotify dinner jazz returned 40 with exact native mappings. These are existing global search observations, not proof of new playlist-only endpoint coverage. Candidate explicit wider catalog search exact source only, original plus one alternate, title-only evidence and query provenance, separate curated snapshot. No cross-account fallback or library reconstruction. Live exact endpoint acceptance pending.

## 0.2.95 release
PR #146 head 0b32574da1dc24cc43c29b8c820f13040d9c6b24 CI 48625704245 green after failed WebKit installation job retry (375 Python tests,16 subtests,Ruff/Node/WebKit); main 640c6e59cfcc9b0f10093ed23e723ce8ce80da56 CI 48626758271 green; nine app/test blobs match. Supervisor/runtime/index/JS/worker 0.2.95,19 players. David Apple dinner jazz catalog 35 unique:1 three-facet,7 two,14 one,13 zero. Kaelah Spotify20:4 three-facet,6 two,9 one,1 zero; alternate skipped sufficient. David Spotify0 unconfirmed due native instance filtering. Apple bedtime20 (11 title evidence). David curated90 and stations14 unchanged; invalid/foreign scope refused. PR #146 comment 7597685341. No credentials or playback changes; Oliver paused; actual iPhone/audio NOT RUN.

## 0.2.96 candidate
Exact MA 2.10.15 Apple album parser exposes year and metadata.genres from catalog; native similar artists available on Apple, not Spotify. Existing live David Apple seed search the Eagles returned Eagles and several distinct same-name artists; explicit identity selection required. Candidate bounded compound planner, native relation and album metadata, shared-library genre era path, missing mood/occasion explicit. CI and live compound results pending. No musical suitability claim, no physical playback or credential modifications.

## 0.2.97 candidate
0.2.96 deployed and health/info/index/worker verified, 19 players. Direct read-only compound plan calls rejected three ordinary formulations: genre + era + dinner party, genre + era + quiet evening, and explicit albums by similar artists + era. Root cause: trailing-period/artist-only grammar and incomplete occasion vocabulary, plus frontend route restrictions. Candidate handles bounded clause order, explicit related albums without invented genre, and intact compound occasions. Regression, CI, deployment and live end-to-end evidence pending; no playback or credential changes.

## 0.2.97 release and 0.2.98 candidate
PR #148 head 94830f22459495d045103350cd4b3d67d4955b92 CI 48632530967 green; main 2d71943ad38e99bc5f8c63c247ba2308591036e1 CI 48633137296 green; identical tree 416bd89544beb4539daa3e063345e93ae4e45910; 412 pytest,16 subtests,Ruff/Node/WebKit. HA 0.2.97 health/info/index/JS/worker,19 players idle. Three prior rejected formulations now structured. Rock taxonomy 8/200 era albums, narrower genre and occasion unconfirmed; Jazz 0/19 (5 unknown,13 outside,1 other). Exact David Apple Eagles returned 9 related artists,24 albums with era/relation evidence from first 3 artists. PR #148 comment 7598561943. No physical playback or actual iPhone. Remaining gap: library-only genre/era coverage. Existing live Apple catalog search for classic rock/jazz retrieved albums outside the shared library, but normalized ordinary search does not expose year or genre. Exact installed MA 2.10.15 Apple media.search uses parse_album with release year and genreNames; Spotify parser uses release_date and genres when present. Candidate extends existing planner with explicit source selection and bounded native album-only search, filters reported year/type and ranks native genre metadata, no inferred context or fallback. CI and live native coverage pending.

## 0.2.98 release and 0.2.99 candidate
PR #149 head b8d3167e2764c09d536272f72d2d54545a138505 CI 48634366928 green; main e605604f648629e15292fa68e1755782d594860d CI 48634682046 green; identical tree 8e8cdf92c87c62142438cc439aae5b0bea6fd472; 415 tests,16 subtests. Live 0.2.98 all runtime assets,19 players idle. David Apple classic rock 1970s 11 era albums, Kaelah Spotify 1; jazz 1960s Apple 3 (one exact Jazz label), Kaelah Spotify 8 (album genres absent), shared library zero, David Spotify zero. Related Eagles 9 artists/24 albums, correct ordinary top result and Led Zeppelin IV detail 8 tracks. PR #149 comment 7598777562. Live 0.2.98 ordinary search preflight: Apple jazz albums 1960s retrieved A Love Supreme and Getz/Gilberto among others, Spotify jazz year:1960-1969 retrieved Waltz For Debby and Jazz Samba among others. These are retrieval observations, not verified new planner results. Spotify docs confirm year filter supports albums, genre field does not; installed MA source passes query to provider. Candidate adds bounded provider-aware terms, separate broader genre support and exact seed ranking with shared-library mapping tie-break. CI/live candidate and actual phone/audio pending.

## 0.2.99 release and 0.2.100 fix-forward candidate
PR #150 corrected head 7e6bffb4f498654b3b245be479f4bf88ddab8b63 CI 48646055363 green; main 2eb5411ad860d46e74b88b10ce9f8e459cd1b3aa CI 48646424469 green; identical tree 8107b0548795168be537a0d39bb5d7d5c1dddd8c; 425 pytest,16 subtests,78 Node tests,WebKit. Initial candidate two mis-targeted deadline test assertions repaired. Live 0.2.99 health/info/index/JS/worker,19 players idle. Jazz 1960s Apple 5 (3 exact genre+era), Kaelah Spotify 22 vs 8 (year filter 18/20 eligible, zero outside era), classic rock Apple 11 with broad Rock evidence, Spotify 6 vs 1. Related Eagles 9 artists/24 albums; correct seed remained fifth (no shared library mapping returned for original phrase). Ordinary scoped David Apple Search 2.0 'the Eagles' ranks actual Eagles first; native album/song credits are often same-account name pseudo-URIs. PR #150 comment 7600374031. Candidate reuses Search 2.0 rank with scoped parent and credit filters and no correction/automatic seed. CI and live verification pending; actual iPhone and playback NOT RUN.

## 0.2.100 release and Phase 1 initial live audit (2026-12-10)
PR #151 head 40adbfbd76dafbbabe9302b6019b53c3988e6f82 CI 48647292609 green; main 05208f8892f2a89d9b9148da871ee45072be2722 CI 48647729551 green; 427 Python,16 subtests,78 Node,WebKit. Live production 0.2.100 with 19 idle players. Correct Eagles first of six; Fleetwood Mac and Miles Davis first; 24 related era albums. PR #151 comment 7600544171. New 60-case production read-only audit recorded in docs/SEARCH_LIVE_AUDIT_2026-12-10.md. Main findings: 10/18 intended ordinary top matches, Apple credit placeholders in two relation seed lists, one recommendation per tested Apple track, poor shared genre taxonomy/coverage, title-grounded playlist context, missing album mood/occasion evidence, narrow grammar. Candidate 0.2.101 corrects weak same-name media collisions and recognized Apple name-only artist stubs. CI, deployment and live replay pending. No physical phone/audio test.

## 0.2.101 live replay and 0.2.102 candidate
PR #152 head 37b4a79c16286cbd33731ce2186facba161f698e CI 48651635806 green; main 7d2fcb6675005191e47b46d8a98f4189625fcc65 CI 48651909170 green; identical tree 293d86328889cefbdc97a744bf1963dc97665fca. 432 Python,16 subtests,78 Node/WebKit. Live 0.2.101 14/18 ordinary intended top (vs 10/18), all original passes; Fleetwood Mac/Radiohead native first, 10/8 relationships. PR #152 comment 7601210907. Preflight remaining collisions: Jazz Classics 15 distinct credited titles one service, Today's Top Hits 12 one service; exact playlist names on both services. Aba actual literal artists exist, alternative ABBA native artists and 12 distinct titles across two services; Michael Jakson literal artist unsupported, Michael Jackson native artists and 46 distinct titles across two services. Candidate 0.2.102 adds explicit media qualifier, service curator-label hint, two-service playlist comparison and conservative alternate spelling. No claim of confirmed curator labels or production success until actual replay. Actual iPhone/audio pending.

## 0.2.102 live replay and 0.2.103 candidate
PR #153 final head ac82574a5534f623b414b524b6915967ea64aab4 CI 48655210567 green; main 90b50a3dcfe064d2b5490060dd4c3ea14d3ffda0 CI 48655474052 green; identical tree b54a20222d728bc0ed07dd7cca3b5d89756d329d. 438 Python,16 subtests,79 Node,WebKit. Initial E501 lint fixed. Live 0.2.102: 17/18 intended ordinary top vs 10/18 initial and 14/18 0.2.101; Aba literal retained with optional ABBA; Jazz Classics/Today's Top Hits playlists and Michael Jackson first; all original passes retained. Explicit prefix/suffix/colon requests correct media only; David Apple 21 playlist results with no foreign service. Compound Eagles first unchanged. 19 idle players. PR #153 comment 7601685295. Next audit gap: pure genre path limited to shared taxonomy, Classical returned unrelated pop/rock tracks, Folk 1960s and bossa nova empty. MA 2.10.15 Apple parsers preserve genres on artist/album/track; Spotify on artist/album when present, not track. Candidate 0.2.103 adds explicit native account choices to existing genre route, shared bounded catalog retrieval, per-item library/native evidence and counts. Candidate CI, live genre replays, actual iPhone/audio pending.

## 0.2.103 live replay and 0.2.104 candidate
PR #154 final head e489c093f852f8d34c6c1fc7329f5546c7e1e1f0 CI 48657005950 green; main d8eef87c21c576052596f976455bb550ced0b10b CI 48657336468 green, identical tree a61f7b55254c5cf6bf76c4a6b25a02733fd19a0a. 444 Python,16 subtests,80 Node,WebKit; two initial Ruff import errors fixed. Live native genres and library item metadata replay recorded PR #154 comment 7601960572; classical library 24 exact item labels now first, reggae Apple 36/38 exact, bossa nova Apple 14/34 exact vs zero library candidates; Spotify album/track metadata gaps remain. 19 idle players. Four live Apple song seeds on 0.2.103 still return one direct recommendation each: Hotel California (635770202, linked library artist 147), Dreams (202272624, linked library artist 180), Billie Jean (269573364, native artist 32940), Take Five (157427932, native artist 545242). Upstream tagged source confirms one cached station batch and native related-artist/top-track capabilities. Candidate 0.2.104 adds bounded, clearly separate related-artist song discovery, not invented direct similarity. CI, live replay, actual iPhone/audio pending.

## 0.2.104 replay and 0.2.105 candidate
PR #155 head 66a279fb569dd7fc3d306fd78c3be328220a213f CI 48685585704; main 42d58212efeacc9907c7f88956433a89af12e299 CI 48685844087 green, identical tree 822eda7242aa72d2d2a3137e5a97cfd9697788cb. 450 Python,16 subtests,81 frontend,WebKit/Ruff. HA app-only 0.2.104 live, 19 players idle. Apple Hotel California, Dreams, Billie Jean, Take Five each 1 direct +12 additional across four artists; Spotify all four retain 25 direct. PR #155 comment 7605923295. Seasonal top-track bias in Dreams/Billie Jean and repeated Take Five title identified. Candidate 0.2.105 adds bounded contextual ranking/exclusions; no claim of live resolution until replay. Actual iPhone and audio pending.

## 0.2.106 follow-up candidate
Original #156 merged as 0.2.105 at 3454db78712b12f11bfc9da8d8829c446810698f, tree 18dcd0512b32bd0850d7ab5b090f19c70d7114ef, head 6a7baafba8d67a374e804177b31d48e120029cb6. Its prior CI 48686517250 passed. Overlapping #157 was closed; consolidation commit e136f7c58b3af84afa7bfe2ea239938551ef94a3 was not part of the merged release. Preserve actual 0.2.105 seasonal fix and add explicit genre hierarchy, distinct evidence counts, family-affinity ranking and broader title diversity as 0.2.106. Fresh candidate/main CI and live replay required. Physical iPhone/audio NOT RUN.

Live 0.2.105 intermediate replay: four Apple seeds each retain one direct plus 12 supplemental songs. Dreams and Billie Jean seasonal drift removed; Take Five seed-title excluded and Oscar Peterson replaces Fred Mollin. Remaining equivalent title spellings Strange Meadowlark / Strange Meadow Lark motivate compact normalized title comparison in supplemental diversity. Restore original context regression with distinct synthetic titles and new diversity assertions.


## 0.2.106 live replay and 0.2.107 candidate (2026-12-10)

Main 34deee9d5a34e2510979a47ecf54a0f90c5f5f9c; post-merge Validate green.
Supervisor and /api/info and /api/health verified 0.2.106; MA 2.10.16 running,
18 visible players (previously 19), Oliver's Room playing. No playback or configuration
changes. Apple seeds 635770202, 202272624, 269573364, 157427932 each returned one
direct plus 12 supplemental tracks, four related artists, all 48 supplemental
genre-family overlap flags true; 19 seasonal and six repeated-title candidates
excluded in aggregate. Native David Apple genre replay: Soul artists 36 (14
broader, 22 unconfirmed), Jazz tracks 33 (10 exact, 23 unconfirmed), Classic Rock
albums 38 (32 broader, six unconfirmed), Classical tracks 35 (22 exact, 13
unconfirmed), Bossa Nova tracks 34 (14 exact, 20 unconfirmed). No observed
subgenre-only sample; deterministic tests cover explicit hierarchy. This is
metadata, not acoustic evidence. Spotify comparison and actual iPhone/audio remain
pending. Candidate addresses conversational period/phrase and related-track gaps;
CI and deployment/live replay pending. Defer disruptive update during bedtime playback.


## 0.2.107 release and 0.2.108 candidate (2026-12-11)

PR #159 final head 7819344f4d86341b775345a56b20bf605f395986 CI 48721511876
success; main 7a22dba9ac92aa8349ba56d647cf8020d0e370b9 CI 48721694629 success,
identical tree 8c86d9dde04b28856b6da1d14fae3fa9ddd6cbec. 471 Python +16 subtests,
83 frontend, Ruff, WebKit; original benchmark preserved. Two lint errors and
one obsolete shorthand refusal assertion corrected, with positive shorthand
tests. Supervisor and live info/health confirm 0.2.107 already installed, 18
players idle; no new update performed in this session. N01–N03 still refuse
conflicting/unsupported constraints. N04 exact Eagles seed 1053549 returns 40
verified tracks with related-artist and album-edition period evidence (Fleetwood
Mac 20, Doobie Brothers 20, Don Henley zero). N05–N07 parse correctly; native
David Apple album retrieval respectively 3 pop-label 1980s albums, 10 1990s
albums with broader rock evidence, and zero dinner-party 1970s albums. Mood and
occasion remain unconfirmed. N08 is a browser relation refinement rather than
a compound API route; direct planner remains unsupported, frontend test passed;
actual phone not run. Prior live 0.2.106 Spotify 4 seeds retain 25 each, no
foreign URI or supplemental results. Context replay C01/C03/C05/C07 unchanged
35/26/31/27, with 1/0/0/7 fully name-evidenced; Kaelah Spotify C02/C04/C06/C08
returned zero on that replay, unresolved account coverage. New candidate offers
explicit playlist path for combined context-era requests, conservative title
period evidence, seasonal/period demotion and bounded soft/gentle title aliases.
No credentials, MA settings or playback mutations. CI and live replay pending.


## 0.2.108 release and 0.2.109 candidate (2026-12-11)

PR #160 head 786655342e52075deff4b9e330bf9f63b76b11d6 CI 48889046523
success; main 869754bf11bf83626190735041b806fbea023c59 CI 48889358817 success,
identical tree fc71b86555bf259aab435e5ec0ce78bf9e3b3864. 475 Python +16 subtests,
84 frontend, Ruff, WebKit. Initial era tie-break test corrected in implementation.
Supervisor app-only update while 18 players idle; /api/info, /api/health, index,
JS and worker confirmed 0.2.108. Live playlist mode N05 43 candidates/17 period
title evidence/9 conflicts, N06 35/20/15, N07 46/6/5; all three zero complete
facets and zero foreign results. Title evidence only. Compared with album
counts 3/10/0. Original E01–E18 replay 0.2.107 17 intended top, Aba preserved
with ABBA suggestion. R01–R04 counts 9/10/10/8, all exact David Apple; R05–R08
1+12 each. Shared G01–G08 counts 69/8/0/100/37/14/8/0; exact evidence
69/0/0/24/14/14/5/0; G02 eight broader, G05 23 broader, G07 three broader.
P01–P06 native album replay 11/0/2/0/2/0. Kaelah's exact Spotify catalog returns
empty, but category browse has 50 categories; C04 combined 75 candidates,
C06 45, C08 84 with six full facets; C02 no matching category combination.
Verified MA 2.10.16 tagged controller.py search lines 507–530 and
get_unique_providers lines 2083–2108: global search deduplicates streaming
domains before applying instance filter. Account browse succeeds; no account
substitution or credential changes. Upstream Apple parsers.py lines 344–345
sets metadata.description; Spotify parsers.py 198–230 does not set playlist
description. Candidate adds bounded same-source description evidence without
extra calls or transmitting raw descriptions. CI/live verification pending.
Actual iPhone and audio not run.


## Phase 2 multi-account baseline (2026-12-11)

Owner reports representative actual iPhone and playback acceptance passed;
issue #122 comment 7644348436. MA 2.10.16, Family Music 0.2.109. Alexis Apple
loaded at 14:39 after prior storefront authentication failure; 14/14 exact
account stations returned. Live Fleetwood Mac named ordinary searches
artists/albums/tracks/playlists: David Apple 2/17/38/1, Alexis Apple 1/4/29/0,
David Spotify 40/37/17/40, Kaelah Spotify 1/1/1/0. All top results correct
and exact account mappings. Native relaxing jazz for dinner catalog:
David Apple 35, Alexis Apple 0, David Spotify 20, Kaelah Spotify 0, all
nonempty results exact source. Official upstream PR #7848 merged Nov 25;
tagged controller.py confirms requested_instances in 2.11.0rc6 but not
stable 2.10.16. No MA upgrade or user/credential mutation. Direct MA admin
proxy read returned HTTP 401; no credential retrieval or impersonation.
Additional independently reproduced defect: public Spotify Dreams track link
returned David Spotify URI under both Alexis Apple and Kaelah Spotify scope.
This was a public catalog track, not evidence of private media exposure.
Candidate 0.2.110 validates returned account/service, requires mapping
evidence for domain-only URIs, rejects mismatched explicit links and disables
reference-text fallback. Candidate CI and live replay pending. Full catalog
parity remains dependent on upstream stable fix; issue #89 is separate
authentication work.


## Phase 2 performance baseline and 0.2.111 candidate

0.2.110 PR #162 postmerge CI 48931426494 success, main
a8052220eb703407ebcdb6ad7ab77c207d678622. App-only update while 18 visible
players idle. Runtime info/health and index/JS/service worker verify 0.2.110.
Both search engines now block public Spotify Dreams link under Alexis Apple
and Alexis All, exclude David URI under Kaelah Spotify, return exact own
track under David Spotify. Fleetwood Mac counts unchanged across four accounts
(2/17/38/1, 1/4/29/0, 40/37/17/40, 1/1/1/0), zero foreign native URIs.
Fresh per-service David searches at limit 40: Apple Sultans of Swing Dire
Straits 266ms (MA 247ms), A Whiter Shade of Pale Procol Harum 215ms (190ms);
Spotify Baker Street Gerry Rafferty 6628ms (6524ms), Year of the Cat Al Stewart
6689ms (6576ms). Upstream tagged 2.10.16 Spotify provider.py 463ff uses
serial ten-item pages, Apple media.py search one request capped at 25.
Candidate extends existing progressive route to named dual-service profile,
without reducing requested result cap or introducing extra preview pages.
CI and live stream timing pending. Full Spotify-only delay and secondary
account parity still external constraints; no MA change or playback stimulus.


## 0.2.112 owner-reported usability fixes (2026-12-12)

Owner confirmed 0.2.111 progressive iPhone behavior with Midnight Memories:
initial results quickly, more several seconds later. Reported unclear service
identity and inability to minimize the keyboard. Live David/All search
confirmed top Midnight Memories track combines four Apple Music URIs and one
Spotify URI; primary row is Apple. Candidate adds visible service chips and
passive downward swipe dismissal plus explicit Hide keyboard control. Preserve
source identity/ranking, result stream, input text and native scrolling.
Automated and live commissioning pending; actual iPhone keyboard/swipe
requires owner confirmation.


## 0.2.113 swipe-only keyboard and response lifecycle (2026-12-12)

Owner confirmed actual 0.2.112 iPhone acceptance, including swipe dismissal
and service labels; requested removal of the redundant Hide keyboard button.
Retain passive downward gesture, tap-to-focus, Search key, query and stream.
Application-wide audit: open issue #122 retains external MA stable-release
dependency; #94 is a legacy HA-card transport PR, not standalone; #89 is a
separate full authenticated-user migration, not solved by profile filters.
Live state observed 18 visible players, all idle, 12 available. App logs
showed a BrokenPipeError during _send_json in _do_GET's generic Sonos error
handler after browser search/artwork traffic. This is consistent with a
downstream disconnect being translated into a second response; it does not
establish a speaker failure. Candidate distinguishes actual response writes
from upstream failures; deterministic tests inject header/body/stream socket
failures and verify all slots released, command dispatched only once and
upstream error visibility preserved. No new credentials, player, queue or MA
configuration changes. CI and deployment pending.


## 0.2.114 category tabs candidate (2026-12-19)

Owner approved Spotify/YouTube Music-style persistent category tabs with All,
Songs, Artists, Albums, Playlists and Stations. Tabs show live counts, horizontally
scroll on mobile, remain sticky above result scrolling, and locally filter the
existing progressive result set without provider calls. The existing All view,
Top Result, source labels, account/service Filters, and specialized conversational
flows remain intact. Added frontend and mobile WebKit checks for counts, category
switching, no duplicate provider requests and existing progressive/source-label
behavior. CI and production commissioning pending.


## 0.2.114 deployment version-parity correction

0.2.114 add-on installed and frontend JS/CSS/service-worker verified with search
tabs present. Runtime info and health still reported 0.2.113 because the
standalone backend APP_VERSION was not included in the 0.2.114 version bump.
This is a release metadata defect, not a search failure. Fix forward in 0.2.115
by updating the backend constant and all version markers; require exact parity
across Supervisor, info, health, headers, frontend and service worker before
acceptance.
