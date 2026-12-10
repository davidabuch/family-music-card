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
        return {"artists": [media("apple_music://artist/1", "The Eagles")]}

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
