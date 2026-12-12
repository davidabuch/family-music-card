"""Deterministic search foundation regressions, using the production gateway."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "standalone"))
spec = importlib.util.spec_from_file_location("search_test_server", ROOT / "standalone/server.py")
assert spec and spec.loader
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
canonical = server.enhanced_search.__globals__["canonical"]
rank = server.enhanced_search.__globals__["rank"]
enhanced_search = server.enhanced_search


def media(uri, name, artist=None):
    item = {"uri": uri, "name": name}
    if artist:
        item["artists"] = [{"name": artist}]
    return item


def scoped_media(uri, name, instance, artist=None):
    item = media(uri, name, artist)
    kind, item_id = uri.split("://", 1)[1].split("/", 1)
    return {**item, "media_type": kind, "provider_mappings": [{
        "provider_instance": instance, "provider_domain": instance.split("--")[0],
        "item_id": item_id, "available": True,
    }]}


def test_artist_intent_ranks_related_music_above_unrelated_title():
    raw = {
        "artists": [media("a1", "Eagles of Death Metal"), media("a2", "The Eagles")],
        "tracks": [media("t1", "Eagles", "Other Artist"),
                   media("t2", "Hotel California", "Eagles")],
        "albums": [media("b1", "Eagles", "Other Artist"), media("b2", "Eagles", "The Eagles")],
    }
    for query in ("Eagles", "The Eagles", "THE EAGLES"):
        result = rank(query, raw, 40)
        assert result["top_result"]["item"]["uri"] == "a2"
        assert result["tracks"][0]["uri"] == "t2"
        assert result["albums"][0]["uri"] == "b2"


def test_normalization_and_combined_queries():
    assert canonical("Beyoncé") == "beyonce"
    assert canonical("The Beatles") == "beatles"
    raw = {"tracks": [media("t1", "Hotel California", "Other"),
                      media("t2", "Hotel California", "Eagles")]}
    for query in ("Eagles Hotel California", "California Hotel Eagles"):
        assert rank(query, raw, 40)["top_result"]["item"]["uri"] == "t2"


def test_distinct_versions_and_providers_retained():
    original = media("spotify://track/1", "Song", "Artist")
    live = media("spotify://track/2", "Song (Live)", "Artist")
    apple = media("apple_music://track/1", "Song", "Artist")
    result = rank("Song", {"tracks": [original, original, live, apple]}, 40)
    assert {item["uri"] for item in result["tracks"]} == {
        original["uri"], live["uri"], apple["uri"]
    }


def test_fallback_preserves_scope_and_is_bounded(monkeypatch):
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if args["search_query"] == "Eagles":
            return {}
        return {"artists": [scoped_media("apple_music://artist/1", "The Eagles",
                                         "apple_music--qpuX24cG")]}

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_v2("Eagles", provider="apple", profile="david")
    assert result["top_result"]["item"]["name"] == "The Eagles"
    assert [args["search_query"] for _, args in calls] == ["Eagles", "The Eagles"]
    assert all(name == "music/search" for name, _ in calls)
    assert all(args["providers"] == ["library", "apple_music--qpuX24cG"] for _, args in calls)


def test_fallback_failure_retains_original_results():
    def retrieve(query):
        if query == "Eagles":
            return {"tracks": [media("t", "Unrelated")]}
        raise TimeoutError

    result = enhanced_search("Eagles", retrieve, 40, (TimeoutError,))
    assert result["tracks"][0]["uri"] == "t"
    assert result["search_meta"]["status"] == "partial"


def test_good_result_does_not_trigger_extra_provider_call():
    calls = []

    def retrieve(query):
        calls.append(query)
        return {"artists": [media("a", "Eagles")]}

    assert enhanced_search("Eagles", retrieve, 40, ())["top_result"]["item"]["uri"] == "a"
    assert calls == ["Eagles"]


def test_compact_punctuation_and_fuzzy_rank():
    raw = {"artists": [media("a1", "Other"), media("a2", "AC/DC")]}
    assert rank("ACDC", raw, 40)["top_result"]["item"]["uri"] == "a2"
    raw = {"artists": [media("a1", "Other"), media("a2", "Fleetwood Mac")]}
    assert rank("Fleetwood Mak", raw, 40)["artists"][0]["uri"] == "a2"

def test_library_restores_suppressed_artist_without_crossing_account_scope(monkeypatch):
    raw = {"artists": [{
        "uri": "library://artist/147", "name": "Eagles", "favorite": True,
        "provider_mappings": [
            {"provider_instance": "spotify--Q5Eakxzw", "provider_domain": "spotify",
             "item_id": "david-id", "available": True},
            {"provider_instance": "spotify--ooVGVwHn", "provider_domain": "spotify",
             "item_id": "other-id", "available": True},
            {"provider_instance": "spotify--Q5Eakxzw", "provider_domain": "spotify",
             "item_id": "unavailable-id", "available": False},
        ],
    }], "playlists": [{"uri": "library://playlist/7", "name": "Private playlist"}]}
    calls = []

    def command(name, **args):
        calls.append(args)
        return raw

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_v2("Eagles", provider="spotify", profile="david")
    assert calls[0]["providers"] == ["library", "spotify--Q5Eakxzw"]
    assert [i["uri"] for i in result["artists"]] == [
        "spotify--Q5Eakxzw://artist/david-id"
    ]
    assert "favorite" not in result["artists"][0]
    assert not result["playlists"]
    assert result["search_meta"]["account_catalog_may_be_incomplete"]
    everyone = server.search_v2("Eagles")
    assert everyone["artists"][0]["uri"] == "library://artist/147"


def test_unconfigured_profile_provider_does_not_search_other_accounts(monkeypatch):
    def command(*args, **kwargs):
        raise AssertionError("Unexpected provider request")

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_v2("Eagles", provider="spotify", profile="alexis")
    assert not result["artists"]
    assert result["top_result"] is None

def test_namesake_artist_loses_to_credited_artist_for_article_variants():
    correct = media("spotify--account://artist/band", "Eagles")
    namesake = media("spotify--account://artist/other", "The Eagles")
    unrelated = media("spotify--account://artist/wrong", "Eagles")
    tracks = [
        {"uri": "spotify://track/1", "name": "Hotel California",
         "artists": [{"name": "Eagles", "uri": correct["uri"]}]},
        {"uri": "spotify://track/2", "name": "Take It Easy",
         "artists": [{"name": "Eagles", "uri": correct["uri"]}]},
    ]
    for query in ("Eagles", "The Eagles"):
        result = rank(query, {"artists": [namesake, unrelated, correct], "tracks": tracks}, 40)
        assert result["top_result"]["item"]["uri"] == correct["uri"]


def test_apple_name_credit_is_valid_without_native_artist_id():
    artists = [media("apple_music://artist/other", "The Eagles"),
               media("apple_music://artist/band", "Eagles")]
    tracks = [{"uri": "apple_music://track/1", "name": "Hotel California",
               "artists": [{"name": "Eagles", "uri": "apple_music--account://artist/Eagles"}]}]
    assert rank("The Eagles", {"artists": artists, "tracks": tracks}, 40)[
        "top_result"
    ]["item"]["uri"] == artists[1]["uri"]


def test_unsupported_ambiguous_exact_artist_triggers_bounded_fallback():
    calls = []

    def retrieve(term):
        calls.append(term)
        if term == "The Eagles":
            return {"artists": [media("artist/1", "The Eagles"), media("artist/2", "Eagles")]}
        return {"artists": [media("artist/3", "Eagles")],
                "tracks": [media("track/1", "Hotel California", "Eagles")]}

    result = enhanced_search("The Eagles", retrieve, 40, ())
    assert calls == ["The Eagles", "Eagles"]
    assert result["top_result"]["item"]["name"] == "Eagles"


def recording(uri, isrc="USWWW0202466", version="Live On MTV, 1994", duration=432,
              explicit=False, artist="Eagles"):
    return {"uri": uri, "name": "Hotel California", "version": version,
            "duration": duration, "explicit": explicit, "artists": [{"name": artist}],
            "external_ids": [["isrc", isrc]]}


def test_matching_recordings_keep_all_provider_sources_and_versions():
    apple = recording("apple_music://track/1")
    spotify = recording("spotify--account://track/2")
    other_live = recording("apple_music://track/3", isrc="USRH12000102",
                           version="Live at the Forum, 2018", duration=507)
    remaster = recording("spotify--account://track/4", isrc="USEE11300353",
                         version="2013 Remaster", duration=391)
    result = rank("Hotel California", {"tracks": [apple, spotify, other_live, remaster]}, 40)
    assert len(result["tracks"]) == 3
    assert result["tracks"][0]["uri"] == apple["uri"]
    assert [i["uri"] for i in result["tracks"][0]["search_sources"]] == [
        apple["uri"], spotify["uri"]
    ]
    assert "search_sources" not in apple
    assert result["top_result"]["item"]["search_sources"][1]["uri"] == spotify["uri"]


def test_conflicting_metadata_does_not_merge_even_with_same_isrc():
    first = recording("spotify://track/1")
    other = [
        recording("spotify://track/2", version="Remastered"),
        recording("spotify://track/3", duration=450),
        recording("spotify://track/4", explicit=True),
        recording("spotify://track/5", explicit=None),
        recording("spotify://track/6", artist="Cover Band"),
    ]
    unknown = recording("spotify://track/7")
    unknown.pop("version")
    multiple = recording("spotify://track/8")
    multiple["external_ids"].append(["isrc", "USEE11300353"])
    result = rank("Hotel California", {"tracks": [first, *other, unknown, multiple]}, 40)
    assert len(result["tracks"]) == 8
    assert all("search_sources" not in i for i in result["tracks"])


def test_dedup_happens_before_result_limit_and_does_not_chain_duration():
    items = [recording("spotify://track/1", duration=430),
             recording("spotify://track/2", duration=432),
             recording("spotify://track/3", duration=434)]
    result = rank("Hotel California", {"tracks": items}, 2)
    assert len(result["tracks"]) == 2
    assert len(result["tracks"][0]["search_sources"]) == 2
    assert result["tracks"][1]["uri"] == items[2]["uri"]


def test_barcode_and_version_guard_album_editions():
    base = {"name": "Hotel California", "version": "",
            "artists": [{"name": "Eagles"}], "external_ids": [["barcode", "603497923175"]]}
    items = [{**base, "uri": "apple_music://album/1"},
             {**base, "uri": "spotify://album/2"},
             {**base, "uri": "spotify://album/3", "version": "2013 Remaster"},
             {**base, "uri": "spotify://album/4", "external_ids": []}]
    result = rank("Hotel California", {"albums": items}, 40)
    assert len(result["albums"]) == 3
    assert len(result["albums"][0]["search_sources"]) == 2


def test_gateway_preserves_identity_and_provider_sources(monkeypatch):
    apple = recording("apple_music://track/1")
    spotify = recording("spotify--account://track/2")
    for item in (apple, spotify):
        item["metadata"] = {"explicit": False}
        item["media_type"] = "track"
    monkeypatch.setattr(server.client, "command", lambda *a, **kw: {"tracks": [apple, spotify]})
    result = server.search_v2("Hotel California")
    assert len(result["tracks"]) == 1
    assert [i["uri"] for i in result["tracks"][0]["search_sources"]] == [
        apple["uri"], spotify["uri"]
    ]


def test_apple_unknown_rating_groups_with_matching_spotify_nonexplicit():
    apple = recording("apple_music://track/1", explicit=None)
    spotify = recording("spotify://track/2", explicit=False)
    result = rank("Hotel California", {"tracks": [apple, spotify]}, 40)
    assert len(result["tracks"]) == 1
    sources = result["tracks"][0]["search_sources"]
    assert [i["explicit"] for i in sources] == [None, False]


def test_unknown_rating_never_bridges_conflicting_known_ratings():
    apple = recording("apple_music://track/1", explicit=None)
    clean = recording("spotify://track/2", explicit=False)
    explicit = recording("spotify://track/3", explicit=True)
    for items in ([apple, clean, explicit], [explicit, apple, clean]):
        result = rank("Hotel California", {"tracks": items}, 40)
        assert len(result["tracks"]) == 3
        assert all("search_sources" not in item for item in result["tracks"])


def test_search_cache_is_scoped_bounded_and_expiring():
    now = [0.0]
    cache = server.SearchCache(ttl=30, max_entries=2, clock=lambda: now[0])
    calls = []

    def load():
        calls.append(len(calls))
        return {"tracks": [media("track/1", "Song")], "search_meta": {"status": "results"}}

    david = ("Song", "spotify", "david", 40)
    other = ("Song", "spotify", "kaelah", 40)
    first = cache.get_or_load(david, load)
    assert first["search_meta"]["cache"] == "miss"
    first["tracks"][0]["name"] = "Mutated"
    now[0] = 2.0
    hit = cache.get_or_load(david, load)
    assert hit["search_meta"]["cache"] == "hit"
    assert hit["search_meta"]["cache_age_ms"] == 2000
    assert hit["tracks"][0]["name"] == "Song"
    assert cache.get_or_load(other, load)["search_meta"]["cache"] == "miss"
    assert len(calls) == 2
    cache.get_or_load(("Song", "apple", "david", 40), load)
    assert len(cache._entries) == 2
    assert cache.get_or_load(david, load)["search_meta"]["cache"] == "miss"
    now[0] = 32.0
    assert cache.get_or_load(david, load)["search_meta"]["cache"] == "miss"


def test_search_cache_does_not_store_partial_empty_or_oversized():
    cache = server.SearchCache(max_bytes=400)
    key = ("Song", "all", "all", 40)
    for response in (
        {"tracks": [], "search_meta": {"status": "results"}},
        {"tracks": [media("track/1", "Song")], "search_meta": {"status": "partial"}},
        {"tracks": [media("track/1", "x" * 500)], "search_meta": {"status": "results"}},
    ):
        assert cache.get_or_load(key, lambda: response)["search_meta"]["cache"] == "miss"
        assert not cache._entries


def test_cached_gateway_uses_exact_profile_scope(monkeypatch):
    monkeypatch.setattr(server, "SEARCH_CACHE", server.SearchCache())
    calls = []

    def search(query, provider, limit, profile):
        calls.append((query, provider, limit, profile))
        return {"artists": [media("artist/1", profile)], "search_meta": {"status": "results"}}

    monkeypatch.setattr(server, "search_v2", search)
    for profile in ("david", "kaelah", "david"):
        response = server.cached_search_v2("Eagles", "spotify", profile=profile)
        assert response["artists"][0]["name"] == profile
    assert len(calls) == 2


def test_concurrent_identical_searches_share_one_load():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from time import monotonic, sleep

    cache = server.SearchCache()
    entered, release = Event(), Event()
    calls = []

    def load():
        calls.append(1)
        entered.set()
        assert release.wait(5)
        return {"artists": [media("artist/1", "Eagles")], "search_meta": {"status": "results"}}

    key = ("Eagles", "all", "all", 40)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(cache.get_or_load, key, load)
        assert entered.wait(5)
        second = pool.submit(cache.get_or_load, key, load)
        deadline = monotonic() + 2
        while not second.running() and monotonic() < deadline:
            sleep(0.001)
        release.set()
        results = [first.result(timeout=5), second.result(timeout=5)]
    assert len(calls) == 1
    assert results[0]["search_meta"]["cache"] == "miss"
    assert results[1]["search_meta"]["cache"] in ("coalesced", "hit")
    assert results[0]["artists"] == results[1]["artists"]


def test_failed_search_releases_pending_key():
    import pytest

    cache = server.SearchCache()
    key = ("Eagles", "all", "all", 40)

    def fail():
        raise RuntimeError("upstream unavailable")

    with pytest.raises(RuntimeError):
        cache.get_or_load(key, fail)
    assert not cache._pending
    result = cache.get_or_load(key, lambda: {
        "artists": [media("artist/1", "Eagles")], "search_meta": {"status": "results"}
    })
    assert result["search_meta"]["cache"] == "miss"


def test_library_preview_is_bounded_and_does_not_fetch_remote_catalog(monkeypatch):
    calls = []
    def command(name, **args):
        calls.append((name, args))
        return {"artists": [
            {"uri": "library://artist/147", "name": "Eagles",
             "provider_mappings": [
                 {"provider_instance": "spotify--Q5Eakxzw", "provider_domain": "spotify",
                  "item_id": "band", "available": True},
                 {"provider_instance": "spotify--ooVGVwHn", "provider_domain": "spotify",
                  "item_id": "other", "available": True},
             ]},
            media("spotify://artist/unexpected", "External"),
        ], "playlists": [media("library://playlist/7", "Shared playlist")]}
    monkeypatch.setattr(server.client, "command", command)
    result = server.search_v2("Eag", "spotify", 8, "david", library_preview=True)
    assert len(calls) == 1
    assert calls[0][1]["providers"] == ["library"]
    assert calls[0][1]["limit"] == 8
    assert result["search_meta"]["stage"] == "library"
    assert [i["uri"] for i in result["artists"]] == ["spotify--Q5Eakxzw://artist/band"]
    assert not result["playlists"]


def test_preview_does_not_resolve_shareable_uri_or_short_input(monkeypatch):
    def command(*args, **kwargs):
        raise AssertionError("Preview must not dispatch provider URI")
    monkeypatch.setattr(server.client, "command", command)
    for query in ("Ea", "https://open.spotify.com/track/example", "spotify:track:example"):
        result = server.search_v2(query, library_preview=True)
        assert result["search_meta"]["upstream_calls"] == 0
        assert not result["tracks"]


def test_preview_cache_does_not_supply_full_catalog(monkeypatch):
    monkeypatch.setattr(server, "SEARCH_CACHE", server.SearchCache())
    calls = []

    def command(name, **args):
        calls.append(args["providers"])
        return {"artists": [media("library://artist/147", "Eagles")]}

    monkeypatch.setattr(server.client, "command", command)
    preview = server.cached_library_preview("Eagles")
    full = server.cached_search_v2("Eagles")
    assert preview["search_meta"]["stage"] == "library"
    assert full["search_meta"]["stage"] == "full"
    assert calls == [["library"], ["library", "apple_music", "spotify"]]
    assert server.cached_library_preview("Eagles")["search_meta"]["cache"] == "hit"


def test_corroborated_artist_typo_outranks_unrelated_exact_playlist():
    raw = {"artists": [media("artist/beatles", "The Beatles"),
                       media("artist/beat", "Beats")],
           "tracks": [media("track/1", "Hey Jude", "The Beatles"),
                      media("track/2", "Come Together", "The Beatles")],
           "playlists": [media("playlist/1", "BeatLs")]}
    for query in ("Beatls", "Beatels"):
        result = rank(query, raw, 40)
        assert result["top_result"]["item"]["uri"] == "artist/beatles"
        assert result["suggested_query"] == "The Beatles"
        assert result["playlists"][0]["uri"] == "playlist/1"


def test_artist_correction_uses_candidate_evidence_without_extra_search():
    calls = []
    def retrieve(query):
        calls.append(query)
        return {"artists": [media("artist/mad", "Fleetwood Mad"),
                            media("artist/mac", "Fleetwood Mac")],
                "tracks": [media("track/1", "Dreams", "Fleetwood Mac"),
                           media("track/2", "The Chain", "Fleetwood Mac")]}
    result = enhanced_search("Fleetwood Mak", retrieve, 40, ())
    assert result["top_result"]["item"]["uri"] == "artist/mac"
    assert result["suggested_query"] == "Fleetwood Mac"
    assert calls == ["Fleetwood Mak"]


def test_combined_artist_title_typo_and_reordered_words():
    raw = {"tracks": [media("track/1", "Hotel California", "Eagles"),
                      media("track/2", "Hotel California", "Other")]}
    for query in ("Hotel Californa Eagles", "Eagles Califronia Hotel"):
        result = rank(query, raw, 40)
        assert result["top_result"]["item"]["uri"] == "track/1"
        assert result["suggested_query"] == "Eagles Hotel California"


def test_ambiguous_or_unsupported_artist_correction_is_not_promoted():
    raw = {"artists": [media("artist/1", "Fleetwood Mac"),
                       media("artist/2", "Fleetwood Mad")],
           "tracks": [media("track/1", "Dreams", "Fleetwood Mac"),
                      media("track/2", "The Chain", "Fleetwood Mac"),
                      media("track/3", "Song One", "Fleetwood Mad"),
                      media("track/4", "Song Two", "Fleetwood Mad")]}
    assert "suggested_query" not in rank("Fleetwood Mak", raw, 40)
    assert "suggested_query" not in rank("Fleetwood Mak", {"artists": raw["artists"]}, 40)


def test_exact_artist_and_exact_track_precede_fuzzy_alternatives():
    raw = {"artists": [media("artist/1", "Beatls"), media("artist/2", "The Beatles")],
           "tracks": [media("track/1", "Hey Jude", "The Beatles"),
                      media("track/2", "Come Together", "The Beatles")]}
    assert rank("Beatls", raw, 40)["top_result"]["item"]["uri"] == "artist/1"
    raw["artists"].pop(0)
    raw["tracks"].append(media("track/exact", "Beatls", "Another Artist"))
    result = rank("Beatls", raw, 40)
    assert result["top_result"]["item"]["uri"] == "track/exact"
    assert "suggested_query" not in result


def test_short_and_multi_error_queries_do_not_trigger_correction():
    raw = {"artists": [media("artist/1", "Adele")],
           "tracks": [media("track/1", "Hello", "Adele"),
                      media("track/2", "Easy On Me", "Adele")]}
    for query in ("Adel", "Adlee", "Adxxx"):
        result = rank(query, raw, 40)
        if query != "Adlee":
            assert "suggested_query" not in result
        else:
            assert result["suggested_query"] == "Adele"


def test_search_relevance_is_exposed_without_changing_candidate_identity():
    raw = {"tracks": [media("track/1", "Hotel California", "Eagles"),
                      media("track/2", "Hotel California", "Other")]}
    result = rank("Eagles Hotel California", raw, 40)
    assert result["tracks"][0]["uri"] == "track/1"
    assert result["tracks"][0]["search_relevance"] == 120
    assert result["tracks"][1]["search_relevance"] < 120
    assert "search_relevance" not in raw["tracks"][0]


def test_connector_and_roman_aliases_do_not_change_exact_identity():
    raw = {"artists": [media("artist/1", "Simon & Garfunkel"),
                       media("artist/2", "Simon and Garfunkel")],
           "albums": [media("album/1", "Led Zeppelin IV", "Led Zeppelin"),
                      media("album/2", "Led Zeppelin 4", "Another Artist")]}
    assert rank("Simon and Garfunkel", raw, 40)["top_result"]["item"]["uri"] == "artist/2"
    assert rank("Led Zeppelin 4", raw, 40)["top_result"]["item"]["uri"] == "album/2"
    raw["albums"].pop()
    assert rank("Led Zeppelin 4", raw, 40)["top_result"]["item"]["uri"] == "album/1"


def test_combined_exact_aliases_keep_full_phrase_and_credit():
    raw = {"tracks": [media("track/cover", "Thunderstruck", "Other"),
                      media("track/acdc", "Thunderstruck", "AC/DC"),
                      media("track/beatles", "Hey Jude", "The Beatles")]}
    for query, expected in (("ACDC Thunderstruck", "track/acdc"),
                            ("Hey Jude The Beatles", "track/beatles")):
        assert rank(query, raw, 40)["top_result"]["item"]["uri"] == expected


def test_name_only_apple_artist_is_not_a_selectable_catalog_identity():
    stub = media("apple_music--account://artist/Example Band", "Example Band")
    real = media("apple_music--account://artist/123456", "Example Band")
    other = media("apple_music--account://artist/654321", "Example Band")
    tracks = [{"uri": "apple_music://track/12", "name": "Recording",
               "artists": [stub]}]
    result = rank("Example Band", {"artists": [stub, real, other], "tracks": tracks}, 40)
    assert [i["uri"] for i in result["artists"]] == [real["uri"], other["uri"]]
    assert result["top_result"]["item"]["uri"] == real["uri"]
    assert result["tracks"][0]["artists"] == [stub]
    assert not rank("Example Band", {"artists": [stub]}, 40)["artists"]
    # Actual library and native numeric identities are not discarded.
    numeric = media("apple_music://artist/1234", "1234")
    assert rank("1234", {"artists": [numeric]}, 40)["artists"] == [numeric]


def test_weak_artist_loses_to_independently_corroborated_exact_song():
    namesake = media("spotify--account://artist/namesake", "An Exact Title")
    album = media("spotify--account://album/1", "Something Else", "An Exact Title")
    songs = [media("spotify--account://track/cover", "An Exact Title", "Cover Artist"),
             media("apple_music://track/10", "An Exact Title", "Recording Artist"),
             media("spotify--account://track/11", "An Exact Title", "Recording Artist")]
    result = rank("An Exact Title", {"artists": [namesake], "albums": [album],
                                     "tracks": songs}, 40)
    assert result["top_result"]["kind"] == "tracks"
    assert result["top_result"]["item"]["uri"] == songs[1]["uri"]
    assert result["artists"] == [namesake]
    assert len(result["tracks"]) == len(songs)


def test_corroborated_album_beats_single_service_namesake_and_song():
    title = "Another Exact Title"
    namesake = media("spotify--account://artist/namesake", title)
    albums = [media("spotify--account://album/1", title, "Album Artist"),
              media("apple_music://album/2", title, "Album Artist"),
              media("apple_music://album/3", title, "Album Artist")]
    songs = [media("spotify--account://track/1", title, "Song Artist")]
    result = rank(title, {"artists": [namesake], "albums": albums, "tracks": songs}, 40)
    assert result["top_result"]["kind"] == "albums"
    assert result["top_result"]["item"]["uri"] == albums[0]["uri"]


def test_collision_rule_preserves_corroborated_artist_and_self_titled_records():
    name = "An Established Band"
    artist = media("spotify--account://artist/band", name)
    tracks = [media("spotify--account://track/1", "First Song", name),
              media("apple_music://track/2", "Second Song", name),
              media("spotify--account://track/3", name, "Different Artist"),
              media("apple_music://track/4", name, "Different Artist")]
    result = rank(name, {"artists": [artist], "tracks": tracks}, 40)
    assert result["top_result"]["item"]["uri"] == artist["uri"]
    albums = [media("spotify--account://album/1", name, name),
              media("apple_music://album/2", name, name)]
    result = rank(name, {"artists": [artist], "albums": albums}, 40)
    assert result["top_result"]["item"]["uri"] == artist["uri"]


def test_single_service_or_unavailable_copies_do_not_override_exact_artist():
    title = "An Ambiguous Name"
    artist = media("spotify--account://artist/1", title)
    tracks = [media("spotify--a://track/1", title, "Other Artist"),
              media("spotify--b://track/2", title, "Other Artist"),
              {**media("apple_music://track/3", title, "Other Artist"),
               "search_availability": "reported_unavailable"}]
    result = rank(title, {"artists": [artist], "tracks": tracks}, 40)
    assert result["top_result"]["item"]["uri"] == artist["uri"]


def test_explicit_media_query_preserves_scope_and_only_requested_kind(monkeypatch):
    calls = []
    title = "A Shared Title"
    def command(name, **args):
        calls.append(args)
        instance = "apple_music--qpuX24cG"
        return {"artists": [scoped_media("apple_music://artist/123", title, instance)],
                "playlists": [scoped_media("apple_music://playlist/pl.123", title, instance)],
                "tracks": [scoped_media("apple_music://track/123", title, instance,
                                        "Other Artist")]}

    monkeypatch.setattr(server.client, "command", command)
    for query in ("playlist: A Shared Title", "playlist A Shared Title",
                  "A Shared Title playlist", "find me the playlist A Shared Title"):
        result = server.search_v2(query, "apple", profile="david")
        assert result["top_result"]["kind"] == "playlists"
        assert result["media_intent"] == "playlists"
        assert not result["artists"] and not result["tracks"]
    assert len(calls) == 4 and all(c["search_query"] == title for c in calls)
    assert all(c["providers"] == ["library", "apple_music--qpuX24cG"] for c in calls)
    assert server.media_query("Song 2") == ("", "Song 2")
    assert server.media_query("The Playlist") == ("", "The Playlist")
    assert server.media_query("spotify:track:example") == ("", "spotify:track:example")
    assert rank("song: A Shared Title", {"tracks": [
        media("apple_music://track/123", title, "Other Artist")]}, 40)["top_result"]["kind"] == (
        "tracks"
    )


def test_curator_label_is_search_only_not_owner_identity():
    raw = {"name": "Example Mix", "uri": "spotify--account://playlist/1", "owner": "Spotify"}
    assert server._normalize_search_item(raw)["search_curator_label"] is True
    assert "owner" not in server._normalize_search_item(raw)
    assert "search_curator_label" not in server.normalize_item(raw)
    raw["owner"] = "Some User"
    assert "search_curator_label" not in server._normalize_search_item(raw)
    raw.update(uri="apple_music://playlist/pl.123", owner="Apple Music Jazz")
    assert server._normalize_search_item(raw)["search_curator_label"] is True
    raw["uri"] = "spotify://playlist/2"
    assert "search_curator_label" not in server._normalize_search_item(raw)


def test_playlist_collision_needs_independent_evidence_and_preserves_supported_artist():
    name = "An Exact Playlist Name"
    artist = media("spotify--a://artist/1", name)
    playlists = [
        media("spotify--a://playlist/2", name),
        {**media("spotify--a://playlist/3", name), "search_curator_label": True},
        media("apple_music://playlist/pl.1", name),
    ]
    tracks = [media(f"spotify--a://track/{i}", f"Song {i}", name) for i in range(5)]
    raw = {"artists": [artist], "playlists": playlists, "tracks": tracks}
    result = rank(name, raw, 40)
    assert result["top_result"]["item"]["uri"] == playlists[1]["uri"]
    assert result["artists"] == [artist]
    assert len(result["playlists"]) == 3
    assert rank(name, {**raw, "playlists": playlists[:2]}, 40)["top_result"]["kind"] == "artists"
    assert rank(name, {**raw, "artists": [{**artist, "favorite": True}]}, 40)[
        "top_result"
    ]["kind"] == "artists"
    tracks.append(media("apple_music://track/1", "Another Song", name))
    assert rank(name, raw, 40)["top_result"]["kind"] == "artists"


def _strong_spelling_fixture(typed, correct):
    artists = [media("spotify--a://artist/1", typed),
               media("spotify--a://artist/2", correct),
               media("apple_music://artist/123", correct)]
    tracks = [media(f"{domain}://track/{i}", f"Recording {i}", correct)
              for i, domain in enumerate(["apple_music", "spotify--a"] * 4)]
    return {"artists": artists, "tracks": tracks}


def test_strong_long_spelling_collision_ranks_corroborated_alternative_and_keeps_literal():
    raw = _strong_spelling_fixture("Example Arttist", "Example Artist")
    result = rank("Example Arttist", raw, 40)
    assert result["top_result"]["item"]["name"] == "Example Artist"
    assert result["suggested_query"] == "Example Artist"
    assert result["correction_reason"] == "artist_collision"
    assert result["artists"][1] == raw["artists"][0]
    raw["tracks"].append(media("spotify--a://track/literal", "Actual Song", "Example Arttist"))
    assert rank("Example Arttist", raw, 40)["top_result"]["item"]["name"] == "Example Arttist"
    assert "suggested_query" not in rank("Example Arttist", raw, 40)


def test_short_spelling_remains_literal_with_optional_strong_alternative():
    raw = _strong_spelling_fixture("Bex", "Bexx")
    result = rank("Bex", raw, 40)
    assert result["top_result"]["item"]["name"] == "Bex"
    assert result["suggested_query"] == "Bexx"
    assert result["correction_reason"] == "artist_alternative"
    raw["tracks"] = [i for i in raw["tracks"] if i["uri"].startswith("apple_music")]
    assert "suggested_query" not in rank("Bex", raw, 40)


def test_named_search_filters_foreign_and_unverified_native_rows_in_both_engines(monkeypatch):
    own = "spotify--ooVGVwHn"
    foreign = "spotify--Q5Eakxzw"
    right = scoped_media("spotify://track/own", "Song", own)
    contradictory = scoped_media(f"{foreign}://track/foreign", "Song", own)
    ambiguous = scoped_media("spotify://playlist/shared", "Shared", own)
    ambiguous["provider_mappings"].append({
        "provider_instance": foreign, "provider_domain": "spotify",
        "item_id": "shared", "available": True,
    })
    raw = {"tracks": [right, contradictory,
                      scoped_media("spotify://track/wrong", "Song", foreign),
                      media("spotify://track/unverified", "Song"),
                      scoped_media("apple_music://track/1", "Song", "apple_music--ydAVUe7w")],
           "playlists": [ambiguous]}
    calls = []

    def command(name, **args):
        calls.append(args)
        return raw

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_v2("Song", "spotify", profile="kaelah")
    assert [x["uri"] for x in data["tracks"]] == [f"{own}://track/own"]
    assert data["tracks"][0]["provider_instances"] == [own]
    assert not data["playlists"]
    assert data["search_meta"]["scope_filtered_count"] == 5
    assert data["search_meta"]["status"] == "partial"
    assert calls[0]["providers"] == ["library", own]
    legacy = server.search("Song", "spotify", profile="kaelah")
    assert [x["uri"] for x in legacy["tracks"]] == [f"{own}://track/own"]
    assert not legacy["playlists"]


def test_shareable_link_scope_refusal_and_no_text_fallback(monkeypatch):
    url = "https://open.spotify.com/track/public-id"
    own = "spotify--ooVGVwHn"
    foreign = "spotify--Q5Eakxzw"
    calls = []

    def command(name, **args):
        calls.append(args)
        return {"tracks": [scoped_media(f"{foreign}://track/public-id", "Song", foreign)]}

    monkeypatch.setattr(server.client, "command", command)
    for query, profile, provider in ((url, "alexis", "apple"),
                                     (url, "alexis", "all"),
                                     ("https://music.apple.com/us/album/example/1", "kaelah", "all"),
                                     (f"{foreign}://track/public-id", "kaelah", "spotify")):
        data = server.search_v2(query, provider, profile=profile)
        assert not data["tracks"] and data["search_meta"]["reference_outside_scope"]
        assert data["search_meta"]["upstream_calls"] == 0
        assert not server.search(query, provider, profile=profile)["tracks"]
    assert not calls
    data = server.search_v2(url, "spotify", profile="kaelah")
    assert not data["tracks"] and data["search_meta"]["scope_filtered_count"] == 1
    assert len(calls) == 1
    assert calls[0]["search_query"] == url and calls[0]["providers"] == ["library", own]
    data = server.search_v2(url, "spotify", profile="david")
    assert [x["uri"] for x in data["tracks"]] == [f"{foreign}://track/public-id"]
    assert len(calls) == 2


def test_all_four_profiles_accept_verified_native_catalog_rows(monkeypatch):
    instances = server.FAVORITE_ACCOUNT_INSTANCES
    all_instances = [i for values in instances.values() for i in values]

    def command(name, **args):
        return {"tracks": [scoped_media(i.split("--")[0] + "://track/" + str(n),
                                        "Song", i) for n, i in enumerate(all_instances)]}

    monkeypatch.setattr(server.client, "command", command)
    for profile, sources in instances.items():
        for source in sources:
            provider = "apple" if source.startswith("apple_music--") else "spotify"
            data = server.search_v2("Song", provider, profile=profile)
            assert len(data["tracks"]) == 1
            assert data["tracks"][0]["provider_instances"] == [source]
            assert data["tracks"][0]["uri"].startswith(source + "://track/")


def test_single_service_everyone_rejects_foreign_native_results(monkeypatch):
    monkeypatch.setattr(server.client, "command", lambda *a, **k: {"tracks": [
        media("apple_music://track/1", "Song"), media("spotify://track/2", "Song"),
    ]})
    for result in (server.search_v2("Song", "apple"), server.search("Song", "apple")):
        assert [x["uri"] for x in result["tracks"]] == ["apple_music://track/1"]
    assert len(server.search_v2("Song")["tracks"]) == 2
