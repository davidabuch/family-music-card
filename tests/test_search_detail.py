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


def test_artist_uses_native_relations_and_preserves_editions(monkeypatch):
    artist = item("artist", "136975", name="The Beatles")
    album = item("album", "1", name="Abbey Road", year=1969, album_type="album")
    edition = item("album", "2", name="Abbey Road", version="2019 Mix", album_type="album")
    wrong = item("album", "3", ALEXIS)
    song = item("track", "4")
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if name == "music/item_by_uri":
            return artist
        if name == "music/artists/artist_albums":
            return [album, edition, wrong, album]
        return [song]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_detail(f"{APPLE}://artist/136975", "david", "apple")
    assert [name for name, _ in calls] == [
        "music/item_by_uri", "music/artists/artist_albums", "music/artists/top_tracks"
    ]
    assert all(args["provider_instance_id_or_domain"] == APPLE for _, args in calls[1:])
    assert [a["uri"] for a in data["albums"]] == [
        f"{APPLE}://album/1", f"{APPLE}://album/2"
    ]
    assert data["albums"][0]["year"] == 1969
    assert data["albums"][0]["album_type"] == "album"
    assert data["section_states"]["albums"] == "limited"
    assert data["top_tracks"][0]["uri"] == f"{APPLE}://track/4"


def test_saved_artist_offers_verified_native_catalog_and_library(monkeypatch):
    raw = {"uri": "library://artist/40", "media_type": "artist", "name": "The Beatles",
           "provider_mappings": [
               {"provider_instance": APPLE, "item_id": "136975", "available": True},
               {"provider_instance": APPLE, "item_id": "The Beatles", "available": True},
               {"provider_instance": ALEXIS, "item_id": "136975", "available": True},
               {"provider_instance": SPOTIFY, "item_id": "missing", "available": False},
           ]}
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if name == "music/item_by_uri":
            return raw
        if args["provider_instance_id_or_domain"] == "library":
            return [{"uri": "library://album/40", "media_type": "album", "name": "Saved"}] \
                if name.endswith("artist_albums") else []
        return [item("album", "1")] if name.endswith("artist_albums") else []

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_detail("library://artist/40")
    assert data["catalog"]["uri"] == f"{APPLE}://artist/136975"
    assert [c["uri"] for c in data["catalog_choices"]] == [
        "library://artist/40", f"{APPLE}://artist/136975", f"{ALEXIS}://artist/136975"
    ]
    assert data["albums"][0]["uri"] == f"{APPLE}://album/1"
    saved = server.search_detail("library://artist/40", catalog="library://artist/40")
    assert saved["tracks_label"] == "Saved songs"
    assert saved["albums"][0]["uri"] == "library://album/40"
    assert calls[-1][0] == "music/artists/artist_tracks"
    with pytest.raises(ValueError):
        server.search_detail("library://artist/40", catalog=f"{APPLE}://artist/unlinked")


def test_artist_catalog_failure_keeps_other_section_and_scope(monkeypatch):
    raw = item("artist", "136975", name="The Beatles")
    raw["provider_mappings"].append(
        {"provider_instance": ALEXIS, "item_id": "136975", "available": True}
    )

    def command(name, **args):
        if name == "music/item_by_uri":
            return raw
        if name == "music/artists/artist_albums":
            raise server.MAError("temporary")
        return [item("track", "1")]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_detail(f"{APPLE}://artist/136975", "david", "apple")
    assert len(data["catalog_choices"]) == 1
    assert data["section_states"]["albums"] == "request_failed"
    assert data["section_states"]["top_tracks"] == "returned"
    assert data["top_tracks"]
    with pytest.raises(ValueError):
        server.search_detail(f"{APPLE}://artist/136975", "david", "apple",
                             catalog=f"{ALEXIS}://artist/136975")


def test_artist_listing_is_bounded(monkeypatch):
    def command(name, **args):
        if name == "music/item_by_uri":
            return item("artist", "1")
        if name == "music/artists/artist_albums":
            return [item("album", str(i)) for i in range(201)]
        return [item("track", str(i)) for i in range(51)]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_detail(f"{APPLE}://artist/1", "david")
    assert len(data["albums"]) == 200 and len(data["top_tracks"]) == 50
    assert set(data["section_states"].values()) == {"limited"}

