"""Conservative contextual retrieval evidence, not audio classification.

No network calls, learned preferences, guessed identities or queue changes.
All result evidence comes from native names and the selected native category.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

# Canonical concepts and bounded lexical alternatives. Broad genre aliases
# deliberately do not collapse compound styles (e.g. classic rock -> rock).
GENRES = {
    name: (name,) for name in (
        "classic rock", "acoustic folk", "acoustic rock", "folk rock", "soft rock",
        "hard rock", "progressive rock", "indie rock", "alternative rock",
        "country rock", "blues rock", "smooth jazz", "vocal jazz", "cool jazz",
        "latin jazz", "bossa nova", "hip hop", "rhythm and blues", "synth pop",
        "jazz", "folk", "rock", "blues", "classical", "country", "pop",
        "reggae", "electronic", "disco", "funk", "metal", "soul", "gospel",
        "bluegrass", "ambient",
    )
}
GENRES.update({
    "jazz": ("jazz", "jazzy"),
    "acoustic folk": ("acoustic folk", "folk acoustic", "folk and acoustic"),
    "hip hop": ("hip hop", "hiphop"),
    "rhythm and blues": ("rhythm and blues", "r b", "r and b", "rnb"),
    "electronic": ("electronic", "electronica"),
})
MOODS = {
    "relaxing": ("relaxing", "relaxed", "relax", "chill", "chilled", "chillout",
                 "chill out", "calm", "calming", "mellow", "easy listening",
                 "easy jazz", "unwind", "peaceful", "soothing"),
    "upbeat": ("upbeat", "energetic", "high energy", "lively", "feel good"),
    "sleepy": ("sleepy", "dreamy", "drowsy"),
    "romantic": ("romantic", "romance", "love songs"),
}
OCCASIONS = {
    "dinner": ("dinner", "dining", "supper"),
    "party": ("party", "a party", "parties", "soiree", "celebration", "pregame"),
    "bedtime": ("bedtime", "sleep", "lullaby", "lullabies", "goodnight",
                "fall asleep", "asleep"),
    "study": ("study", "studying", "focus", "concentration"),
    "workout": ("workout", "working out", "exercise", "gym", "training"),
    "cooking": ("cooking", "cook"),
    "road trip": ("road trip", "a road trip", "in the car", "driving"),
    "relaxing": ("relaxing", "relax", "unwind", "relaxation"),
}
NEGATIVE = {"not", "no", "without", "except", "avoid", "excluding", "exclude", "only"}
FILLER = {"a", "an", "the", "for", "music", "songs", "appropriate", "please"}
LEXICONS = {"genre": GENRES, "mood": MOODS, "occasion": OCCASIONS}


def _words(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value.casefold())
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", folded))


def _concept(kind: str, value: str) -> dict[str, str] | None:
    for canonical, aliases in LEXICONS[kind].items():
        if value in aliases:
            return {"kind": kind, "value": value, "concept": canonical}
    return None


def interpret_context(query: str) -> dict[str, Any]:
    """Only recognize complete supported phrases; never silently drop constraints."""
    text = _words(query)
    result: dict[str, Any] = {"state": "browse", "facets": []}
    if not text:
        return result
    if set(text.split()) & NEGATIVE:
        return {"state": "unsupported", "facets": []}
    result["state"] = "name_only"
    # Explicit discovery may use a single mood, occasion or genre.
    # Ambiguous words like 'relaxing' are mood first unless after 'for'.
    parts = text.split(" for ")
    if len(parts) > 2:
        return result
    prefix = parts[0].removesuffix(" appropriate")
    occasion = _concept("occasion", parts[1]) if len(parts) == 2 else None
    if len(parts) == 2 and occasion is None:
        return result
    prefix = prefix.removesuffix(" music") if prefix != "music" else ""
    mood = None
    genre = None
    # Prefer a whole genre name to splitting a compound into mood + genre.
    if prefix:
        genre = _concept("genre", prefix)
        if genre is None:
            mood = _concept("mood", prefix)
            if mood is None:
                candidates = sorted(
                    {alias for aliases in MOODS.values() for alias in aliases},
                    key=lambda alias: (-len(alias), alias),
                )
                for alias in candidates:
                    if prefix.startswith(alias + " "):
                        possible_genre = _concept("genre", prefix[len(alias) + 1:])
                        if possible_genre:
                            mood = _concept("mood", alias)
                            genre = possible_genre
                            break
            if not mood and not genre:
                if not occasion:
                    occasion = _concept("occasion", prefix)
                if not occasion or prefix != occasion["value"]:
                    return result
    if not (genre or mood or occasion):
        return result
    # Avoid counting the same relaxation intention as two independent facets.
    if mood and mood["concept"] == "relaxing" and occasion and occasion["concept"] == "relaxing":
        occasion = None
    return {"state": "structured", "facets": [f for f in (genre, mood, occasion) if f]}


def _contains_phrase(text: str, phrase: str) -> bool:
    words = text.split()
    target = phrase.split()
    width = len(target)
    for start in range(len(words) - width + 1):
        if words[start:start + width] == target:
            if start and words[start - 1] in NEGATIVE:
                continue
            return True
    return False


def _match_facet(facet: dict[str, str], title: str, category: str) -> dict[str, str] | None:
    aliases = LEXICONS[facet["kind"]][facet["concept"]]
    exact = facet["value"]
    # A direct negative title is not repaired by a broader category name.
    if any(_contains_phrase(title, negation + " " + alias)
           for negation in NEGATIVE - {"only"} for alias in aliases):
        return None
    # Title evidence beats selected category evidence. Exact phrase beats alias.
    for origin, value in (("title", title), ("category", category)):
        if _contains_phrase(value, exact):
            return {"kind": facet["kind"], "value": exact,
                    "origin": origin, "match": "exact", "phrase": exact}
        for alias in aliases:
            if alias != exact and _contains_phrase(value, alias):
                return {"kind": facet["kind"], "value": exact,
                        "origin": origin, "match": "alias", "phrase": alias}
    return None


def context_evidence(intent: dict[str, Any], name: str,
                     category: str = "") -> dict[str, Any]:
    """Explain supported and missing request facets using names only."""
    title = _words(name)
    group = _words(category)
    matched = []
    missing = []
    for facet in intent["facets"]:
        evidence = _match_facet(facet, title, group)
        if evidence:
            matched.append(evidence)
        else:
            missing.append({"kind": facet["kind"], "value": facet["value"]})
    return {"matched": matched, "missing": missing}


def select_context_categories(categories: list[dict[str, Any]],
                              limit: int = 3) -> list[dict[str, Any]]:
    """Choose ranked verified folders that contribute distinct request facets."""
    remaining = list(categories)
    chosen = []
    covered: set[str] = set()
    while remaining and len(chosen) < limit:
        def new_facets(entry: dict[str, Any]) -> set[str]:
            return {m["kind"] for m in entry.get("context_evidence", {}).get("matched", [])
                    } - covered

        # Existing rank order breaks ties; never dispatch unrelated folders.
        best = max(remaining, key=lambda entry: len(new_facets(entry)))
        added = new_facets(best)
        if not added:
            break
        covered |= added
        chosen.append(best)
        remaining.remove(best)
    return chosen


def combined_context_evidence(intent: dict[str, Any], name: str,
                              categories: list[dict[str, str]]) -> dict[str, Any]:
    """Combine only memberships actually observed for the same native URI."""
    title = context_evidence(intent, name)
    matches = {m["kind"]: m for m in title["matched"]}
    for category in categories:
        for match in context_evidence(intent, name, category["name"])["matched"]:
            if match["origin"] != "category":
                continue
            previous = matches.get(match["kind"])
            if previous is None or (previous["origin"] == "category"
                                    and previous["match"] == "alias"
                                    and match["match"] == "exact"):
                matches[match["kind"]] = {
                    **match, "category_id": category["id"],
                    "category_name": category["name"],
                }
    return {
        "matched": [matches[f["kind"]] for f in intent["facets"] if f["kind"] in matches],
        "missing": [{"kind": f["kind"], "value": f["value"]}
                    for f in intent["facets"] if f["kind"] not in matches],
    }


def rank_context(entries: list[dict[str, Any]], intent: dict[str, Any],
                 category: str = "") -> None:
    """Stable lexicographic ranking; no additional provider requests."""
    if intent["state"] != "structured":
        return
    for entry in entries:
        if entry.get("curated_categories"):
            entry["context_evidence"] = combined_context_evidence(
                intent, entry["name"], entry["curated_categories"],
            )
        else:
            entry["context_evidence"] = context_evidence(intent, entry["name"], category)

    def key(entry: dict[str, Any]) -> tuple[int, int, int, int]:
        matched = entry["context_evidence"]["matched"]
        return (
            len(matched),
            sum(m["origin"] == "title" for m in matched),
            sum(m["origin"] == "title" and m["match"] == "exact" for m in matched),
            sum(m["match"] == "exact" for m in matched),
        )

    entries.sort(key=key, reverse=True)
