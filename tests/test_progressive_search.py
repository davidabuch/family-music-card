"""Progressive source delivery tests use controlled events, never real providers."""
import importlib.util
import json
import sys
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "standalone"))
spec = importlib.util.spec_from_file_location(
    "progressive_test_server", ROOT / "standalone/server.py"
)
assert spec and spec.loader
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


def candidate(source, suffix="1"):
    return {"uri": f"{source}://track/{suffix}", "name": "Hotel California",
            "version": "", "duration": 391, "media_type": "track",
            "artists": [{"name": "Eagles"}], "external_ids": [["isrc", "USABC2400001"]],
            "metadata": {"explicit": False}}


def candidates(source):
    return {"tracks": [candidate(source)]}


def test_stream_releases_fast_provider_before_slow_provider_and_consolidates(monkeypatch):
    release, apple_seen = threading.Event(), threading.Event()
    calls = []
    snapshots = []

    def command(name, **args):
        calls.append(args["providers"])
        source = args["providers"][0]
        if source == "spotify":
            assert release.wait(5)
        return candidates(source)

    def emit(snapshot):
        snapshots.append(snapshot)
        if snapshot["search_meta"]["source_states"]["apple_music"] == "results_returned":
            apple_seen.set()

    monkeypatch.setattr(server.client, "command", command)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(server.progressive_shared_search, "Hotel California", emit)
        try:
            assert apple_seen.wait(5)
            assert not future.done()
            assert snapshots[-1]["search_meta"]["source_states"]["spotify"] == "pending"
        finally:
            release.set()
        result = future.result(timeout=5)
    assert len(result["tracks"]) == 1
    assert [item["uri"] for item in result["tracks"][0]["search_sources"]] == [
        "library://track/1", "apple_music://track/1", "spotify://track/1"
    ]
    assert len(calls) == 3
    assert result["search_meta"]["stage"] == "full"
    assert result["search_meta"]["catalog_completeness_unverified"]


def test_failed_provider_retains_other_sources_and_does_not_retry(monkeypatch):
    calls = []

    def command(name, **args):
        source = args["providers"][0]
        calls.append(source)
        if source == "apple_music":
            raise server.MAError("temporary failure")
        return candidates(source)

    monkeypatch.setattr(server.client, "command", command)
    result = server.progressive_shared_search("Hotel California", lambda value: None)
    assert result["search_meta"]["source_states"]["apple_music"] == "request_failed"
    assert result["search_meta"]["status"] == "partial"
    assert result["search_meta"]["fallback_calls"] == 0
    assert sorted(calls) == sorted(server.PROGRESSIVE_SOURCES)
    assert len(result["tracks"][0]["search_sources"]) == 2


def test_empty_provider_is_unconfirmed_not_permanently_unavailable(monkeypatch):
    def command(name, **args):
        source = args["providers"][0]
        return {} if source == "spotify" else candidates(source)

    monkeypatch.setattr(server.client, "command", command)
    result = server.progressive_shared_search("Hotel California", lambda value: None)
    assert result["search_meta"]["source_states"]["spotify"] == "empty_or_unconfirmed"
    assert result["search_meta"]["status"] == "partial"
    assert result["search_meta"]["catalog_completeness_unverified"]


def test_arrival_order_does_not_change_final_order_or_identity():
    parts = {source: candidates(source) for source in server.PROGRESSIVE_SOURCES}
    reversed_parts = dict(reversed(list(parts.items())))
    assert server._merge_progressive_parts(parts) == server._merge_progressive_parts(reversed_parts)


def test_source_scope_and_uri_rejection(monkeypatch):
    monkeypatch.setattr(server.client, "command", lambda *a, **kw: {
        "tracks": [candidate("apple_music"), candidate("spotify"), candidate("library")]
    })
    result = server._shared_search_candidates("Hotel California", ["apple_music"], 40)
    assert [i["uri"] for i in result["tracks"]] == ["apple_music://track/1"]
    assert not server._progressive_allowed("Hotel California", "all", "david")
    assert not server._progressive_allowed("Hotel California", "spotify", "all")
    assert not server._progressive_allowed("https://open.spotify.com/track/1", "all", "all")


def test_progressive_cache_has_no_cross_stage_or_partial_reuse(monkeypatch):
    monkeypatch.setattr(server, "SEARCH_CACHE", server.SearchCache())
    calls = []

    def command(name, **args):
        calls.append(args["providers"])
        return candidates(args["providers"][0])

    monkeypatch.setattr(server.client, "command", command)
    first = server.cached_progressive_search("Hotel California", lambda value: None)
    second = server.cached_progressive_search("Hotel California", lambda value: None)
    assert first["search_meta"]["cache"] == "miss"
    assert second["search_meta"]["cache"] == "hit"
    assert len(calls) == 3
    assert server.cached_library_preview("Hotel California")["search_meta"]["cache"] == "miss"
    assert len(calls) == 4


def test_http_stream_flushes_before_final_and_rejects_named_profile(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(server, "SEARCH_CACHE", server.SearchCache())
    monkeypatch.setattr(server, "PROGRESSIVE_SEARCH_SLOT", threading.BoundedSemaphore(1))

    def command(name, **args):
        source = args["providers"][0]
        if source == "spotify":
            assert release.wait(5)
        return candidates(source)

    monkeypatch.setattr(server.client, "command", command)
    http = server.FamilyMusicHTTPServer(("127.0.0.1", 0), server.Handler)
    worker = threading.Thread(target=http.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{http.server_port}/api/search-stream?q=Hotel%20California"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url + "&profile=david", timeout=5)
        assert error.value.code == 400
        with urllib.request.urlopen(url, timeout=5) as response:
            assert response.headers["Content-Type"].startswith("application/x-ndjson")
            first = json.loads(response.readline())
            second = json.loads(response.readline())
            assert first["event"] == second["event"] == "snapshot"
            assert first["data"]["search_meta"]["source_states"]["spotify"] == "pending"
            assert (second["data"]["search_meta"]["source_states"]["apple_music"]
                    == "results_returned")
            # A second stream cannot exceed the admitted provider worker budget.
            with pytest.raises(urllib.error.HTTPError) as busy:
                urllib.request.urlopen(url, timeout=5)
            assert busy.value.code == 503
            release.set()
            rest = [json.loads(line) for line in response]
            assert rest[-1]["event"] == "complete"
            assert len(rest[-1]["data"]["tracks"][0]["search_sources"]) == 3
    finally:
        release.set()
        http.shutdown()
        http.server_close()
        worker.join(timeout=5)


def test_progressive_explicit_playlist_intent_uses_same_term_for_each_source(monkeypatch):
    calls = []
    def command(name, **args):
        calls.append(args)
        source = args["providers"][0]
        return {"playlists": [{"uri": f"{source}://playlist/1", "name": "Example Mix"}],
                "tracks": [candidate(source)]}

    monkeypatch.setattr(server.client, "command", command)
    result = server.progressive_shared_search("Example Mix playlist", lambda value: None)
    assert len(calls) == 3
    assert all(c["search_query"] == "Example Mix" for c in calls)
    assert result["top_result"]["kind"] == "playlists"
    assert not result["tracks"]
    assert result["search_meta"]["fallback_calls"] == 0