def test_similar_tracks_exact_scope_and_no_queue_commands(monkeypatch):
    seed = item("track", "seed")
    related = item("track", "other")
    wrong = item("track", "wrong", ALEXIS)
    unavailable = item("track", "unavailable")
    unavailable["provider_mappings"][0]["available"] = False
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if name == "music/item_by_uri":
            return seed
        assert name == "music/tracks/similar_tracks"
        return [seed, related, wrong, unavailable, related]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_discovery(f"{APPLE}://track/seed", "david", "apple")
    assert [x["uri"] for x in data["tracks"]] == [f"{APPLE}://track/other"]
    assert data["status"] == "limited"
    assert calls == [
        ("music/item_by_uri", {"uri": f"{APPLE}://track/seed", "allow_update_metadata": False}),
        ("music/tracks/similar_tracks", {"item_id": "seed",
                                        "provider_instance_id_or_domain": APPLE, "limit": 25}),
    ]
    with pytest.raises(ValueError):
        server.search_discovery(f"{ALEXIS}://track/seed", "david", "apple")
    with pytest.raises(ValueError):
        server.search_discovery(f"{APPLE}://track/seed", "david", "spotify")


def test_library_discovery_requires_explicit_verified_source(monkeypatch):
    seed = item("track", "seed")
    seed["uri"] = "library://track/1"
    seed["provider_mappings"].append(
        {"provider_instance": ALEXIS, "item_id": "other", "available": True}
    )
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if name == "music/item_by_uri":
            return seed
        assert args["provider_instance_id_or_domain"] == APPLE
        return [item("track", "similar")]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_discovery("library://track/1")
    assert data["status"] == "choose_source" and len(calls) == 1
    assert len(data["catalog_choices"]) == 2
    with pytest.raises(ValueError):
        server.search_discovery("library://track/1", catalog=f"{APPLE}://track/unlinked")
    data = server.search_discovery("library://track/1", catalog=f"{APPLE}://track/seed")
    assert data["status"] == "returned"
    assert data["tracks"][0]["uri"] == f"{APPLE}://track/similar"


@pytest.mark.parametrize("outcome,status", [
    ([], "empty_or_unconfirmed"),
    (None, "request_failed"),
    ([item("track", str(i)) for i in range(30)], "limited"),
])
def test_discovery_bounded_and_failure_isolated(monkeypatch, outcome, status):
    def command(name, **args):
        if name == "music/item_by_uri":
            return item("track", "seed")
        if outcome is None:
            raise server.MAError("temporary")
        return outcome

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_discovery(f"{APPLE}://track/seed", "david")
    assert data["status"] == status
    assert len(data["tracks"]) <= 25

def test_similar_artists_exact_scope_and_provider_filter(monkeypatch):
    seed = item("artist", "seed")
    related = item("artist", "other", name="Related")
    wrong = item("artist", "wrong", ALEXIS)
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if name == "music/item_by_uri":
            return seed
        assert name == "music/artists/similar_artists"
        return [seed, related, wrong, related]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_discovery(f"{APPLE}://artist/seed", "david", "apple")
    assert [a["uri"] for a in data["artists"]] == [f"{APPLE}://artist/other"]
    assert data["status"] == "limited"
    assert calls[-1] == ("music/artists/similar_artists", {
        "item_id": "seed", "provider_instance_id_or_domain": APPLE,
        "provider_filter": APPLE, "limit": 25,
    })


def test_spotify_related_artists_does_not_fallback(monkeypatch):
    calls = []

    def command(name, **args):
        calls.append(name)
        return item("artist", "seed", SPOTIFY)

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_discovery(f"{SPOTIFY}://artist/seed", "all", "spotify")
    assert data["status"] == "unsupported"
    assert not data["artists"]
    assert calls == ["music/item_by_uri"]


def test_saved_artist_discovery_requires_linked_source(monkeypatch):
    seed = item("artist", "seed")
    seed["uri"] = "library://artist/40"

    def command(name, **args):
        if name == "music/item_by_uri":
            return seed
        return [item("artist", "other")]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_discovery("library://artist/40")
    assert data["status"] == "choose_source" and not data["artists"]
    with pytest.raises(ValueError):
        server.search_discovery("library://artist/40", catalog=f"{APPLE}://artist/unlinked")
    data = server.search_discovery("library://artist/40", catalog=f"{APPLE}://artist/seed")
    assert data["status"] == "returned"
    assert data["artists"][0]["uri"] == f"{APPLE}://artist/other"

