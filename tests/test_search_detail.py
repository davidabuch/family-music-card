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
                                        "provider_instance_id_or_domain": APPLE, "limit": 25,
                                        "preferred_provider_instances": [APPLE],
                                        "allow_lookup": False}),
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
    assert result["status"] == "choose_source"
    assert result["items"] == [] and result["choices"] == []
    assert result["sources"] and not result["library_supported"]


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

PLAN_QUERY = "mellow acoustic rock from the 1970s, similar to Eagles"


def test_compound_plan_no_reads_before_explicit_scope_and_unsupported_paths(monkeypatch):
    monkeypatch.setattr(server.client, "command",
                        lambda *a, **k: pytest.fail("No catalog call authorized"))
    data = server.search_plan(PLAN_QUERY, "david")
    assert data["status"] == "choose_source"
    assert not data["items"] and not data["seeds"]
    assert {s["id"] for s in data["sources"]} == set(
        server.FAVORITE_ACCOUNT_INSTANCES["david"]
    )
    spotify = next(s["id"] for s in data["sources"] if not s["supported"])
    assert server.search_plan(PLAN_QUERY, "david", source=spotify)["status"] == (
        "relation_unsupported"
    )
    with pytest.raises(ValueError):
        server.search_plan(PLAN_QUERY, "david", source=ALEXIS)
    with pytest.raises(ValueError):
        server.search_plan(PLAN_QUERY, "david", seed=f"{APPLE}://artist/1")
    with pytest.raises(ValueError):
        server.search_plan(PLAN_QUERY, "david", source=APPLE, seed=f"{ALEXIS}://artist/1")
    assert server.search_plan("no jazz similar to Miles Davis")["status"] == "unsupported"
    for query in ("classic rock from the 1970s for a dinner party",
                  "jazz from the 1960s for a quiet evening"):
        planned = server.search_plan(query)
        assert planned["status"] == "choose_library" and planned["query"] == query
        assert server.search_plan(query, "david")["status"] == "choose_source"
        assert server.search_plan(query, "david", library=True)["status"] == "scope_unsupported"
    related = server.search_plan("albums by artists similar to the Eagles from the 1970s")
    assert related["status"] == "choose_source" and not related["plan"]["facets"]
    assert server.search_plan("mellow rock from 1970s", "david")["status"] == "choose_source"


def test_compound_seed_preserves_available_exact_artist_mappings(monkeypatch):
    calls = []

    def command(name, **args):
        calls.append((name, args))
        return {"artists": [
            item("artist", "10", APPLE, name="Eagles", uri="library://artist/7"),
            item("artist", "11", APPLE, name="Other Eagles"),
            item("artist", "12", ALEXIS, name="Eagles"),
            item("artist", "13", APPLE, uri=f"{ALEXIS}://artist/13"),
        ]}

    monkeypatch.setattr(server.client, "command", command)
    result = server.search_plan(PLAN_QUERY, "david", "apple", source=APPLE)
    assert result["status"] == "choose_seed"
    assert [a["uri"] for a in result["seeds"]] == [
        f"{APPLE}://artist/10", f"{APPLE}://artist/11",
    ]
    assert calls == [("music/search", {"search_query": "Eagles",
                                      "media_types": ["artist", "album", "track"], "limit": 20,
                                      "providers": ["library", APPLE]})]


def test_compound_related_album_metadata_scope_filter_rank_and_provenance(monkeypatch):
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if name == "music/item_by_uri":
            return item("artist", "10", APPLE, name="Eagles")
        assert args["provider_instance_id_or_domain"] == APPLE
        if name == "music/artists/similar_artists":
            assert args["provider_filter"] == APPLE
            return [item("artist", "20", APPLE, name="Related A"),
                    item("artist", "21", APPLE, name="Related B"),
                    item("artist", "22", APPLE, name="Related C"),
                    item("artist", "23", APPLE, name="Related D"),
                    item("artist", "24", ALEXIS, name="Foreign")]
        assert name == "music/artists/artist_albums"
        ident = args["item_id"]
        if ident == "20":
            return [item("album", "1", APPLE, name="Broad Rock", year=1975,
                         album_type="album", metadata={"genres": ["Rock"]}),
                    item("album", "2", APPLE, name="Outside", year=1980, album_type="album"),
                    item("album", "3", APPLE, name="Unknown", album_type="album"),
                    item("album", "4", APPLE, name="Single", year=1975, album_type="single"),
                    item("album", "5", ALEXIS, name="Foreign", year=1975, album_type="album")]
        if ident == "21":
            return [item("album", "6", APPLE, name="Exact Genre", year=1977,
                         album_type="album", metadata={"genres": ["Acoustic Rock"]}),
                    item("album", "1", APPLE, name="Broad Rock", year=1975,
                         album_type="album", metadata={"genres": ["Rock"]})]
        if ident == "22":
            raise server.MAError("temporary")
        pytest.fail("Exceeded related artist bound")

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_plan(PLAN_QUERY, "david", "apple",
                              source=APPLE, seed=f"{APPLE}://artist/10")
    assert data["status"] == "limited" and len(data["artists"]) == 4
    assert len(calls) == 5
    assert [x["name"] for x in data["items"]] == ["Exact Genre", "Broad Rock"]
    assert data["items"][0]["plan_evidence"]["missing"] == [
        {"kind": "mood", "value": "mellow"},
    ]
    assert [m["kind"] for m in data["items"][1]["plan_evidence"]["matched"]] == [
        "era", "relation",
    ]
    assert len(data["items"][1]["related_artists"]) == 2
    assert data["sections"][0]["unknown_year"] == 1
    assert data["sections"][0]["outside_era"] == 1
    assert data["sections"][0]["other_release"] == 1
    assert data["sections"][2]["status"] == "request_failed"


