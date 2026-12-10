"""Remaining independent Search 2.0 acceptance cases.

20 identity, 15 availability, 20 resilience cases. Deterministic fixtures,
not evidence of physical playback, external-provider completeness or cold SLA.
"""
import copy
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "standalone"))
spec = importlib.util.spec_from_file_location("acceptance_server", ROOT / "standalone/server.py")
assert spec and spec.loader
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
rank = server.enhanced_search.__globals__["rank"]


def recording(uri, **changes):
    item = {
        "name": "A Recording", "uri": uri, "version": "", "duration": 200,
        "artists": [{"name": "An Artist"}], "explicit": False,
        "external_ids": [["isrc", "USABC2400001"]],
    }
    item.update(changes)
    return item


IDENTITY = [
    ("same-recording", {}, 1),
    ("same-id-case", {"external_ids": [["isrc", "usabc2400001"]]}, 1),
    ("different-isrc", {"external_ids": [["isrc", "USABC2400002"]]}, 2),
    ("missing-isrc", {"external_ids": []}, 2),
    ("invalid-isrc", {"external_ids": [["isrc", "123"]]}, 2),
    ("multiple-isrc", {"external_ids": [["isrc", "USABC2400001"],
                                      ["isrc", "USABC2400002"]]}, 2),
    ("different-duration", {"duration": 240}, 2),
    ("two-second-tolerance", {"duration": 202}, 1),
    ("three-second-difference", {"duration": 203}, 2),
    ("unknown-duration", {"duration": None}, 2),
    ("remaster", {"version": "Remastered"}, 2),
    ("live", {"version": "Live at Wembley"}, 2),
    ("radio-edit", {"version": "Radio Edit"}, 2),
    ("explicit-conflict", {"explicit": True}, 2),
    ("unknown-rating", {"explicit": None}, 1),
    ("different-artist", {"artists": [{"name": "Other Artist"}]}, 2),
    ("missing-artist", {"artists": []}, 2),
    ("different-title", {"name": "A Different Recording"}, 2),
    ("different-album-barcode", {"external_ids": [["barcode", "123456789013"]]}, 2),
    ("same-album-barcode", {"external_ids": [["barcode", "123456789012"]]}, 1),
]


@pytest.mark.parametrize("label,changes,count", IDENTITY, ids=[v[0] for v in IDENTITY])
def test_identity_acceptance(label, changes, count):
    kind = "albums" if "barcode" in label else "tracks"
    singular = kind[:-1]
    common = {"external_ids": [["barcode", "123456789012"]]} if kind == "albums" else {}
    a = recording(f"apple_music://{singular}/1", **common)
    b = recording(f"spotify://{singular}/2", **{**common, **changes})
    original = copy.deepcopy([a, b])
    items = rank("A Recording", {kind: [a, b]}, 40)[kind]
    assert len(items) == count
    sources = [s["uri"] for item in items for s in item.get("search_sources", [item])]
    assert sorted(sources) == sorted([a["uri"], b["uri"]])
    assert [a, b] == original


def mapping(instance, item_id, available):
    return {"provider_instance": instance, "provider_domain": instance.split("--")[0],
            "item_id": item_id, "available": available}


AVAILABILITY = [
    ("no-mappings", "library://album/1", [], "unknown"),
    ("library-positive", "library://album/1", [mapping("apple_music--a", "1", True)],
     "reported_available"),
    ("library-negative", "library://album/1", [mapping("apple_music--a", "1", False)],
     "reported_unavailable"),
    ("library-mixed", "library://album/1",
     [mapping("apple_music--a", "1", False), mapping("spotify--b", "2", True)],
     "reported_available"),
    ("library-indeterminate", "library://album/1",
     [mapping("apple_music--a", "1", False), mapping("spotify--b", "2", None)],
     "unknown"),
    ("native-positive", "spotify--a://track/1", [mapping("spotify--a", "1", True)],
     "reported_available"),
    ("native-negative", "spotify--a://track/1", [mapping("spotify--a", "1", False)],
     "reported_unavailable"),
    ("native-other-account", "spotify--a://track/1", [mapping("spotify--b", "1", True)],
     "unknown"),
    ("native-other-id", "spotify--a://track/1", [mapping("spotify--a", "2", True)],
     "unknown"),
    ("domain-positive", "apple_music://track/1", [mapping("apple_music--a", "1", True)],
     "reported_available"),
    ("domain-other-service", "apple_music://track/1", [mapping("spotify--a", "1", True)],
     "unknown"),
    ("stale-library-evidence", "library://album/2066",
     [mapping("apple_music--a", "l.JXomtau", True)], "reported_available"),
]


@pytest.mark.parametrize("label,uri,mappings,expected", AVAILABILITY,
                         ids=[v[0] for v in AVAILABILITY])
def test_availability_metadata_acceptance(label, uri, mappings, expected):
    raw = {"name": "Saved music", "uri": uri, "favorite": True, "provider_mappings": mappings}
    original = copy.deepcopy(raw)
    item = server._normalize_search_item(raw)
    assert item["search_availability"] == expected
    assert item["uri"] == uri and item["favorite"] is True
    assert raw == original
    assert "search_availability" not in server.normalize_item(raw)


GROUP_AVAILABILITY = [
    ("available-over-unavailable", "reported_unavailable", "reported_available", 2),
    ("unknown-over-unavailable", "reported_unavailable", "unknown", 2),
    ("available-over-unknown", "reported_available", "unknown", 1),
]


