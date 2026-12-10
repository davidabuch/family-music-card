# Phase 1 — initial live search audit (2026-12-10)

Baseline: main 05208f8892f2a89d9b9148da871ee45072be2722; deployed 0.2.100; health OK, 19 players, idle before testing. Existing CI relevance benchmark 149/150 across synthetic relevance, identity, availability and resilience gates (the relevance subset reports 25/25 exact, 20/20 aliases, 24/25 typos, 25/25 combined). New audit consists of 60 distinct intended query cases. This is a deliberately challenging diagnostic sample, not a representative household success rate. Read-only Family Music production API requests; follow-up source/seed/genre selections count as stages of the same case, not additional test cases. All ordinary queries used Everyone/All Search 2.0; catalog/discovery tests used explicit configured scopes. No Alexis account reads requested. API-level testing does not validate actual phone UI routing, cold latency, sound, or acoustic mood. Relevance judgments below compare the observed result with the intended case, not universal ground truth. The literal Dreams by Fleetwood Mac seed was replayed after an initial combined seed probe. Two transform failures were corrected by using supported read-only response shapes.

## Ordinary top result (18; 10 intended top hits, 8 deficiencies)
| ID | Query | Observed top | Assessment |
|---|---|---|---|
| E01 | Hotel California | same-name artist, Eagles track first in tracks | title collision |
| E02 | Bohemian Rhapsody Queen | Queen track | pass |
| E03 | Here Comes the Sun | same-name artist, Beatles track first | title collision |
| E04 | Fast Car Tracy Chapman | Tracy Chapman track | pass |
| E05 | Fleetwood Mac | artist | pass |
| E06 | Miles Davis | artist | pass |
| E07 | A Love Supreme | same-name artist, Coltrane album first | title collision |
| E08 | Abbey Road | same-name artist, Beatles album below namesake material | title collision |
| E09 | Rumours Fleetwood Mac | Fleetwood Mac album | pass |
| E10 | Kind of Blue Miles Davis | Miles Davis album | pass |
| E11 | Taylor Swift | artist | pass |
| E12 | Led Zeppelin | artist | pass |
| E13 | Jazz Classics | same-name artist; exact playlists present | intended playlist not top; ambiguous |
| E14 | Today's Top Hits | Todays Top Hits artist; exact playlists present | intended playlist not top; ambiguous |
| E15 | Beattles | The Beatles, suggested correction | pass |
| E16 | Fletwood Mac | Fleetwood Mac, suggested correction | pass |
| E17 | Aba | actual Aba artist, no ABBA correction | known short typo miss; ambiguous |
| E18 | Michael Jakson | exact misspelled artist; Jackson tracks returned | intended artist not top; ambiguous |

## Native relationship discovery (8; explicit David Apple Music)
| ID | Query | Native outcome |
|---|---|---|
| R01 | artists like Billy Joel | 9, Elton John/Eagles/Fleetwood Mac |
| R02 | artists similar to Fleetwood Mac | first name-only URI invalid; exact 158038 returns 10 |
| R03 | artists similar to Miles Davis | 10, Coltrane/Herbie Hancock/Charlie Parker |
| R04 | bands like Radiohead | first name-only URI returned zero; exact 657515 returns 8 |
| R05 | songs like Hotel California | 1, New York Minute (Don Henley) |
| R06 | songs similar to Dreams by Fleetwood Mac | 1, Rock'n Me (Steve Miller Band); literal seed retrieves correct song |
| R07 | songs similar to Billie Jean | 1, I Would Die 4 U (Prince) |
| R08 | tracks like Take Five | 1, Blue Rondo À la Turk (Dave Brubeck Quartet) |

## Shared library genre / era (8)
| ID | Query | Selected taxonomy | Count / issue |
|---|---|---|---|
| G01 | jazz songs | Jazz | 69; Harry Connick Jr/Kenny G/Tony Bennett |
| G02 | classic rock from the 1970s | Rock | 8/200; broader taxonomy only |
| G03 | folk albums from the 1960s | Folk | 0/5 |
| G04 | classical music | Classical | 100 capped; first tracks The Cure, Smashing Pumpkins, Taylor Swift, BANKS, Matchbox Twenty; weak relevance |
| G05 | soul artists | Soul | 37; includes Aretha Franklin/Amy Winehouse |
| G06 | reggae songs | Reggae | 14; includes Bob Marley/UB40/Jimmy Cliff |
| G07 | hip hop albums from the 1990s | Hip Hop | 8/140; Dr Dre/Snoop Dogg and broad taxonomy |
| G08 | bossa nova music | Brazilian Music | 0; no exact genre |