def test_compound_library_genre_era_requires_selection_and_labels_taxonomy(monkeypatch):
    calls = []

    def genre(*args):
        calls.append(args)
        return {"status": "returned", "limited": False,
                "selected": {"id": "7", "name": "Rock"}, "choices": [],
                "items": [{"name": "Album", "uri": "library://album/42", "year": 1976}]}

    monkeypatch.setattr(server, "search_genre", genre)
    query = "mellow rock from 1970s"
    assert server.search_plan(query)["status"] == "choose_library"
    assert not calls
    data = server.search_plan(query, library=True, genre_id="7")
    assert calls == [("rock", "all", "all", "albums", "7", "1970-1979")]
    evidence = data["items"][0]["plan_evidence"]
    assert evidence["matched"][0]["origin"] == "library_taxonomy"
    assert evidence["missing"] == [{"kind": "mood", "value": "mellow"}]
    with pytest.raises(ValueError):
        server.search_plan(query, source=APPLE, library=True)


def test_compound_related_budget_stops_new_album_reads(monkeypatch):
    monkeypatch.setattr(server, "search_discovery", lambda *a: {
        "selected": {"uri": f"{APPLE}://artist/10"}, "status": "returned",
        "artists": [{"uri": f"{APPLE}://artist/20", "name": "Related"}],
    })
    monkeypatch.setattr(server.client, "command",
                        lambda *a, **k: pytest.fail("No album read after deadline"))
    result = {"plan": server.interpret_plan(PLAN_QUERY), "sections": [], "items": []}
    server._plan_related_albums(result, APPLE, f"{APPLE}://artist/10",
                                "david", "apple", 0)
    assert result["status"] == "limited" and not result["items"]
    assert result["sections"][0]["status"] == "skipped_budget"


CATALOG_PLAN_QUERY = "classic rock from the 1970s for a dinner party"


def test_compound_catalog_requires_explicit_exact_account(monkeypatch):
    monkeypatch.setattr(server.client, "command",
                        lambda *a, **k: pytest.fail("No implicit provider dispatch"))
    shared = server.search_plan(CATALOG_PLAN_QUERY)
    assert shared["status"] == "choose_library" and shared["library_supported"]
    assert shared["sources"] and all(s["supported"] for s in shared["sources"])
    scoped = server.search_plan(CATALOG_PLAN_QUERY, "david", "apple")
    assert scoped["status"] == "choose_source" and not scoped["library_supported"]
    assert [s["id"] for s in scoped["sources"]] == [APPLE]
    assert not scoped["items"] and scoped["catalog"] is None
    with pytest.raises(ValueError):
        server.search_plan(CATALOG_PLAN_QUERY, "david", "apple", source=ALEXIS)
    with pytest.raises(ValueError):
        server.search_plan(CATALOG_PLAN_QUERY, "all", "spotify", source=APPLE)
    with pytest.raises(ValueError):
        server.search_plan(CATALOG_PLAN_QUERY, source=APPLE, seed=f"{APPLE}://artist/1")
    with pytest.raises(ValueError):
        server.search_plan(CATALOG_PLAN_QUERY, source=APPLE, library=True)
    with pytest.raises(ValueError):
        server.search_plan(CATALOG_PLAN_QUERY, source=APPLE, genre_id="7")