def test_era_filters_reported_album_years_without_guessing_or_playing(monkeypatch):
    artist = item("artist", "1", name="Eagles")
    albums = [
        item("album", "a", year=1970, album_type="album"),
        item("album", "b", year=1979, album_type="compilation"),
        item("album", "c", year=1976, album_type="live"),
        item("album", "d", year=1980, album_type="album"),
        item("album", "e", album_type="album", name="Best of 1975"),
        item("album", "f", year=1975, album_type="single"),
        item("album", "g", year=1978, album_type="album", version="Single"),
        item("album", "h", year=1976, album_type="unknown"),
        item("album", "i", year=1976, album_type="album", version="Expanded"),
        item("album", "j", ALEXIS, year=1976, album_type="album"),
        item("album", "k", year=0, album_type="album"),
        item("album", "l", year=True, album_type="album"),
        item("album", "m", year=1977, album_type="soundtrack"),
    ]
    calls = []

    def command(name, **args):
        calls.append((name, args))
        return artist if name == "music/item_by_uri" else albums

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_detail(f"{APPLE}://artist/1", "david", "apple", era="1970-1979")
    assert [a["uri"] for a in data["albums"]] == [
        f"{APPLE}://album/{i}" for i in ("a", "b", "c", "i", "m")
    ]
    assert data["era"] == {
        "from": 1970, "to": 1979, "scanned": 12, "unknown_year": 3,
        "outside_era": 1, "other_release": 3, "matched": 5,
    }
    assert data["section_states"] == {"albums": "limited"}
    assert not data["top_tracks"]
    assert [name for name, _ in calls] == [
        "music/item_by_uri", "music/artists/artist_albums"
    ]
    assert calls[-1][1]["provider_instance_id_or_domain"] == APPLE
    exact = server.search_detail(f"{APPLE}://artist/1", "david", era="1976-1976")
    assert [a["uri"] for a in exact["albums"]] == [
        f"{APPLE}://album/c", f"{APPLE}://album/i"
    ]


def test_era_shared_seed_requires_explicit_scoped_source(monkeypatch):
    raw = {"uri": "library://artist/1", "media_type": "artist", "name": "Eagles",
           "provider_mappings": [
               {"provider_instance": APPLE, "item_id": "1", "available": True},
               {"provider_instance": ALEXIS, "item_id": "1", "available": True},
           ]}
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if name == "music/item_by_uri":
            return raw
        return [item("album", "1", year=1976, album_type="album")]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_detail("library://artist/1", era="1970-1979")
    assert data["catalog"] is None
    assert data["era"]["choose_source"] is True
    assert len(calls) == 1
    assert [c["uri"] for c in data["catalog_choices"]] == [
        "library://artist/1", f"{APPLE}://artist/1", f"{ALEXIS}://artist/1"
    ]
    data = server.search_detail("library://artist/1",
                                catalog=f"{APPLE}://artist/1", era="1970-1979")
    assert data["era"]["matched"] == 1
    with pytest.raises(ValueError, match="not linked"):
        server.search_detail("library://artist/1",
                             catalog=f"{APPLE}://artist/unlinked", era="1970-1979")
    with pytest.raises(ValueError, match="outside selected search scope"):
        server.search_detail("library://artist/1", "david", era="1970-1979")
    with pytest.raises(ValueError, match="outside selected account"):
        server.search_detail(f"{ALEXIS}://artist/1", "david", era="1970-1979")


@pytest.mark.parametrize("era", ["1970", "1971-1979", "1970-1980",
                                "1979-1970", "0000-0000", "1970-NaN"])
def test_invalid_era_rejected_before_provider_call(monkeypatch, era):
    def command(*args, **kwargs):
        pytest.fail("invalid era must not call MA")

    monkeypatch.setattr(server.client, "command", command)
    with pytest.raises(ValueError):
        server.search_detail(f"{APPLE}://artist/1", "david", era=era)


def test_era_rejects_track_seed_before_provider_call(monkeypatch):
    def command(*args, **kwargs):
        pytest.fail("track seed must not call MA for an album era")

    monkeypatch.setattr(server.client, "command", command)
    with pytest.raises(ValueError):
        server.search_detail(f"{APPLE}://track/1", "david", era="1970-1979")