@pytest.mark.parametrize("label,first,second,primary", GROUP_AVAILABILITY,
                         ids=[v[0] for v in GROUP_AVAILABILITY])
def test_availability_group_acceptance(label, first, second, primary):
    items = [recording("apple_music://track/1", search_availability=first),
             recording("spotify://track/2", search_availability=second)]
    result = rank("A Recording", {"tracks": items}, 40)
    assert len(result["tracks"]) == 1
    group = result["tracks"][0]
    assert group["uri"] == items[primary - 1]["uri"]
    assert group["search_sources"] == items
    assert result["top_result"]["item"]["uri"] == group["uri"]


CACHE_SCOPE = [
    ("same-key", ("song", "all", "all", 40), "hit"),
    ("query-isolation", ("other", "all", "all", 40), "miss"),
    ("provider-isolation", ("song", "apple", "all", 40), "miss"),
    ("profile-isolation", ("song", "all", "david", 40), "miss"),
    ("limit-isolation", ("song", "all", "all", 8), "miss"),
    ("stage-isolation", ("library-preview", "song", "all", "all", 8), "miss"),
]


def response(status="results", size=1):
    return {"tracks": [recording("spotify://track/1", name="x" * size)] if size else [],
            "search_meta": {"status": status}}


@pytest.mark.parametrize("label,key,expected", CACHE_SCOPE, ids=[v[0] for v in CACHE_SCOPE])
def test_resilience_scope_acceptance(label, key, expected):
    cache = server.SearchCache()
    calls = []

    def load():
        calls.append(1)
        return response()

    cache.get_or_load(("song", "all", "all", 40), load)
    result = cache.get_or_load(key, load)
    assert result["search_meta"]["cache"] == expected
    assert len(calls) == (1 if expected == "hit" else 2)


CACHE_STORAGE = [
    ("valid", "results", 1, 10000, "hit"),
    ("partial", "partial", 1, 10000, "miss"),
    ("empty", "results", 0, 10000, "miss"),
    ("oversized", "results", 2000, 500, "miss"),
]


@pytest.mark.parametrize("label,status,size,budget,expected", CACHE_STORAGE,
                         ids=[v[0] for v in CACHE_STORAGE])
def test_resilience_storage_acceptance(label, status, size, budget, expected):
    cache = server.SearchCache(max_bytes=budget)
    load = lambda: response(status, size)  # noqa: E731
    cache.get_or_load(("song",), load)
    assert cache.get_or_load(("song",), load)["search_meta"]["cache"] == expected


@pytest.mark.parametrize("elapsed,expected", [(29.99, "hit"), (30.0, "miss")])
def test_resilience_expiry_acceptance(elapsed, expected):
    now = [100.0]
    cache = server.SearchCache(ttl=30, clock=lambda: now[0])
    cache.get_or_load(("song",), response)
    now[0] += elapsed
    assert cache.get_or_load(("song",), response)["search_meta"]["cache"] == expected


@pytest.mark.parametrize("error", [TimeoutError, server.MAError])
def test_resilience_fallback_acceptance(error):
    calls = []

    def retrieve(query):
        calls.append(query)
        if len(calls) > 1:
            raise error("upstream unavailable")
        return {"tracks": [recording("spotify://track/1", name="Unrelated")]}

    result = server.enhanced_search("Unmatched Query", retrieve, 40, (server.MAError, TimeoutError))
    assert result["search_meta"]["status"] == "partial"
    assert result["tracks"][0]["uri"] == "spotify://track/1"
    assert len(calls) == 2


@pytest.mark.parametrize("query", ["Ea", "https://open.spotify.com/track/123", "spotify:track:123"])
def test_resilience_preview_admission_acceptance(query, monkeypatch):
    def reject(*args, **kwargs):
        raise AssertionError("preview dispatched upstream")

    monkeypatch.setattr(server.client, "command", reject)
    result = server.search_v2(query, library_preview=True)
    assert result["search_meta"]["upstream_calls"] == 0
    assert not result["tracks"]


def test_resilience_busy_search_does_not_take_shared_slot(monkeypatch):
    import threading

    search_slots = threading.BoundedSemaphore(2)
    assert search_slots.acquire() and search_slots.acquire()
    monkeypatch.setattr(server, "SEARCH_REQUEST_SLOTS", search_slots)
    handler = object.__new__(server.Handler)
    handler.path = "/api/search?q=music"
    responses = []
    handler._send_json = lambda value, status: responses.append((value, status))

    def reject():
        raise AssertionError("busy search took shared API slot")

    handler._acquire_request_slot = reject
    handler.do_GET()
    assert responses[0][1] == 503
    search_slots.release()
    search_slots.release()


def test_resilience_failed_cache_load_can_retry():
    cache = server.SearchCache()

    def fail():
        raise TimeoutError("temporary")

    with pytest.raises(TimeoutError):
        cache.get_or_load(("song",), fail)
    assert cache.get_or_load(("song",), response)["search_meta"]["cache"] == "miss"
    assert not cache._pending


def test_resilience_cache_entry_limit_and_copy_isolation():
    cache = server.SearchCache(max_entries=2)
    first = cache.get_or_load(("one",), response)
    first["tracks"][0]["name"] = "mutated"
    assert cache.get_or_load(("one",), response)["tracks"][0]["name"] == "x"
    cache.get_or_load(("two",), response)
    cache.get_or_load(("three",), response)
    assert len(cache._entries) == 2
    assert cache.get_or_load(("one",), response)["search_meta"]["cache"] == "miss"