def test_compound_native_catalog_filters_year_scope_rank_and_provenance(monkeypatch):
    calls = []
    broad = item("album", "1", name="Broad", year=1974, album_type="album",
                 metadata={"genres": ["Rock"]})
    exact = item("album", "2", name="Exact", year=1975, album_type="album",
                 metadata={"genres": ["Classic Rock"]})

    def command(name, **args):
        calls.append((name, args))
        assert name == "music/search" and args["providers"] == [APPLE]
        assert args["media_types"] == ["album"] and args["limit"] == 20
        if args["search_query"] == "classic rock albums 1970s":
            return {"albums": []}
        if args["search_query"] == "classic rock 1970s":
            return {"albums": [
                broad, item("album", "3", year=1980, album_type="album"),
                item("album", "4", album_type="album"),
                item("album", "5", ALEXIS, year=1975, album_type="album"),
                item("album", "6", year=1975, album_type="single"),
                item("album", "7", year=1975, album_type="album", uri="library://album/7"),
            ]}
        assert args["search_query"] == "classic rock"
        return {"albums": [exact, broad, broad]}

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_plan(CATALOG_PLAN_QUERY, "david", "apple", source=APPLE)
    assert [args["search_query"] for _, args in calls] == [
        "classic rock albums 1970s", "classic rock 1970s", "classic rock",
    ]
    assert data["status"] == "limited" and data["unique_count"] == 2
    assert [a["name"] for a in data["items"]] == ["Exact", "Broad"]
    assert [m["kind"] for m in data["items"][0]["plan_evidence"]["matched"]] == [
        "genre", "era",
    ]
    assert data["items"][0]["plan_evidence"]["missing"] == [
        {"kind": "occasion", "value": "a dinner party"},
    ]
    assert data["items"][1]["plan_evidence"]["missing"] == [
        {"kind": "genre", "value": "classic rock"},
        {"kind": "occasion", "value": "a dinner party"},
    ]
    assert data["items"][1]["catalog_queries"] == ["classic rock 1970s", "classic rock"]
    assert data["catalog"]["sections"][1]["outside_era"] == 1
    assert data["catalog"]["sections"][1]["unknown_year"] == 1
    assert data["catalog"]["sections"][1]["other_release"] == 1
    assert not data["artists"] and not data["sections"]


def test_compound_native_catalog_preserves_partial_result_and_budget(monkeypatch):
    def command(name, **args):
        if args["search_query"].endswith("1970s"):
            return {"albums": [item("album", "1", SPOTIFY, year=1975, album_type="album")]}
        raise server.MAError("temporary failure")

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_plan(CATALOG_PLAN_QUERY, "kaelah", "spotify", source=SPOTIFY)
    assert data["status"] == "limited" and data["unique_count"] == 1
    assert data["items"][0]["uri"] == f"{SPOTIFY}://album/1"
    assert [s["status"] for s in data["catalog"]["sections"]] == [
        "request_failed", "returned", "request_failed",
    ]
    assert data["catalog"]["sections"][0]["query"] == "classic rock year:1970-1979"
    monkeypatch.setattr(server.client, "command", lambda *a, **k: pytest.fail("Expired budget"))
    result = {"plan": server.interpret_plan(CATALOG_PLAN_QUERY), "limited": False}
    server._plan_catalog_albums(result, APPLE, 0)
    assert result["status"] == "limited" and not result["items"]
    assert [s["status"] for s in result["catalog"]["sections"]] == [
        "skipped_budget", "skipped_budget", "skipped_budget",
    ]



@pytest.mark.parametrize(("query", "source", "first"), [
    ("mellow jazz from 1965", SPOTIFY, "jazz year:1965"),
    ("jazz from 1960s for dinner", SPOTIFY, "jazz year:1960-1969"),
    ("jazz from 1960s for dinner", APPLE, "jazz albums 1960s"),
])
def test_compound_provider_specific_terms_remain_bounded(query, source, first):
    plan = server.interpret_plan(query)
    terms = server._plan_catalog_terms(plan, source)
    assert len(terms) == len(set(terms)) == 3
    assert terms[0] == first and terms[-1] == "jazz"
    assert not any("genre:" in term for term in terms)


def test_compound_seed_name_and_shared_mapping_rank_without_identity_merge(monkeypatch):
    rows = [
        item("artist", "9", name="Other Eagles"),
        item("artist", "1", name="The Eagles"),
        item("artist", "2", name="Eagles"),
        item("artist", "2", name="Eagles", uri="library://artist/22"),
        item("artist", "3", name="Unrelated", uri="library://artist/23"),
        item("artist", "4", ALEXIS, name="Eagles"),
    ]
    monkeypatch.setattr(server.client, "command", lambda *a, **k: {"artists": rows})
    data = server.search_plan(PLAN_QUERY, "david", "apple", source=APPLE)
    assert data["status"] == "choose_seed" and data["selected"] is None
    assert [s["uri"] for s in data["seeds"]] == [
        f"{APPLE}://artist/2", f"{APPLE}://artist/1",
        f"{APPLE}://artist/9", f"{APPLE}://artist/3",
    ]
    assert data["seeds"][0]["seed_library_mapping"] is True
    assert not data["seeds"][1].get("seed_library_mapping")



