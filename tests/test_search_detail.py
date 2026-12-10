"""Read-only review uses exact native album identities and scoped mappings."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "standalone"))
spec = importlib.util.spec_from_file_location(
    "detail_test_server", ROOT / "standalone/server.py"
)
assert spec and spec.loader
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)

APPLE = "apple_music--qpuX24cG"
ALEXIS = "apple_music--ydAVUe7w"
SPOTIFY = "spotify--ooVGVwHn"


def item(kind, ident, source=APPLE, **extra):
    return {
        "uri": f"{source.split('--')[0]}://{kind}/{ident}",
        "media_type": kind, "name": f"{kind} {ident}",
        "provider_mappings": [{"provider_instance": source,
                               "provider_domain": source.split("--")[0],
                               "item_id": ident, "available": True}],
        **extra,
    }


def test_song_uses_full_metadata_album_id_and_only_reads(monkeypatch):
    album = item("album", "123", name="Abbey Road", version="Remastered", year=1969)
    song = item("track", "456", name="Here Comes the Sun", album=album)
    other = item("track", "789", album=album, track_number=2, duration=190)
    wrong = item("track", "999", album=item("album", "different"))
    other_account = item("track", "777", ALEXIS, album=album)
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if name == "music/item_by_uri":
            return song
        assert name == "music/albums/album_tracks"
        return [song, other, wrong, other_account]

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_detail("apple_music://track/456", "david", "apple", APPLE)
    assert calls == [
        ("music/item_by_uri", {"uri": f"{APPLE}://track/456", "allow_update_metadata": False}),
        ("music/albums/album_tracks", {"item_id": "123",
                                       "provider_instance_id_or_domain": APPLE,
                                       "in_library_only": False}),
    ]
    assert result["selected"]["uri"] == f"{APPLE}://track/456"
    assert result["album"]["uri"] == f"{APPLE}://album/123"
    assert result["album"]["version"] == "Remastered"
    assert result["album"]["year"] == 1969
    assert [track["uri"] for track in result["tracks"]] == [
        f"{APPLE}://track/456", f"{APPLE}://track/789"
    ]
    assert "Some tracks" in result["notice"]


def test_compact_album_mapping_fetches_exact_id_not_title(monkeypatch):
    album = item("album", "123")
    song = item("track", "456", album={
        "uri": "apple_music://album/123", "media_type": "album", "name": "Album",
    })
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if name == "music/albums/album_tracks":
            return [item("track", "456", album=album)]
        return album if args["uri"].endswith("/123") else song

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_detail(f"{APPLE}://track/456", "david")
    assert len(calls) == 3
    assert calls[1][1]["uri"] == f"{APPLE}://album/123"
    assert result["tracks"][0]["uri"] == result["selected"]["uri"]


@pytest.mark.parametrize("uri,profile,provider,hint", [
    ("https://example.org/album/123", "all", "all", ""),
    ("apple_music://album/Abbey Road", "all", "all", APPLE),
    ("apple_music://album/123", "all", "all", ""),
    (f"{ALEXIS}://track/123", "david", "all", ""),
    ("apple_music://track/123", "david", "all", ALEXIS),
    (f"{SPOTIFY}://album/123", "all", "apple", ""),
    ("library://album/123", "david", "all", ""),
    ("library://track/123", "all", "spotify", ""),
])
def test_wrong_source_or_nonexact_uri_rejected_before_lookup(monkeypatch, uri, profile,
                                                              provider, hint):
    def command(*args, **kwargs):
        pytest.fail("Out-of-scope request must not be dispatched")

    monkeypatch.setattr(server.client, "command", command)
    with pytest.raises(ValueError):
        server.search_detail(uri, profile, provider, hint)


def test_wrong_returned_account_rejected(monkeypatch):
    monkeypatch.setattr(server.client, "command", lambda *a, **kw: item("album", "123", ALEXIS))
    with pytest.raises(server.MAError):
        server.search_detail(f"{APPLE}://album/123", "david")


def test_missing_exact_album_does_not_guess(monkeypatch):
    song = item("track", "456", album={
        "uri": "apple_music://album/Abbey Road", "name": "Abbey Road", "media_type": "album"
    })
    calls = []

    def command(name, **args):
        calls.append(name)
        return song

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_detail(f"{APPLE}://track/456", "david")
    assert calls == ["music/item_by_uri"]
    assert result["album"] is None and not result["tracks"]
    assert result["selected"]["uri"] == f"{APPLE}://track/456"
    assert result["notice"]


def test_library_album_and_unavailable_track_evidence(monkeypatch):
    album = {"uri": "library://album/123", "name": "Saved Album", "media_type": "album"}
    track = item("track", "456", album=album, track_number=1)
    track["provider_mappings"][0]["available"] = False

    def command(name, **args):
        return album if name == "music/item_by_uri" else [track]

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_detail("library://album/123")
    assert result["album"]["uri"] == "library://album/123"
    assert result["tracks"][0]["search_availability"] == "reported_unavailable"


def test_album_list_failure_keeps_reviewed_identity(monkeypatch):
    def command(name, **args):
        if name == "music/item_by_uri":
            return item("album", "123")
        raise server.MAError("temporary")

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_detail(f"{APPLE}://album/123", "david")
    assert result["album"]["uri"] == f"{APPLE}://album/123"
    assert not result["tracks"] and "unavailable" in result["notice"]


def test_bounded_track_list_and_duplicate_removal(monkeypatch):
    album = item("album", "123")
    track = item("track", "456", album=album)

    def command(name, **args):
        return album if name == "music/item_by_uri" else [track] * 201

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_detail(f"{APPLE}://album/123", "david")
    assert result["truncated"] and len(result["tracks"]) == 1