def test_era_listing_failure_distinct_from_zero_matches(monkeypatch):
    def command(name, **args):
        if name == "music/item_by_uri":
            return item("artist", "1")
        raise server.MAError("temporary provider problem")

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_detail(f"{APPLE}://artist/1", "david", era="1970-1979")
    assert data["section_states"] == {"albums": "request_failed"}
    assert data["era"]["matched"] == 0
    assert data["albums"] == []

def _genre_fixture(ident="12", name="Classic Rock", content_type=None):
    return {"uri": f"library://genre/{ident}", "media_type": "genre",
            "name": name, "content_type": content_type}


def _genre_album(ident, year, album_type="album"):
    return {"uri": f"library://album/{ident}", "media_type": "album",
            "name": f"Album {ident}", "year": year, "album_type": album_type}


def test_genre_choice_requires_native_music_taxonomy_and_no_automatic_listing(monkeypatch):
    calls = []

    def command(name, **args):
        calls.append((name, args))
        return [_genre_fixture(), _genre_fixture("13", "Rock", "music"),
                _genre_fixture("14", "Rock", "podcast"),
                _genre_fixture("invalid"), _genre_fixture()]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_genre("classic rock")
    assert data["status"] == "choose_genre"
    assert data["choices"] == [{"id": "12", "name": "Classic Rock"},
                               {"id": "13", "name": "Rock"}]
    assert not data["items"] and data["selected"] is None
    assert data["taxonomy_evidence"] == {"received": 5, "rejected": 2, "verified": 2}
    assert data["limited"] is True
    assert calls == [("music/genres/library_items", {
        "search": "classic rock", "content_type": "music", "hide_empty": True,
        "limit": 26, "offset": 0, "summary": False,
    })]


def test_genre_era_uses_verified_library_ids_and_album_years(monkeypatch):
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if name == "music/genres/library_items":
            return [_genre_fixture()]
        return [_genre_album("1", 1970), _genre_album("2", 1979, "compilation"),
                _genre_album("3", 1980), _genre_album("4", None),
                _genre_album("5", 1976, "single"), _genre_album("1", 1970),
                item("album", "6", year=1975, album_type="album")]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_genre("classic rock", kind="albums",
                               genre_id="12", era="1970-1979")
    assert data["selected"] == {"id": "12", "name": "Classic Rock"}
    assert data["status"] == "limited"
    assert [a["uri"] for a in data["items"]] == ["library://album/1", "library://album/2"]
    assert data["era_stats"] == {"from": 1970, "to": 1979, "scanned": 5,
                                 "unknown_year": 1, "outside_era": 1,
                                 "other_release": 1, "matched": 2}
    assert calls[-1] == ("music/albums/library_items", {
        "genre": 12, "limit": 201, "offset": 0, "summary": False,
    })
    assert len(calls) == 2


@pytest.mark.parametrize("profile,provider", [("david", "all"), ("all", "apple"),
                                             ("kaelah", "spotify")])
def test_genre_does_not_widen_account_or_provider_scope(monkeypatch, profile, provider):
    monkeypatch.setattr(server.client, "command",
                        lambda *a, **k: pytest.fail("No genre read outside Everyone/All"))
    result = server.search_genre("jazz", profile, provider)
    assert result["status"] == "scope_unsupported"
    assert result["items"] == [] and result["choices"] == []


def test_genre_rejects_unverified_choice_and_invalid_requests(monkeypatch):
    calls = []

    def command(name, **args):
        calls.append(name)
        return [_genre_fixture()]

    monkeypatch.setattr(server.client, "command", command)
    with pytest.raises(ValueError, match="verified search results"):
        server.search_genre("rock", genre_id="13")
    assert calls == ["music/genres/library_items"]
    calls.clear()
    for kwargs in ({"genre_id": "0"}, {"genre_id": "1;2"}, {"kind": "playlists"},
                   {"era": "1970-1979"}, {"kind": "albums", "era": "1970-1980"},
                   {"profile": "invalid"}):
        with pytest.raises(ValueError):
            server.search_genre("rock", **kwargs)
    assert not calls


def test_genre_bounded_listing_and_failure_distinction(monkeypatch):
    def command(name, **args):
        if name == "music/genres/library_items":
            return [_genre_fixture()]
        return [{"uri": f"library://track/{i}", "media_type": "track",
                 "name": f"Track {i}"} for i in range(1, 102)]

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_genre("rock", genre_id="12")
    assert result["status"] == "limited" and len(result["items"]) == 100

    def failed(name, **args):
        if name == "music/genres/library_items":
            return [_genre_fixture()]
        raise server.MAError("temporary")

    monkeypatch.setattr(server.client, "command", failed)
    result = server.search_genre("rock", genre_id="12")
    assert result["status"] == "request_failed" and result["selected"]["id"] == "12"
    monkeypatch.setattr(server.client, "command", lambda *a, **k: [])
    assert server.search_genre("rock")["status"] == "empty_or_unconfirmed"