def test_compound_seed_uses_scoped_catalog_credits_for_ambiguous_names(monkeypatch):
    correct = item("artist", "2", name="Eagles")
    other = item("artist", "1", name="The Eagles")
    same_name = item("artist", "3", name="Eagles")
    foreign_credit = {"name": "The Eagles", "uri": f"{ALEXIS}://artist/1"}
    exact_credit = {"name": "Eagles", "uri": f"{APPLE}://artist/2"}
    name_credit = {"name": "Eagles", "uri": f"{APPLE}://artist/Eagles"}
    calls = []

    def command(name, **args):
        calls.append((name, args))
        return {
            "artists": [other, same_name, correct],
            "albums": [
                item("album", "1", name="Catalog album", artists=[exact_credit]),
                item("album", "2", name="Other album", artists=[name_credit]),
                item("album", "3", name="Foreign nested credit", artists=[foreign_credit]),
                item("album", "4", ALEXIS, name="Foreign parent", artists=[foreign_credit]),
                item("album", "5", name="Shared album", uri="library://album/5",
                     artists=[{"name": "The Eagles", "uri": "library://artist/1"}]),
            ],
            "tracks": [
                item("track", "1", name="Catalog song", artists=[exact_credit]),
                item("track", "2", name="Other song", artists=[name_credit]),
            ],
        }

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_plan(PLAN_QUERY, "david", "apple", source=APPLE)
    assert data["status"] == "choose_seed" and data["selected"] is None
    assert [s["uri"] for s in data["seeds"]] == [
        f"{APPLE}://artist/2", f"{APPLE}://artist/3", f"{APPLE}://artist/1",
    ]
    assert not data["items"] and not data["artists"]
    assert calls == [("music/search", {"search_query": "Eagles",
                                      "media_types": ["artist", "album", "track"], "limit": 20,
                                      "providers": ["library", APPLE]})]


def test_compound_seed_credit_scope_rejects_foreign_ids_and_parent_records():
    raw = {"albums": [
        item("album", "1", name="Selected account", artists=[
            {"name": "Same name", "uri": f"{ALEXIS}://artist/1"},
            {"name": "Name only", "uri": f"{APPLE}://artist/Name only"},
            {"name": "Domain artist", "uri": "apple_music://artist/2"},
            {"name": "Shared", "uri": "library://artist/2"},
        ]),
        item("album", "2", ALEXIS, name="Foreign", artists=[
            {"name": "Foreign", "uri": f"{ALEXIS}://artist/1"},
        ]),
        item("album", "3", name="Library", uri="library://album/3"),
    ]}
    rows = server._plan_seed_credit_items(raw, APPLE, "album")
    assert [r["uri"] for r in rows] == [f"{APPLE}://album/1"]
    assert [a["name"] for a in rows[0]["artists"]] == ["Name only", "Domain artist"]
    assert not server._plan_seed_credit_items({}, APPLE, "track")


def test_native_genre_catalog_requires_scope_and_explicit_source(monkeypatch):
    monkeypatch.setattr(server.client, "command",
                        lambda *a, **k: pytest.fail("No unselected native or shared reads"))
    result = server.search_genre("jazz", "david", "apple")
    assert result["status"] == "choose_source"
    assert [s["id"] for s in result["sources"]] == [APPLE]
    for kw in ({"source": ALEXIS}, {"source": SPOTIFY}, {"genre_id": "12"},
               {"source": APPLE, "genre_id": "12"}):
        with pytest.raises(ValueError):
            server.search_genre("jazz", "david", "apple", **kw)


@pytest.mark.parametrize("kind", ["tracks", "artists", "albums"])
def test_native_genre_ranks_own_metadata_and_never_uses_foreign_records(monkeypatch, kind):
    calls = []
    media_type = kind[:-1]
    exact = item(media_type, "1", name="Verified", metadata={"genres": ["Smooth Jazz"]})
    broad = item(media_type, "2", name="Broad", metadata={"genres": ["Jazz"]})
    unknown = item(media_type, "3", name="Unconfirmed", metadata={"genres": ["Rock"]})

    def command(name, **args):
        calls.append(args)
        assert name == "music/search"
        assert args["providers"] == [APPLE] and args["media_types"] == [media_type]
        assert args["limit"] == 20
        return {kind: [unknown, broad, exact, item(media_type, "4", ALEXIS),
                       item(media_type, "5", uri=f"library://{media_type}/5"), exact]}

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_genre("smooth jazz", "david", "apple", kind, source=APPLE)
    assert data["scope"] == "native_catalog" and data["source"]["id"] == APPLE
    assert len(calls) == 2 and calls[-1]["search_query"] == "smooth jazz"
    assert [i["name"] for i in data["items"]] == ["Verified", "Broad", "Unconfirmed"]
    assert data["evidence_summary"] == {"exact": 1, "subgenre": 0, "broader": 1, "unconfirmed": 1}
    assert all(i["uri"].startswith(APPLE + "://" + media_type + "/") for i in data["items"])
    assert data["items"][1]["plan_evidence"]["missing"] == [
        {"kind": "genre", "value": "smooth jazz"},
    ]
    assert not data["choices"] and not data["selected"]


