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