def test_genre_conflicting_taxonomy_not_reported_as_no_matches(monkeypatch):
    monkeypatch.setattr(server.client, "command", lambda *a, **k: [
        _genre_fixture("12", "Jazz", "podcast"), _genre_fixture("13", "Jazz", "audiobook"),
    ])
    result = server.search_genre("jazz")
    assert result["status"] == "unverified_taxonomy"
    assert result["taxonomy_evidence"] == {"received": 2, "rejected": 2, "verified": 0}
    assert not result["choices"]

def _curated_category(source, ident="dinner", name="Dinner Jazz"):
    return {"media_type": "folder", "item_id": ident, "name": name,
            "provider": source, "path": f"{source}://categories/{ident}"}


def test_curated_sources_are_explicit_and_scoped(monkeypatch):
    monkeypatch.setattr(server.client, "command",
                        lambda *a, **k: pytest.fail("source must be selected first"))
    result = server.search_curated("relaxing jazz for dinner", "david")
    assert result["status"] == "choose_source"
    assert {s["id"] for s in result["sources"]} == set(
        server.FAVORITE_ACCOUNT_INSTANCES["david"]
    )
    assert not result["items"] and not result["categories"]
    result = server.search_curated("", "kaelah", "spotify", "stations")
    assert result["status"] == "scope_unsupported"
    with pytest.raises(ValueError, match="outside selected account"):
        server.search_curated("jazz", "david", source=ALEXIS)
    with pytest.raises(ValueError):
        server.search_curated("jazz", category="dinner")


def test_curated_spotify_requires_verified_category_and_exact_playlist_mapping(monkeypatch):
    source = server.FAVORITE_ACCOUNT_INSTANCES["kaelah"][0]
    other = server.FAVORITE_ACCOUNT_INSTANCES["david"][0]
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if args["path"] == f"{source}://categories":
            return [{"name": ".."}, _curated_category(source),
                    _curated_category(other, "foreign"),
                    _curated_category(source, "dinner"),
                    _curated_category(source, "rock", "Rock")]
        return [item("playlist", "one", source, name="Jazz for Dinner"),
                item("playlist", "two", other, name="Dinner"),
                item("playlist", "one", source),
                item("playlist", "three", source, name="Other music")]

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_curated("relaxing jazz for dinner", "kaelah", source=source)
    assert result["status"] == "choose_category" and result["limited"]
    assert [{k: v for k, v in c.items() if k != "context_evidence"}
            for c in result["categories"]] == [
        {"id": "dinner", "name": "Dinner Jazz", "matched_terms": ["dinner", "jazz"]},
        {"id": "rock", "name": "Rock", "matched_terms": []},
    ]
    assert len(calls) == 1 and not result["items"]
    assert result["semantic"]["state"] == "structured"
    assert len(result["categories"][0]["context_evidence"]["matched"]) == 2
    assert result["categories"][0]["context_evidence"]["missing"] == [
        {"kind": "mood", "value": "relaxing"}
    ]
    with pytest.raises(ValueError, match="verified native listing"):
        server.search_curated("jazz", "kaelah", source=source, category="foreign")
    assert len(calls) == 2
    result = server.search_curated("jazz for dinner", "kaelah",
                                   source=source, category="dinner")
    assert [x["uri"] for x in result["items"]] == [
        f"{source}://playlist/one", f"{source}://playlist/three",
    ]
    assert result["items"][0]["matched_terms"] == ["dinner", "jazz"]
    assert result["items"][1]["matched_terms"] == []
    assert all(m["origin"] == "category" for m in
               result["items"][1]["context_evidence"]["matched"])
    assert calls[-2:] == [
        ("music/browse", {"path": f"{source}://categories"}),
        ("music/browse", {"path": f"{source}://categories/dinner"}),
    ]