def test_explicit_unknown_native_genre_uses_exact_metadata_and_era(monkeypatch):
    def command(name, **args):
        assert args["providers"] == [SPOTIFY] and args["media_types"] == ["album"]
        return {"albums": [
            item("album", "1", SPOTIFY, year=1965, album_type="album",
                 metadata={"genres": ["Bebop"]}),
            item("album", "2", SPOTIFY, year=1975, album_type="album",
                 metadata={"genres": ["Bebop"]}),
            item("album", "3", SPOTIFY, year=1965, album_type="album"),
        ]}

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_genre("bebop", "kaelah", "spotify", "albums",
                               era="1960-1969", source=SPOTIFY)
    assert [s["query"] for s in data["catalog"]["sections"]] == [
        "bebop year:1960-1969", "bebop 1960s", "bebop",
    ]
    assert [i["uri"] for i in data["items"]] == [
        f"{SPOTIFY}://album/1", f"{SPOTIFY}://album/3",
    ]
    assert data["evidence_summary"] == {"exact": 1, "subgenre": 0, "broader": 0, "unconfirmed": 1}


def test_shared_taxonomy_is_not_item_genre_evidence(monkeypatch):
    def command(name, **args):
        if name == "music/genres/library_items":
            return [_genre_fixture("12", "Classical")]
        return [
            {"uri": "library://track/1", "media_type": "track", "name": "Unconfirmed",
             "metadata": {"genres": ["Rock"]}},
            {"uri": "library://track/2", "media_type": "track", "name": "Verified",
             "metadata": {"genres": ["Classical"]}},
        ]
    monkeypatch.setattr(server.client, "command", command)
    result = server.search_genre("classical", genre_id="12")
    assert [i["name"] for i in result["items"]] == ["Verified", "Unconfirmed"]
    assert result["evidence_summary"] == {"exact": 1, "subgenre": 0, "broader": 0, "unconfirmed": 1}
    assert result["items"][0]["plan_evidence"]["matched"][0]["origin"] == "library_metadata"
    assert result["items"][1]["plan_evidence"]["missing"] == [
        {"kind": "genre", "value": "classical"},
    ]


def _song_credit(name, ident, source=APPLE):
    return {"name": name, "uri": f"{source}://artist/{ident}"}


def _related_song(ident, artist, name=None, source=APPLE, **extra):
    return item("track", ident, source, name=name or f"Song {ident}",
                artists=[artist], **extra)


def test_sparse_apple_song_expands_verified_related_artists_without_relabeling(monkeypatch):
    credit = _song_credit("Seed Artist", "101", "library")
    seed = _related_song("1", credit, "Seed Song")
    linked = item("artist", "1001", uri=credit["uri"], name=credit["name"])
    direct = _related_song("2", _song_credit("Other Artist", "1002"))
    artists = [item("artist", str(i), name=f"Related {i}") for i in range(2001, 2006)]
    artists.insert(0, item("artist", "999", ALEXIS))
    calls = []

    def command(name, **args):
        calls.append((name, args))
        if name == "music/item_by_uri":
            return linked if args["uri"] == credit["uri"] else seed
        if name == "music/tracks/similar_tracks":
            assert args["preferred_provider_instances"] == [APPLE]
            assert args["allow_lookup"] is False
            return [direct]
        assert args["provider_instance_id_or_domain"] == args["provider_filter"] == APPLE
        if name == "music/artists/similar_artists":
            assert args["item_id"] == "1001"
            return artists
        assert name == "music/artists/top_tracks"
        ident = args["item_id"]
        assert int(ident) in range(2001, 2005)
        artist = _song_credit(f"Related {ident}", ident)
        return [seed, direct, _related_song("999", artist, source=ALEXIS)] + [
            _related_song(ident + str(i), artist,
                          uri=f"library://track/{ident}{i}" if i == 0
                          else f"apple_music://track/{ident}{i}")
            for i in range(5)
        ]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_discovery(f"{APPLE}://track/1", "david", "apple")
    assert data["status"] == "returned" and len(data["tracks"]) == 1
    assert data["tracks"][0]["uri"] == f"{APPLE}://track/2"
    assert data["related_anchor"] == {"uri": f"{APPLE}://artist/1001", "name": "Seed Artist"}
    assert data["related_status"] == "returned"
    assert len(data["related_tracks"]) == 12
    assert [i["recommendation_artist"]["name"] for i in data["related_tracks"][:4]] == [
        f"Related {i}" for i in range(2001, 2005)
    ]
    assert all(i["uri"].startswith(APPLE + "://track/") for i in data["related_tracks"])
    assert len({i["uri"] for i in data["related_tracks"]}) == 12
    assert len(calls) == 8