## Native playlist catalog (8)
| ID | Query | Scope | Candidates | All facets have name evidence |
|---|---|---|---:|---:|
| C01 | relaxing jazz for dinner | David Apple | 35 | 1 |
| C02 | upbeat music for a dinner party | Kaelah Spotify | 20 | 4 |
| C03 | mellow acoustic folk | David Apple | 26 | 0 |
| C04 | energetic rock for working out | Kaelah Spotify | 34 | 2 |
| C05 | peaceful classical music for studying | David Apple | 31 | 0 |
| C06 | romantic jazz | Kaelah Spotify | 20 | 6 |
| C07 | music for a road trip | David Apple | 27 | 7 |
| C08 | chill electronic music | Kaelah Spotify | 20 | 10 |

These are limited native playlist search results and title/context evidence, not track-content or acoustic verification.

## Compound plan (10)
| ID | Query | Scope | Album candidates | Evidence |
|---|---|---|---:|---|
| P01 | classic rock from the 1970s for a dinner party | David Apple | 11 | era, broad Rock support; exact genre/context unconfirmed |
| P02 | jazz from the 1960s for a quiet evening | Kaelah Spotify | 22 | era only; genres absent |
| P03 | mellow acoustic folk from the 1990s | David Apple | 2 | era only; weak musical relevance |
| P04 | upbeat pop from the 1980s for a road trip | Kaelah Spotify | 20 | era only; genre/mood/occasion unconfirmed |
| P05 | calm classical music from 1970s for studying | David Apple | 2 | both genre+era; context unconfirmed |
| P06 | romantic soul from 1975 | Kaelah Spotify | 19 | exact year; genre/mood unconfirmed |
| P07 | albums by artists similar to the Eagles from the 1970s | David Apple | 24 | all relation+era facets evidenced; seed first |
| P08 | albums by artists similar to Fleetwood Mac from the 1980s | David Apple | 18 | all relation+era facets evidenced; seed first |
| P09 | Find calm jazz like Miles Davis from 1960s for dinner | David Apple | 57 | useful jazz/era/relation; calm/dinner unconfirmed; seed first |
| P10 | mellow acoustic rock from 1970s similar to Billy Joel | David Apple | 44 | era/relation; genre/mood unconfirmed; seed first |

## Unsupported / ambiguity probes (8)
All returned unsupported plan state with no results or chosen source. These are direct planner API probes, not claims about actual browser routing.
- N01 jazz from 1970s for dinner from 1980s — appropriate conflicting period refusal.
- N02 rock similar to Eagles or Fleetwood Mac — appropriate multiple seed refusal under current contract.
- N03 jazz from the 1960s without vocals — unsupported exclusion, should remain truthful.
- N04 songs by artists similar to Eagles from 1970s — missing track-level compound capability.
- N05 find upbeat 80s pop for driving — ordinary shorthand/occasion phrasing gap.
- N06 90s alternative rock for a road trip — era-prefix/shorthand gap.
- N07 music from the 1970s for a dinner party — missing no-genre era/context route.
- N08 songs like Hotel California but more upbeat — missing compound track similarity/mood.

## Prioritized corrective work
1. Exact title vs weak exact namesake artist and name-only Apple artist placeholders. Targeted generalized 0.2.101 correction; replay E01/E03/E07/E08/R02/R04 and protected controls after CI. No claim of resolution before live replay.
2. Explicit media intent and candidate-backed spelling with real exact-name collisions; preserve literal matches and avoid overcorrecting short or genuinely ambiguous queries.
3. Native genre and era coverage, weak shared library taxonomy, and retrieval quality; do not pretend library genre membership proves each track's sound.
4. Native similar-song breadth; establish provider capability and avoid fabricated recommendations.
5. Common shorthand, phrase order and unsupported track-level compound constraints; do not drop exclusions.
6. Context evidence and mobile experience, including actual playback; no new external data service or credentials chosen during audit.

No intentional playback, queue, provider credential or MA setting mutations. Existing disconnected account ignored. Candidate validation and final player-state check follow in commissioning record.