def test_curated_apple_returns_only_native_account_station_playlists(monkeypatch):
    calls = []

    def command(name, **args):
        calls.append((name, args))
        return [{"name": ".."}, item("playlist", "ra.123", APPLE, name="Jazz Station"),
                item("playlist", "ra.456", ALEXIS, name="Other account"),
                item("playlist", "ordinary", APPLE), item("track", "ra.789", APPLE)]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_curated("jazz", "david", "apple", source=APPLE)
    assert data["source"]["kind"] == "stations"
    assert [x["uri"] for x in data["items"]] == [f"{APPLE}://playlist/ra.123"]
    assert data["items"][0]["matched_terms"] == ["jazz"]
    assert data["status"] == "limited"
    assert calls == [("music/browse", {"path": f"{APPLE}://stations"})]
    with pytest.raises(ValueError):
        server.search_curated("", "david", source=APPLE, category="jazz")


def test_curated_empty_failure_and_bounds(monkeypatch):
    source = server.FAVORITE_ACCOUNT_INSTANCES["kaelah"][0]
    monkeypatch.setattr(server.client, "command", lambda *a, **k: [{"name": ".."}])
    assert server.search_curated("", source=source)["status"] == "empty_or_unconfirmed"
    monkeypatch.setattr(server.client, "command", lambda *a, **k: [
        _curated_category(source, str(i), f"Genre {i}") for i in range(60)
    ])
    result = server.search_curated("", source=source)
    assert len(result["categories"]) == 50 and result["limited"]

    def fail(*a, **k):
        raise server.MAError("temporary")

    monkeypatch.setattr(server.client, "command", fail)
    result = server.search_curated("", source=source)
    assert result["status"] == "request_failed" and not result["items"]

def test_curated_multi_facet_ranking_reuses_one_category_read(monkeypatch):
    source = server.FAVORITE_ACCOUNT_INSTANCES["david"][0]
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if args["path"] == f"{source}://categories":
            return [_curated_category(source, "jazz", "Jazz"),
                    _curated_category(source, "chill", "Chill")]
        return [item("playlist", "1", source, name="Jazz Classics"),
                item("playlist", "2", source, name="Smooth Jazz Chill"),
                item("playlist", "3", source, name="Relaxing Jazz Dinner")]

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_curated("relaxing jazz for dinner", "david",
                                   source=source, category="jazz")
    assert [x["name"] for x in result["items"]] == [
        "Relaxing Jazz Dinner", "Smooth Jazz Chill", "Jazz Classics",
    ]
    assert [len(x["context_evidence"]["matched"]) for x in result["items"]] == [3, 2, 1]
    assert result["items"][1]["context_evidence"]["missing"] == [
        {"kind": "occasion", "value": "dinner"},
    ]
    assert len(calls) == 2

def test_combined_curated_uses_complementary_categories_and_exact_uri_identity(monkeypatch):
    source = next(x for x in server.FAVORITE_ACCOUNT_INSTANCES["david"]
                  if x.startswith("spotify--"))
    calls = []

    def command(name, **args):
        path = args["path"]
        calls.append((name, path))
        if path == f"{source}://categories":
            return [_curated_category(source, "jazz", "Jazz"),
                    _curated_category(source, "vocal", "Vocal Jazz"),
                    _curated_category(source, "chill", "Chill"),
                    _curated_category(source, "dinner", "Dinner"),
                    _curated_category(source, "rock", "Rock")]
        if path.endswith("/jazz"):
            return [item("playlist", "shared", source, name="Dinner Jazz"),
                    item("playlist", "different", source, name="Dinner Jazz"),
                    item("playlist", "jazz", source, name="Jazz Classics")]
        if path.endswith("/chill"):
            return [item("playlist", "shared", source, name="Changed title"),
                    item("playlist", "chill", source, name="Mellow Music"),
                    item("playlist", "foreign", ALEXIS, name="Relaxing Jazz Dinner")]
        if path.endswith("/dinner"):
            return [item("playlist", "dinner", source, name="Dinner Music")]
        pytest.fail(f"Unexpected provider call {path}")

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_curated("relaxing jazz for dinner", "david",
                                   source=source, combine=True)
    assert result["combine_requested"] is True
    assert result["selected"] is None
    assert result["status"] == "limited"  # rejected foreign item
    assert [c["id"] for c in result["combined"]["sections"]] == ["jazz", "dinner", "chill"]
    assert len(calls) == 4
    assert all(name == "music/browse" and path.startswith(source + "://")
               for name, path in calls)
    assert result["combined"]["unique_count"] == 5
    assert result["combined"]["returned_count"] == 5
    first = result["items"][0]
    assert first["uri"] == f"{source}://playlist/shared"
    assert first["name"] == "Dinner Jazz"
    assert first["curated_categories"] == [
        {"id": "jazz", "name": "Jazz"}, {"id": "chill", "name": "Chill"},
    ]
    assert first["context_evidence"]["missing"] == []
    mood = next(m for m in first["context_evidence"]["matched"] if m["kind"] == "mood")
    assert mood["origin"] == "category" and mood["category_id"] == "chill"
    assert len([x for x in result["items"] if x["name"] == "Dinner Jazz"]) == 2