@pytest.mark.parametrize("credit", [
    _song_credit("Unresolved", "Unresolved"),
    _song_credit("Foreign", "1001", ALEXIS),
    _song_credit("Ambiguous", "1", "library"),
])
def test_sparse_song_never_guesses_an_unverified_artist(monkeypatch, credit):
    calls = []

    def command(name, **args):
        calls.append(name)
        if name == "music/item_by_uri":
            if args["uri"].startswith("library://"):
                row = item("artist", "1001", uri=credit["uri"], name=credit["name"])
                row["provider_mappings"].append({
                    "provider_instance": APPLE, "item_id": "1002", "available": True,
                })
                return row
            return _related_song("1", credit)
        assert name == "music/tracks/similar_tracks"
        return []

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_discovery(f"{APPLE}://track/1", "david")
    assert data["status"] == "empty_or_unconfirmed"
    assert data["related_status"] == "unverified_artist"
    assert not data["related_tracks"]
    assert len(calls) == (3 if credit["uri"].startswith("library://") else 2)


def test_song_expansion_budget_and_partial_failure_keep_direct_and_other_results(monkeypatch):
    credit = _song_credit("Seed", "1001")
    direct = _related_song("2", _song_credit("Direct", "1002"))

    def command(name, **args):
        if name == "music/item_by_uri":
            return _related_song("1", credit)
        if name == "music/tracks/similar_tracks":
            return [direct]
        if name == "music/artists/similar_artists":
            return [item("artist", "2001", name="Related A"),
                    item("artist", "2002", name="Related B")]
        assert name == "music/artists/top_tracks"
        if args["item_id"] == "2001":
            raise server.MAError("temporary")
        return [_related_song("3", _song_credit("Related B", "2002")),
                _related_song("4", _song_credit("Related B", "2002"), "Song 3")]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_discovery(f"{APPLE}://track/1", "david")
    assert len(data["tracks"]) == len(data["related_tracks"]) == 1
    assert data["status"] == "returned" and data["related_status"] == "limited"
    assert [s["status"] for s in data["related_sections"]] == ["request_failed", "returned"]
    monkeypatch.setattr(server.time, "monotonic", lambda: 100)
    result = {"tracks": [direct], "selected": _related_song("1", credit)}
    server._expand_related_songs(result, _related_song("1", credit), APPLE,
                                 f"{APPLE}://track/1", 99)
    assert result["related_status"] == "limited" and not result["related_tracks"]


def test_full_native_song_list_does_not_expand_and_spotify_does_not_switch(monkeypatch):
    for source, profile, count in ((APPLE, "david", 8), (SPOTIFY, "kaelah", 1)):
        calls = []
        credit = _song_credit("Seed", "1001", source)

        def command(name, **args):
            calls.append(name)
            if name == "music/item_by_uri":
                return _related_song("1", credit, source=source)
            assert name == "music/tracks/similar_tracks"
            return [_related_song(str(i), credit, source=source) for i in range(2, count + 2)]

        monkeypatch.setattr(server.client, "command", command)
        result = server.search_discovery(f"{source}://track/1", profile)
        assert len(result["tracks"]) == count and len(calls) == 2
        assert not result["related_tracks"]
        assert result["related_status"] == ("not_needed" if source == APPLE else "unsupported")


def test_related_songs_omit_seasonal_and_repeated_titles_and_rank_genre(monkeypatch):
    credit = _song_credit("Seed", "1001")
    a = _song_credit("Related A", "2001")
    b = _song_credit("Related B", "2002")
    direct = _related_song("2", a, "Original Recommendation")
    seed = _related_song("1", credit, "Seed Song", metadata={"genres": ["Jazz"]})
    def command(name, **args):
        if name == "music/item_by_uri":
            return seed
        if name == "music/tracks/similar_tracks":
            return [direct]
        if name == "music/artists/similar_artists":
            return [item("artist", "2001", name=a["name"], metadata={"genres": ["Pop"]}),
                    item("artist", "2002", name=b["name"], metadata={"genres": ["Bebop"]})]
        if args["item_id"] == "2002":
            return [
                _related_song("3", b, "Seasonal Song", metadata={"genres": ["Holiday"]}),
                _related_song("4", b, "Jingle Bell Rock"),
                _related_song("40", b, "Album Context",
                              album={"name": "Christmas Album"}),
                _related_song("5", b, "Seed Song"),
                _related_song("6", b, "Original Recommendation"),
                _related_song("7", b, "Unknown Song"),
                _related_song("8", b, "Different Song", metadata={"genres": ["Pop"]}),
                _related_song("9", b, "A Jazz Song", metadata={"genres": ["Hard Bop"]}),
            ]
        return [_related_song("10", a, "A JazzSong"),
                _related_song("11", a, "A Pop Song", metadata={"genres": ["Pop"]})]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_discovery(f"{APPLE}://track/1", "david", "apple")
    assert [i["name"] for i in data["tracks"]] == ["Original Recommendation"]
    assert [i["name"] for i in data["related_tracks"]] == [
        "A Jazz Song", "A Pop Song", "Unknown Song", "Different Song",
    ]
    assert data["related_tracks"][0]["recommendation_genre_overlap"] is True
    assert data["related_sections"][0]["name"] == "Related B"
    assert data["related_sections"][0]["seasonal_excluded"] == 3
    assert data["related_sections"][0]["repeated_title_excluded"] == 2


