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
