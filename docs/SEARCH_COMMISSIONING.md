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
