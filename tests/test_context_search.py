"""Contextual search acceptance matrix independent of the provider fixtures."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "context_search_test_module", ROOT / "standalone/context_search.py"
)
assert spec and spec.loader
context_search = importlib.util.module_from_spec(spec)
spec.loader.exec_module(context_search)
context_evidence = context_search.context_evidence
interpret_context = context_search.interpret_context
rank_context = context_search.rank_context


@pytest.mark.parametrize(("query", "expected"), [
    ("relaxing jazz for dinner", [("genre", "jazz"), ("mood", "relaxing"),
                                 ("occasion", "dinner")]),
    ("upbeat music for a party", [("mood", "upbeat"), ("occasion", "party")]),
    ("music appropriate for bedtime", [("occasion", "bedtime")]),
    ("mellow rock for a road trip", [("genre", "rock"), ("mood", "relaxing"),
                                   ("occasion", "road trip")]),
    ("peaceful classical music for studying", [("genre", "classical"),
                                              ("mood", "relaxing"),
                                              ("occasion", "study")]),
    ("energetic hip-hop for working out", [("genre", "hip hop"), ("mood", "upbeat"),
                                         ("occasion", "workout")]),
    ("chill acoustic rock", [("genre", "acoustic rock"), ("mood", "relaxing")]),
    ("smooth jazz for dinner", [("genre", "smooth jazz"), ("occasion", "dinner")]),
    ("calm music for relaxing", [("mood", "relaxing")]),
    ("R&B for dinner", [("genre", "rhythm and blues"), ("occasion", "dinner")]),
    ("dinner", [("occasion", "dinner")]),
    ("relaxed", [("mood", "relaxing")]),
    ("classical", [("genre", "classical")]),
])
def test_complete_context_grammar(query, expected):
    intent = interpret_context(query)
    assert intent["state"] == "structured"
    assert [(f["kind"], f["concept"]) for f in intent["facets"]] == expected


@pytest.mark.parametrize("query", [
    "relaxing jazz from the 1970s", "jazz for dinner with friends",
    "jazz for dinner for a party", "classical with no vocals",
    "jazz but not smooth", "only jazz", "no jazz", "avoid explicit music",
    "songs like Dreams", "rock similar to Eagles",
])
def test_unknown_or_negative_constraints_never_silently_dropped(query):
    intent = interpret_context(query)
    assert intent["state"] in ("name_only", "unsupported")
    assert intent["facets"] == []


@pytest.mark.parametrize(("query", "name", "category", "count"), [
    ("relaxing jazz for dinner", "Mellow Jazz Dinner", "", 3),
    ("relaxing jazz for dinner", "Smooth Jazz Chill", "Jazz", 2),
    ("relaxing jazz for dinner", "Easy Jazz", "Jazz", 2),
    ("relaxing jazz for dinner", "Jazzy Christmas Dinner", "Jazz", 2),
    ("relaxing jazz for dinner", "Jazz Classics", "Jazz", 1),
    ("relaxing jazz for dinner", "Orbit", "Jazz", 1),
    ("relaxing jazz for dinner", "Metal Party", "", 0),
    ("relaxing jazz for dinner", "Jazzed Up", "", 0),
    ("music for bedtime", "Sweet Lullabies", "Sleep", 1),
    ("music for bedtime", "Deep Sleep", "Sleep", 1),
    ("music for bedtime", "Sleepless", "", 0),
    ("music for a party", "Soirée", "", 1),
    ("upbeat music for a party", "Dance Party", "Party", 1),
    ("upbeat music for a party", "Feel Good Party", "Party", 2),
    ("classic rock for dinner", "Rock Dinner", "Rock", 1),
    ("smooth jazz for dinner", "Jazz", "Jazz", 0),
    ("acoustic folk for dinner", "Folk & Acoustic", "", 1),
    ("jazz for dinner", "Not Jazz", "", 0),
    ("jazz for dinner", "Not Jazz", "Jazz", 0),
    ("jazz for dinner", "Dinner Jazz Jazz Jazz", "", 2),
    ("relaxing jazz for dinner", "Unwind Jazz", "", 2),
])
def test_title_and_category_evidence_matrix(query, name, category, count):
    intent = interpret_context(query)
    evidence = context_evidence(intent, name, category)
    assert len(evidence["matched"]) == count
    assert len(evidence["matched"]) + len(evidence["missing"]) == len(intent["facets"])
    assert len({m["kind"] for m in evidence["matched"]}) == count


def test_exact_origin_and_alias_evidence():
    intent = interpret_context("relaxing jazz for dinner")
    evidence = context_evidence(intent, "Chill", "Jazz")
    assert evidence["matched"] == [
        {"kind": "genre", "value": "jazz", "origin": "category",
         "match": "exact", "phrase": "jazz"},
        {"kind": "mood", "value": "relaxing", "origin": "title",
         "match": "alias", "phrase": "chill"},
    ]
    assert evidence["missing"] == [{"kind": "occasion", "value": "dinner"}]


def test_ranking_coverage_before_exactness_then_title_and_stable_native_order():
    names = ["Orbit", "Jazz Classics", "Easy Jazz", "Mellow Jazz Dinner",
             "Jazz Live", "Smooth Jazz Chill", "Relaxing Jazz Dinner", "Unrelated"]
    entries = [{"name": name, "uri": f"fixture://playlist/{i}"}
               for i, name in enumerate(names)]
    rank_context(entries, interpret_context("relaxing jazz for dinner"), "Jazz")
    assert [e["name"] for e in entries] == [
        "Relaxing Jazz Dinner", "Mellow Jazz Dinner", "Easy Jazz",
        "Smooth Jazz Chill", "Jazz Classics", "Jazz Live", "Orbit", "Unrelated",
    ]
    assert {e["uri"] for e in entries} == {f"fixture://playlist/{i}" for i in range(len(names))}


@pytest.mark.parametrize("query", ["", "no jazz", "jazz from 1970s"])
def test_nonstructured_queries_do_not_rerank_or_claim_facets(query):
    entries = [{"name": "Other"}, {"name": "Jazz"}]
    rank_context(entries, interpret_context(query))
    assert entries == [{"name": "Other"}, {"name": "Jazz"}]

@pytest.mark.parametrize(("query", "artist", "era", "route"), [
    ("Mellow acoustic rock from the 1970s, similar to the Eagles",
     "the Eagles", {"from": 1970, "to": 1979}, "related_albums"),
    ("rock similar to Fleetwood Mac", "Fleetwood Mac", None, "related_albums"),
    ("Find me calm jazz for dinner from 1960s, similar to Miles Davis",
     "Miles Davis", {"from": 1960, "to": 1969}, "related_albums"),
    ("discover: relaxing jazz from 1976", "", {"from": 1976, "to": 1976},
     "library_genre_era"),
    ("chill classic rock from the 1980s", "", {"from": 1980, "to": 1989},
     "library_genre_era"),
    ("classic rock from the 1970s for a dinner party", "",
     {"from": 1970, "to": 1979}, "library_genre_era"),
    ("jazz from the 1960s for a quiet evening", "",
     {"from": 1960, "to": 1969}, "library_genre_era"),
    ("rock similar to Eagles from 1970s", "Eagles",
     {"from": 1970, "to": 1979}, "related_albums"),
    ("Find calm jazz like Miles Davis from 1960s for dinner", "Miles Davis",
     {"from": 1960, "to": 1969}, "related_albums"),
    ("jazz albums from 1970s for dinner", "",
     {"from": 1970, "to": 1979}, "library_genre_era"),
])
def test_compound_planner_complete_grammar(query, artist, era, route):
    plan = context_search.interpret_plan(query)
    assert plan["state"] == "structured"
    assert plan["artist"] == artist
    assert plan["era"] == era
    assert plan["route"] == route
    assert any(f["kind"] == "genre" for f in plan["facets"])


@pytest.mark.parametrize("query", [
    "relaxing jazz for dinner", "rock albums from 1970s", "artists similar to Eagles",
    "mellow rock from 1973s", "mellow rock from 1970s similar to",
    "jazz from 1970s similar to Eagles without vocals",
    "rock similar to Eagles or Fleetwood Mac",
    "jazz from 1970s for dinner from 1980s",
    "rock similar to Eagles from 1973s",
    "albums by artists similar to Eagles or Fleetwood Mac from 1970s",
    "jazz from 1970s for a dinner party without vocals",
    "rock with strings from 1970s similar to Eagles", "only jazz similar to Miles Davis",
    "mellow rock from 1970s similar to Eagles with acoustic guitars",
])
def test_compound_planner_refuses_ambiguous_or_simple_requests(query):
    assert context_search.interpret_plan(query)["state"] == "unsupported"


def test_compound_metadata_evidence_never_confuses_broad_genre_or_mood():
    plan = context_search.interpret_plan("mellow acoustic rock from 1970s similar to Eagles")
    data = context_search.plan_album_evidence(plan, ["Rock", "Music"], 1975, True)
    assert [m["kind"] for m in data["matched"]] == ["era", "relation"]
    assert [m["kind"] for m in data["missing"]] == ["genre", "mood"]
    exact = context_search.plan_album_evidence(plan, ["Acoustic Rock"], 1977, True)
    assert [m["kind"] for m in exact["matched"]] == ["genre", "era", "relation"]
    assert exact["missing"] == [{"kind": "mood", "value": "mellow"}]
    unknown = context_search.plan_album_evidence(plan, [], None, False)
    assert not unknown["matched"] and len(unknown["missing"]) == 4

@pytest.mark.parametrize(("query", "artist", "era"), [
    ("albums by artists similar to the Eagles from the 1970s", "the Eagles",
     {"from": 1970, "to": 1979}),
    ("Show albums from bands like Fleetwood Mac", "Fleetwood Mac", None),
    ("albums by artists similar to Miles Davis from 1965", "Miles Davis",
     {"from": 1965, "to": 1965}),
])
def test_explicit_related_album_intent_without_invented_genre(query, artist, era):
    plan = context_search.interpret_plan(query)
    assert plan == {"state": "structured", "facets": [], "era": era,
                    "artist": artist, "route": "related_albums"}


@pytest.mark.parametrize(("query", "concept"), [
    ("classic rock from the 1970s for a dinner party", "dinner party"),
    ("jazz from the 1960s for a quiet evening", "quiet evening"),
])
def test_combined_context_keeps_full_occasion_unconfirmed_on_albums(query, concept):
    plan = context_search.interpret_plan(query)
    assert plan["facets"][1]["kind"] == "occasion"
    assert plan["facets"][1]["concept"] == concept
    evidence = context_search.plan_album_evidence(
        plan, [plan["facets"][0]["concept"]], plan["era"]["from"], False,
    )
    assert [m["kind"] for m in evidence["matched"]] == ["genre", "era"]
    assert evidence["missing"] == [{"kind": "occasion", "value": plan["facets"][1]["value"]}]


def test_related_album_occasion_after_seed_remains_explicit():
    plan = context_search.interpret_plan(
        "albums by artists similar to Miles Davis from 1960s for a quiet evening",
    )
    assert plan["artist"] == "Miles Davis"
    assert plan["facets"] == [
        {"kind": "occasion", "value": "a quiet evening", "concept": "quiet evening"},
    ]



@pytest.mark.parametrize(("query", "genres", "phrase"), [
    ("classic rock from 1970s for dinner", ["Rock"], "Rock"),
    ("smooth jazz from 1960s for dinner", ["Jazz"], "Jazz"),
    ("mellow acoustic folk from 1990s", ["Folk"], "Folk"),
    ("classic rock from 1970s for dinner", ["Classical", "Hard Rock"], None),
    ("classic rock from 1970s for dinner", ["Classic Rock", "Rock"], None),
])
def test_broader_genre_is_supporting_not_full_evidence(query, genres, phrase):
    plan = context_search.interpret_plan(query)
    evidence = context_search.plan_album_evidence(plan, genres, plan["era"]["from"], False)
    if phrase:
        assert evidence["supporting"] == [
            {"kind": "genre_family", "value": plan["facets"][0]["value"],
             "origin": "genre_metadata", "phrase": phrase},
        ]
        assert "genre" in {m["kind"] for m in evidence["missing"]}
    else:
        assert not evidence["supporting"]
    assert all(m["kind"] != "occasion" and m["kind"] != "mood" for m in evidence["matched"])


def test_plan_rank_exact_before_broader_before_unconfirmed():
    plan = context_search.interpret_plan("classic rock from 1970s for dinner")
    rows = [{"name": name,
             "plan_evidence": context_search.plan_album_evidence(plan, genres, 1975, False)}
            for name, genres in [("unknown", []), ("broad", ["Rock"]),
                                 ("exact", ["Classic Rock"]), ("unknown2", ["Classical"])]]
    rows.sort(key=context_search.plan_album_rank, reverse=True)
    assert [r["name"] for r in rows] == ["exact", "broad", "unknown", "unknown2"]


@pytest.mark.parametrize(("query", "label", "match"), [
    ("soul", "Neo Soul", "subgenre"),
    ("soul", "Classic Soul", "subgenre"),
    ("jazz", "Bebop", "subgenre"),
    ("classic rock", "Rock", None),
    ("classic rock", "Hard Rock", None),
    ("soul", "R&B/Soul", None),
    ("soul", "Soulful Pop", None),
])
def test_genre_hierarchy_does_not_promote_siblings_or_umbrella(query, label, match):
    plan = context_search.genre_metadata_plan(query, None)
    evidence = context_search.plan_album_evidence(plan, [label], None, False)
    assert (evidence["matched"][0]["match"] if evidence["matched"] else None) == match
    if query == "soul" and label == "R&B/Soul":
        assert evidence["supporting"][0]["phrase"] == label
        assert evidence["missing"] == [{"kind": "genre", "value": "soul"}]


def test_recommendation_genre_affinity_and_explicit_seasonal_context():
    assert context_search.genre_affinity(["Jazz", "Music"], ["Bebop"]) == 2
    assert context_search.genre_affinity(["Rock"], ["Classic Rock"]) == 2
    assert context_search.genre_affinity(["Jazz"], ["Children's Music"]) == 0
    assert context_search.genre_affinity(["Music"], ["Pop"]) == 1
    assert context_search.genre_affinity(["Jazz"], []) == 1
    assert context_search.seasonal_context("A Song", ["Holiday"])
    assert context_search.seasonal_context("Jingle Bell Rock", [])
    assert context_search.seasonal_context("Christmas Song", [])
    assert not context_search.seasonal_context("Holiday", ["Rock"])
    assert not context_search.seasonal_context("Winter Song", ["Folk"])


@pytest.mark.parametrize(("query", "genre", "mood", "occasion"), [
    ("find upbeat 80s pop for driving", "pop", "upbeat", "road trip"),
    ("90s alternative rock for a road trip", "alternative rock", None, "road trip"),
    ("music from the seventies for a dinner party", None, None, "dinner party"),
    ("give me some calm jazz from the sixties", "jazz", "relaxing", None),
])
def test_conversational_periods_preserve_complete_facets(query, genre, mood, occasion):
    plan = context_search.interpret_plan(query)
    assert plan["state"] == "structured"
    assert {f["kind"]: f["concept"] for f in plan["facets"]} == {
        kind: value for kind, value in (("genre", genre), ("mood", mood),
                                       ("occasion", occasion)) if value
    }
    assert plan["era"]["to"] - plan["era"]["from"] == 9


def test_explicit_track_plan_uses_artist_seed_and_period():
    plan = context_search.interpret_plan("songs by artists similar to Eagles from 1970s")
    assert plan["route"] == "related_tracks"
    assert plan["artist"] == "Eagles"
    assert plan["era"] == {"from": 1970, "to": 1979}
    assert not plan["facets"]
    conflict = context_search.interpret_plan("jazz from the 80s for dinner from 1970s")
    assert conflict["state"] == "unsupported"


def test_context_conversational_scaffolding_and_occasion():
    assert context_search.interpret_context("find music to listen to while cooking")["facets"] == [
        {"kind": "occasion", "value": "cooking", "concept": "cooking"},
    ]


def test_context_playlist_period_and_seasonal_mismatch_rank_below_relevant_titles():
    intent = context_search.interpret_context("relaxing jazz for dinner")
    intent["era"] = {"from": 1970, "to": 1979}
    names = ["Christmas Relaxing Jazz Dinner 1970s", "Relaxing Jazz Dinner 1980s",
             "Jazz Dinner 70s", "Relaxing Jazz Dinner", "Relaxing Jazz Dinner 1970s 1980s",
             "Relaxing Jazz Dinner Seventies", "Relaxing Jazz Dinner 1975"]
    rows = [{"name": name} for name in names]
    context_search.rank_context(rows, intent)
    assert [r["name"] for r in rows[:3]] == [
        "Relaxing Jazz Dinner Seventies", "Relaxing Jazz Dinner 1975", "Jazz Dinner 70s",
    ]
    assert all(r.get("context_conflicts") for r in rows[-3:])
    assert not rows[0]["context_evidence"]["missing"]
    assert rows[3]["context_evidence"]["missing"] == [{"kind": "era", "value": "1970–1979"}]
    assert all(m["origin"] == "title" for m in rows[0]["context_evidence"]["matched"])


def test_context_specific_soft_classical_title_alias_is_not_audio_evidence():
    intent = context_search.interpret_context("peaceful classical music for studying")
    evidence = context_search.context_evidence(intent, "Soft Classical Music for Studying")
    assert not evidence["missing"]
    assert next(m for m in evidence["matched"] if m["kind"] == "mood")["origin"] == "title"
    assert context_search.context_evidence(intent, "Classical Music for Studying")["missing"]


def test_provider_description_fills_only_missing_facets_without_overriding_title():
    intent = context_search.interpret_context("relaxing jazz for dinner")
    intent["era"] = {"from": 1970, "to": 1979}
    rows = [
        {"name": "Jazz Dinner", "_context_description": "Relaxing classics from the seventies"},
        {"name": "Not Jazz Dinner", "_context_description": "Relaxing jazz from the 1970s"},
        {"name": "Jazz Dinner 1980s", "_context_description": "Relaxing jazz from the 1970s"},
        {"name": "Jazz Dinner", "_context_description": "Relaxing jazz artist born in 1975"},
    ]
    context_search.rank_context(rows, intent)
    assert not rows[0]["context_evidence"]["missing"]
    assert {m["kind"]: m["origin"] for m in rows[0]["context_evidence"]["matched"]} == {
        "genre": "title", "mood": "description", "occasion": "title", "era": "description",
    }
    assert rows[1]["name"] == "Not Jazz Dinner"
    assert rows[1]["context_evidence"]["missing"] == [{"kind": "genre", "value": "jazz"}]
    assert rows[2]["context_evidence"]["missing"] == [{"kind": "era", "value": "1970–1979"}]
    assert rows[-1]["context_conflicts"] == ["Title names a different period"]
    assert rows[-1]["context_evidence"]["missing"] == [{"kind": "era", "value": "1970–1979"}]