def test_combined_curated_partial_failure_and_no_unsupported_fanout(monkeypatch):
    source = next(x for x in server.FAVORITE_ACCOUNT_INSTANCES["david"]
                  if x.startswith("spotify--"))
    calls = []

    def command(name, **args):
        path = args["path"]
        calls.append(path)
        if path.endswith("://categories"):
            return [_curated_category(source, "jazz", "Jazz"),
                    _curated_category(source, "chill", "Chill")]
        if path.endswith("/chill"):
            raise server.MAError("temporary")
        return [item("playlist", "1", source, name="Jazz Classics")]

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_curated("relaxing jazz for dinner", "david",
                                   source=source, combine=True)
    assert result["status"] == "limited" and len(result["items"]) == 1
    assert result["combined"]["sections"][1]["status"] == "request_failed"
    assert len(calls) == 3
    for query in ("no jazz", "jazz from 1970s", "music for bedtime"):
        calls.clear()
        result = server.search_curated(query, "david", source=source, combine=True)
        assert result["combined"] is None and len(calls) == 1
    calls.clear()
    for kwargs in ({"source": ALEXIS}, {"source": APPLE}, {"source": source, "category": "jazz"},
                   {"source": source, "mode": "categories"}, {}):
        with pytest.raises(ValueError):
            server.search_curated("jazz", "david", combine=True, **kwargs)
    assert not calls


def test_combined_curated_deadline_preserves_explicit_skipped_status(monkeypatch):
    source = next(x for x in server.FAVORITE_ACCOUNT_INSTANCES["david"]
                  if x.startswith("spotify--"))
    monkeypatch.setattr(server.client, "command",
                        lambda *a, **k: pytest.fail("Expired budget must not dispatch"))
    result = {"categories": [{"id": "jazz", "name": "Jazz", "context_evidence": {
        "matched": [{"kind": "genre"}]}}],
        "semantic": server.interpret_context("jazz"), "limited": False, "items": []}
    server._combine_curated_categories(result, source, f"{source}://categories",
                                       "jazz", deadline=0)
    assert result["status"] == "limited"
    assert result["combined"]["sections"] == [
        {"id": "jazz", "name": "Jazz", "status": "skipped_budget", "count": 0},
    ]


def test_combined_curated_caps_after_unique_evidence_ranking(monkeypatch):
    source = next(x for x in server.FAVORITE_ACCOUNT_INSTANCES["david"]
                  if x.startswith("spotify--"))

    def command(name, **args):
        path = args["path"]
        if path.endswith("://categories"):
            return [_curated_category(source, "jazz", "Jazz"),
                    _curated_category(source, "chill", "Chill"),
                    _curated_category(source, "dinner", "Dinner")]
        prefix = path.rsplit("/", 1)[-1]
        return [item("playlist", f"{prefix}-{i}", source,
                     name="Relaxing Jazz Dinner" if i == 49 and prefix == "chill"
                     else "Native playlist") for i in range(50)]

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_curated("relaxing jazz for dinner", "david",
                                   source=source, combine=True)
    assert result["combined"]["unique_count"] == 150
    assert result["combined"]["returned_count"] == 100
    assert result["status"] == "limited"
    assert result["items"][0]["name"] == "Relaxing Jazz Dinner"
    assert len({x["uri"] for x in result["items"]}) == 100