def test_genre_summary_counts_subgenre_and_umbrella_separately(monkeypatch):
    labels = ["Soul", "Neo Soul", "R&B/Soul", "Pop"]
    monkeypatch.setattr(server.client, "command", lambda *a, **k: {"artists": [
        item("artist", str(i), name=label, metadata={"genres": [label]})
        for i, label in enumerate(reversed(labels), 1)
    ]})
    data = server.search_genre("soul", "david", "apple", "artists", source=APPLE)
    assert [i["name"] for i in data["items"]] == labels
    assert data["evidence_summary"] == {
        "exact": 1, "subgenre": 1, "broader": 1, "unconfirmed": 1,
    }


@pytest.mark.parametrize("seed", [
    {"name": "Christmas Song"},
    {"name": "Song", "metadata": {"genres": ["Holiday"]}},
    {"name": "Song", "album": {"name": "Christmas Album"}},
])
def test_related_song_seasonal_seed_keeps_seasonal_suggestions(monkeypatch, seed):
    credit = _song_credit("Seed", "1001")
    raw = _related_song("1", credit, **seed)
    artist = _song_credit("Related", "2001")

    def command(name, **args):
        if name == "music/item_by_uri":
            return raw
        if name == "music/tracks/similar_tracks":
            return []
        if name == "music/artists/similar_artists":
            return [item("artist", "2001", name="Related")]
        assert name == "music/artists/top_tracks"
        return [_related_song("2", artist, "Ordinary Song"),
                _related_song("3", artist, "Christmas Tune")]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_discovery(f"{APPLE}://track/1", "david", "apple")
    assert [i["name"] for i in data["related_tracks"]] == ["Christmas Tune", "Ordinary Song"]
    assert data["related_sections"][0]["seasonal_excluded"] == 0


def test_related_song_context_uses_metadata_and_title_diversity(monkeypatch):
    credit = _song_credit("Seed", "1001")
    seed = _related_song("1", credit, "Seed Song", metadata={"genres": ["Jazz", "Music"]})
    direct = _related_song("2", _song_credit("Direct", "1002"), "Christmas direct")
    artists = [
        item("artist", str(i), name=f"Related {i}", metadata={"genres": genres})
        for i, genres in [(2001, ["Music"]), (2002, []), (2003, ["Pop"]),
                          (2004, []), (2005, ["Jazz"])]
    ]
    calls = []

    def command(name, **args):
        calls.append(name)
        if name == "music/item_by_uri":
            return seed
        if name == "music/tracks/similar_tracks":
            return [direct]
        if name == "music/artists/similar_artists":
            return artists
        assert name == "music/artists/top_tracks"
        ident = args["item_id"]
        artist = _song_credit(f"Related {ident}", ident)
        return [
            _related_song(ident + "1", artist, "Seed Song"),
            _related_song(ident + "2", artist, "Christmas Tune"),
            _related_song(ident + "3", artist, "Winter Tune", metadata={"genres": ["Holiday"]}),
            _related_song(ident + "4", artist, "Quiet Tune",
                          album={"name": "Christmas Album"}),
            _related_song(ident + "5", artist, f"Unknown Genre {ident}"),
            _related_song(ident + "6", artist, f"Holiday {ident}", metadata={"genres": ["Jazz"]}),
            _related_song(ident + "7", artist, f"Another Tune {ident}",
                          metadata={"genres": ["Jazz"]}),
        ]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_discovery(f"{APPLE}://track/1", "david", "apple")
    assert [i["name"] for i in data["tracks"]] == ["Christmas direct"]
    assert len(data["related_tracks"]) == 12
    assert data["related_sections"][0]["name"] == "Related 2005"
    assert len(data["related_sections"]) == 4
    assert all(s["seasonal_excluded"] == 3 for s in data["related_sections"])
    assert not any(i["name"] == "Seed Song" for i in data["related_tracks"])
    assert sum(i["recommendation_genre_overlap"] for i in data["related_tracks"]) == 8
    assert all(i["name"].startswith("Holiday ") for i in data["related_tracks"][:4])
    assert all(i["name"].startswith("Another Tune ") for i in data["related_tracks"][4:8])
    assert all(i["name"].startswith("Unknown Genre ") for i in data["related_tracks"][8:])
    assert calls.count("music/artists/top_tracks") == 4



