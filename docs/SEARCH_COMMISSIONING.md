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