def test_wider_catalog_original_first_exact_scope_and_title_only_evidence(monkeypatch):
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if args["search_query"] == "relaxing jazz for dinner":
            return {"playlists": [
                item("playlist", "pl.one", APPLE, name="Jazz Dinner"),
                item("playlist", "pl.foreign", ALEXIS, name="Relaxing Jazz Dinner"),
                item("playlist", "ra.station", APPLE, name="Relaxing Jazz Dinner"),
                item("playlist", "pl.saved", APPLE, uri="library://playlist/4"),
                item("playlist", "pl.baduri", APPLE, uri=f"{ALEXIS}://playlist/pl.baduri"),
            ]}
        return {"playlists": [
            item("playlist", "pl.one", APPLE, name="Changed title"),
            item("playlist", "pl.two", APPLE, name="Mellow Jazz Dinner"),
            item("playlist", "pl.three", APPLE, name="Jazz Dinner"),
            item("playlist", "pl.other", APPLE, name="Unrelated"),
        ]}

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_curated("relaxing jazz for dinner", "david", "apple",
                                 source=APPLE, catalog=True)
    assert calls == [
        ("music/search", {"search_query": q, "media_types": ["playlist"],
                          "limit": 20, "providers": [APPLE]})
        for q in ("relaxing jazz for dinner", "dinner jazz")
    ]
    assert data["status"] == "limited"
    assert data["catalog"]["account_catalog_may_be_incomplete"] is True
    assert data["catalog"]["unique_count"] == 4
    assert data["combined"] is None and not data["categories"]
    assert [x["name"] for x in data["items"]] == [
        "Mellow Jazz Dinner", "Jazz Dinner", "Jazz Dinner", "Unrelated",
    ]
    first = data["items"][0]
    assert first["context_evidence"]["missing"] == []
    assert data["items"][1]["catalog_queries"] == [
        "relaxing jazz for dinner", "dinner jazz",
    ]
    assert data["items"][1]["context_evidence"]["missing"] == [
        {"kind": "mood", "value": "relaxing"}
    ]
    assert not data["items"][-1]["context_evidence"]["matched"]


def test_wider_catalog_refuses_cross_account_and_unsupported_query(monkeypatch):
    monkeypatch.setattr(server.client, "command",
                        lambda *a, **k: pytest.fail("No provider call authorized"))
    for kwargs in ({}, {"source": ALEXIS}, {"source": APPLE, "combine": True},
                   {"source": APPLE, "category": "jazz"},
                   {"source": APPLE, "mode": "stations"}):
        with pytest.raises(ValueError):
            server.search_curated("jazz", "david", catalog=True, **kwargs)
    result = server.search_curated("no jazz", "david", source=APPLE, catalog=True)
    assert result["status"] == "scope_unsupported" and result["catalog"] is None
    result = server.search_curated("jazz from 1970s", "david", source=APPLE, catalog=True)
    assert result["status"] == "scope_unsupported" and not result["items"]


def test_wider_catalog_skips_alternate_after_sufficient_evidence(monkeypatch):
    calls = []

    def command(name, **args):
        calls.append(args["search_query"])
        return {"playlists": [item("playlist", f"pl.{i}", APPLE,
                                    name="Relaxing Jazz Dinner") for i in range(3)]}

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_curated("relaxing jazz for dinner", "david",
                                 source=APPLE, catalog=True)
    assert calls == ["relaxing jazz for dinner"]
    assert data["catalog"]["sections"][1]["status"] == "skipped_sufficient"


def test_wider_catalog_preserves_partial_and_unconfirmed_results(monkeypatch):
    def command(name, **args):
        if args["search_query"] == "relaxing jazz for dinner":
            return {"playlists": [item("playlist", "pl.one", APPLE, name="Jazz")]}
        raise server.MAError("temporary")

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_curated("relaxing jazz for dinner", "david",
                                 source=APPLE, catalog=True)
    assert data["status"] == "limited" and len(data["items"]) == 1
    assert data["catalog"]["sections"][1]["status"] == "request_failed"
    monkeypatch.setattr(server.client, "command", lambda *a, **k: {"playlists": []})
    data = server.search_curated("relaxing jazz for dinner", "david",
                                 source=APPLE, catalog=True)
    assert data["status"] == "empty_or_unconfirmed"
    assert data["catalog"]["account_catalog_may_be_incomplete"] is True


def test_wider_catalog_deadline_stops_new_reads(monkeypatch):
    monkeypatch.setattr(server.client, "command",
                        lambda *a, **k: pytest.fail("Expired admission budget"))
    result = {"semantic": server.interpret_context("relaxing jazz for dinner"),
              "limited": False, "items": []}
    server._search_curated_catalog(result, APPLE, "relaxing jazz for dinner", 0)
    assert result["status"] == "limited"
    assert [s["status"] for s in result["catalog"]["sections"]] == [
        "skipped_budget", "skipped_budget",
    ]