def test_related_song_era_uses_verified_album_tracks_only(monkeypatch):
    album = item("album", "1", name="Original edition", year=1975, album_type="album")

    def command(name, **args):
        if name == "music/item_by_uri":
            return item("artist", "10", name="Eagles")
        assert args["provider_instance_id_or_domain"] == APPLE
        if name == "music/artists/similar_artists":
            return [item("artist", "20", name="Related")]
        if name == "music/artists/artist_albums":
            return [album, item("album", "2", year=1981, album_type="album")]
        assert name == "music/albums/album_tracks" and args["item_id"] == "1"
        return [item("track", "3", album=album), item("track", "4", ALEXIS, album=album),
                item("track", "5", album=item("album", "99"))]

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_plan("songs by artists similar to Eagles from 1970s", "david", "apple",
                              source=APPLE, seed=f"{APPLE}://artist/10")
    assert [x["uri"] for x in data["items"]] == [f"{APPLE}://track/3"]
    assert data["items"][0]["plan_album"]["year"] == 1975
    assert data["items"][0]["plan_evidence"]["matched"][0]["origin"] == "album_release_year"
    assert data["sections"][0]["outside_era"] == 1


def test_context_era_without_genre_never_invents_taxonomy(monkeypatch):
    monkeypatch.setattr(server.client, "command",
                        lambda *a, **k: pytest.fail("No implicit catalog access"))
    query = "music from the seventies for a dinner party"
    data = server.search_plan(query)
    assert data["status"] == "choose_source" and not data["library_supported"]
    assert server.search_plan(query, library=True)["status"] == "scope_unsupported"
    assert server._plan_catalog_terms(data["plan"], APPLE) == [
        "dinner party albums 1970s", "dinner party 1970s", "dinner party",
    ]


def test_era_playlist_mode_uses_bounded_exact_source_and_title_evidence(monkeypatch):
    calls = []
    query = "find upbeat 80s pop for driving"

    def command(name, **args):
        calls.append((name, args))
        return {"playlists": [
            item("playlist", "pl.good", APPLE, name="80s Upbeat Pop Road Trip"),
            item("playlist", "pl.partial", APPLE, name="Pop Road Trip"),
            item("playlist", "pl.wrong", APPLE, name="90s Upbeat Pop Road Trip"),
            item("playlist", "pl.season", APPLE, name="80s Upbeat Pop Christmas Road Trip"),
            item("playlist", "pl.foreign", ALEXIS, name="80s Upbeat Pop Road Trip"),
            item("playlist", "ra.station", APPLE, name="80s Upbeat Pop Road Trip"),
            item("playlist", "pl.library", APPLE, uri="library://playlist/9"),
        ]}

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_plan(query, "david", "apple", source=APPLE, playlists=True)
    assert data["playlist_mode"] and data["status"] == "limited"
    assert len(calls) == 3
    assert all(name == "music/search" and args["media_types"] == ["playlist"]
               and args["providers"] == [APPLE] and args["limit"] == 20
               for name, args in calls)
    assert [args["search_query"] for _, args in calls] == [
        query, "80s pop upbeat road trip", "1980s pop",
    ]
    assert [x["uri"] for x in data["items"][:2]] == [
        f"{APPLE}://playlist/pl.good", f"{APPLE}://playlist/pl.partial",
    ]
    assert len(data["items"]) == 4
    assert not data["items"][0]["context_evidence"]["missing"]
    assert not data["items"][0].get("year")
    assert all(x.get("context_conflicts") for x in data["items"][2:])


def test_era_playlist_scope_and_relation_refusals_do_not_dispatch(monkeypatch):
    monkeypatch.setattr(server.client, "command",
                        lambda *a, **k: pytest.fail("No implicit catalog call"))
    query = "music from 1970s for dinner"
    for kwargs in ({}, {"source": ALEXIS}, {"source": APPLE, "library": True},
                   {"source": APPLE, "seed": f"{APPLE}://artist/1"}):
        with pytest.raises(ValueError):
            server.search_plan(query, "david", playlists=True, **kwargs)
    with pytest.raises(ValueError):
        server.search_plan(PLAN_QUERY, "david", source=APPLE, playlists=True)


def test_era_playlist_provider_description_provenance_is_bounded_and_private(monkeypatch):
    def command(name, **args):
        assert name == "music/search" and args["providers"] == [APPLE]
        return {"playlists": [
            item("playlist", "pl.desc", APPLE, name="Jazz Dinner",
                 metadata={"description": "<b>Relaxing</b> jazz from the seventies."}),
            item("playlist", "pl.foreign", ALEXIS, name="Jazz Dinner",
                 metadata={"description": "Relaxing jazz from the seventies"}),
            item("playlist", "pl.bad", APPLE, name="Not Jazz Dinner",
                 metadata={"description": "Relaxing jazz from the seventies"}),
        ]}

    monkeypatch.setattr(server.client, "command", command)
    data = server.search_plan("relaxing jazz from 1970s for dinner", "david", "apple",
                              source=APPLE, playlists=True)
    assert data["catalog"]["description_count"] == 2
    assert len(data["items"]) == 2
    assert not data["items"][0]["context_evidence"]["missing"]
    matched = data["items"][0]["context_evidence"]["matched"]
    assert any(m["origin"] == "description" for m in matched)
    assert all("_context_description" not in x for x in data["items"])
    assert data["items"][1]["context_evidence"]["missing"] == [{"kind": "genre", "value": "jazz"}]
