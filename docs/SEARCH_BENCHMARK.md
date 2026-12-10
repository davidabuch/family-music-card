# Independent Search 2.0 acceptance benchmark

Initial tranche: 95 curated relevance cases in tests/test_search_acceptance.py.
This is a **synthetic ranking benchmark**, not a live provider recall or latency
benchmark. The fixed shuffled corpus contains plausible music and distractors;
expected synthetic IDs are independent of the ranker. Exact/alias cases require
the expected Top Result; typo and artist/title cases require the expected item
among the first three in its category (the UI has category sections, not one
global ranked list). Gates: exact and alias 100%; typo and combined >=95%.

The remaining 55-case tranche (20 recording identity, 15 availability, 20
failure/performance) is not yet implemented. Existing targeted regression tests
are not counted as independent benchmark cases. No acceptance threshold is
lowered or hidden by expected-failure annotations. Failures keep the benchmark
PR open and must be investigated. Separate live provider recall, cold latency,
account completeness, browser interaction and physical playback gates remain.

Run `pytest -q -s tests/test_search_acceptance.py` to report category scores.

## Baseline run 48483992128 (0.2.78 engine)
Exact 25/25 (100% gate passed); typo >=24/25 (95% gate passed; exact count
not captured by the initial quiet pytest run). Aliases 17/20 and combined
21/25 failed. Missing aliases: ampersand spoken as 'and', and Led Zeppelin
IV/4. Combined misses: embedded article, compact AC/DC, and connector aliases.
Initial fixture expectations retained; corrective ranker changes under test.

## Corrected run 48484274626
Exact 25/25, aliases 20/20, typos 24/25, combined 25/25. All four numerical
gates passed; 94/95 total. Remaining miss: Aba -> ABBA (short-query safeguard
retained; no arbitrary special case). Python suite 205 passed, 16 subtests
passed. Hosted validation failed only Ruff E501 on a fixture line, corrected
for proposed 0.2.79 release. Final CI and live checks pending. The 55 remaining
benchmark cases and external-provider/device gates are still outstanding.

## Full deterministic suite candidate (0.2.80)
Added tests/test_search_resilience_acceptance.py: 20 recording identity, 15
availability evidence and 20 failure/resilience cases. Together with the 95
relevance cases this is the planned 150-case synthetic suite. No fixture
relabels a provider's reported availability as confirmed playback. Resilience
cases test scope, cache bounds/expiry, partial fallback, admission and retry;
actual cold latency, provider recall/failure attribution and real-device
commissioning remain separate, unresolved gates. Final scores pending CI.
