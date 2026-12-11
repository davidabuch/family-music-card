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
                 "easy jazz", "unwind", "peaceful", "soothing",
                 "soft classical", "gentle classical", "gentle guitar", "gentle piano",
                 "soft piano", "soft jazz"),
    "upbeat": ("upbeat", "energetic", "high energy", "lively", "feel good"),
    "sleepy": ("sleepy", "dreamy", "drowsy"),
    "romantic": ("romantic", "romance", "love songs"),
}
OCCASIONS = {
    "dinner": ("dinner", "dining", "supper"),
    "dinner party": ("dinner party", "a dinner party", "dinner parties"),
    "quiet evening": ("quiet evening", "a quiet evening", "quiet evenings"),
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


def conversational_text(query: str) -> str:
    """Strip only bounded conversational scaffolding, not arbitrary title words."""
    text = re.sub(
        r"^(?:(?:find|show|recommend|give)(?: me)?|play)\s+(?:some\s+)?",
        "", query.strip(), flags=re.I,
    )
    text = re.sub(r"^some\s+", "", text, flags=re.I)
    return re.sub(r"\bmusic (?:to listen to )?while\s+", "music for ", text, flags=re.I)


_DECADE_NAMES = {
    "fifties": 1950, "sixties": 1960, "seventies": 1970,
    "eighties": 1980, "nineties": 1990,
}
_DECADE = r"(?:[5-9]0s|(?:18|19|20)\d0s|fifties|sixties|seventies|eighties|nineties)"


def _decade_text(value: str) -> str:
    value = value.casefold()
    if value in _DECADE_NAMES:
        return str(_DECADE_NAMES[value]) + "s"
    return "19" + value if len(value) == 3 else value


def normalize_period_phrasing(text: str) -> str:
    """Normalize explicit period clauses and fully recognized leading style phrases."""
    text = re.sub(
        rf"(\b(?:from|in)\s+(?:the\s+)?)[’']?({_DECADE})\b",
        lambda m: m[1] + _decade_text(m[2]), text, flags=re.I,
    )
    match = re.fullmatch(rf"(.*?)[’']?\b({_DECADE})\s+(.+)", text, re.I)
    if match:
        prefix, period, suffix = match.groups()
        # Never reinterpret a period inside a literal artist/title.
        candidate = (prefix + suffix).strip()
        if interpret_context(candidate)["state"] == "structured":
            return candidate + " from " + _decade_text(period)
    return text


def interpret_context(query: str) -> dict[str, Any]:
    """Only recognize complete supported phrases; never silently drop constraints."""
    text = _words(conversational_text(query))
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


def _negative_facet(facet: dict[str, str], text: str) -> bool:
    aliases = LEXICONS[facet["kind"]][facet["concept"]]
    return any(_contains_phrase(text, negation + " " + alias)
               for negation in NEGATIVE - {"only"} for alias in aliases)


def _match_facet(facet: dict[str, str], title: str, category: str) -> dict[str, str] | None:
    aliases = LEXICONS[facet["kind"]][facet["concept"]]
    exact = facet["value"]
    # A direct negative title is not repaired by a broader category name.
    if _negative_facet(facet, title):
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
    remaining = [entry for entry in categories if not entry.get("context_conflicts")]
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


def _playlist_period_evidence(name: str, era: dict[str, int],
                              decade_only: bool = False) -> tuple[dict | None, bool]:
    """An explicit title period is a curator label, not track-year evidence."""
    tokens = re.findall(
        r"(?<!\w)(?:(?:18|19|20)\d{2}(?:[’']?s)?|[5-9]0[’']?s|"
        r"fifties|sixties|seventies|eighties|nineties)(?!\w)", name, re.I,
    )
    ranges = []
    for token in tokens:
        normalized = _decade_text(token.replace("'", "").replace("’", ""))
        # _decade_text also accepts explicit four-digit single years.
        decade = normalized.endswith("s")
        start = int(normalized.rstrip("s"))
        if (decade and start % 10) or (decade_only and not decade):
            continue
        ranges.append((start, start + 9 if decade else start, token))
    low, high = era["from"], era["to"]
    conflicting = any(end < low or start > high for start, end, _ in ranges)
    if not ranges or conflicting or any(start < low or end > high for start, end, _ in ranges):
        return None, conflicting
    value = str(low) if low == high else f"{low}–{high}"
    return {"kind": "era", "value": value, "origin": "title", "match": "alias",
            "phrase": ", ".join(token for _, _, token in ranges)}, False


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

        description = _words(entry.get("_context_description", ""))
        if description:
            # Keep positive title or observed category evidence. Fill only missing
            # facets using actual returned text; a negative title takes priority.
            evidence = entry["context_evidence"]
            matches = {m["kind"]: m for m in evidence["matched"]}
            for facet in intent["facets"]:
                if facet["kind"] in matches or _negative_facet(facet, _words(entry["name"])):
                    continue
                match = _match_facet(facet, description, "")
                if match:
                    matches[facet["kind"]] = {**match, "origin": "description"}
            evidence["matched"] = [matches[f["kind"]] for f in intent["facets"]
                                   if f["kind"] in matches]
            evidence["missing"] = [{"kind": f["kind"], "value": f["value"]}
                                   for f in intent["facets"] if f["kind"] not in matches]
        conflicts = []
        if seasonal_context(entry["name"], [], category):
            conflicts.append("Explicit seasonal title or category")
        era = intent.get("era")
        if era:
            evidence, conflicting = _playlist_period_evidence(entry["name"], era)
            if not evidence and not conflicting and era["to"] - era["from"] == 9:
                # A description can mention a decade, but isolated years can
                # refer to unrelated artist history. Never infer recording dates.
                described, _ = _playlist_period_evidence(
                    entry.get("_context_description", ""), era, decade_only=True,
                )
                if described:
                    evidence = {**described, "origin": "description"}
            if evidence:
                entry["context_evidence"]["matched"].append(evidence)
            else:
                value = str(era["from"]) if era["from"] == era["to"] else (
                    f"{era['from']}–{era['to']}"
                )
                entry["context_evidence"]["missing"].append({"kind": "era", "value": value})
            if conflicting:
                conflicts.append("Title names a different period")
        if conflicts:
            entry["context_conflicts"] = conflicts
        else:
            entry.pop("context_conflicts", None)

    def key(entry: dict[str, Any]) -> tuple[int, int, int, int, int, int, int]:
        matched = entry["context_evidence"]["matched"]
        return (
            int(not entry.get("context_conflicts")),
            len(matched),
            int(any(m["kind"] == "era" for m in matched)),
            sum(m["origin"] == "title" for m in matched),
            sum(m["origin"] == "title" and m["match"] == "exact" for m in matched),
            sum(m["origin"] == "description" for m in matched),
            sum(m["match"] == "exact" for m in matched),
        )

    entries.sort(key=key, reverse=True)


def interpret_plan(query: str) -> dict[str, Any]:
    """Parse bounded compound clauses in either order without dropping constraints."""
    text = conversational_text(query)
    text = re.sub(r"^discover\s*:\s*", "", text, flags=re.I)
    text = normalize_period_phrasing(text)
    result: dict[str, Any] = {"state": "unsupported", "facets": [],
                              "era": None, "artist": "", "route": None}
    if not text or len(text) > 160 or set(_words(text).split()) & NEGATIVE:
        return result
    # A period can precede an occasion or relation, or follow the seed.
    # Require an explicit clause boundary; never extract digits inside a name.
    periods = list(re.finditer(
        r"(?:\s*,\s*|\s+)(?:released\s+in|from|in)\s+(?:the\s+)?"
        r"((?:18|19|20)\d{2})(s?)\b"
        r"(?=\s*(?:$|,?\s*(?:similar\s+to|like|for)\s+))", text, re.I,
    ))
    if len(periods) > 1:
        return result
    era = None
    if periods:
        period = periods[0]
        start = int(period[1])
        if period[2] and start % 10:
            return result
        era = {"from": start, "to": start + 9 if period[2] else start}
        text = (text[:period.start()] + text[period.end():]).strip()
    # The artist remains an unresolved literal seed requiring explicit selection.
    relation = re.fullmatch(
        r"(.+?)(?:\s*,\s*|\s+)(?:similar\s+to|like)\s+(.+)", text, re.I,
    )
    artist = ""
    explicit_albums = False
    explicit_tracks = False
    if relation:
        text, artist = relation.groups()
        text = text.strip()
        explicit_albums = bool(re.fullmatch(r"albums\s+(?:by|from)\s+(?:artists|bands)",
                                            text, re.I))
        explicit_tracks = bool(re.fullmatch(r"(?:songs|tracks)\s+(?:by|from)\s+(?:artists|bands)",
                                            text, re.I))
        artist = artist.strip()
        # A recognized final occasion can follow the seed. Keep it as evidence
        # to evaluate, not as part of the seed or a verified suitability claim.
        occasion = re.search(r"(?:\s*,\s*|\s+)for\s+(.+)$", artist, re.I)
        if occasion and _concept("occasion", _words(occasion[1])):
            artist = artist[:occasion.start()].strip()
            text = ("music" if explicit_albums or explicit_tracks else text) + " for " + occasion[1]
        if (not artist or len(artist) > 80 or "," in artist
                or re.search(r"\b(?:similar to|from|released in|with|and|or|but|during|for|"
                             r"in (?:the )?\d{4}s?)\b", artist, re.I)):
            return result
    if (explicit_albums or explicit_tracks) and re.fullmatch(
        r"(?:albums|songs|tracks)\s+(?:by|from)\s+(?:artists|bands)", text, re.I,
    ):
        facets: list[dict[str, str]] = []
    else:
        if not artist:
            # Album requests are compatible with this album-only route; other
            # media types remain with their existing dedicated search paths.
            text = re.sub(r"\s+albums(?=\s*(?:$|,?\s*for\s+))", "", text,
                          count=1, flags=re.I)
        intent = interpret_context(text)
        if intent["state"] != "structured":
            return result
        facets = intent["facets"]
    genre = next((f for f in facets if f["kind"] == "genre"), None)
    context_requested = any(f["kind"] in ("mood", "occasion") for f in facets)
    if not (artist and (genre or explicit_albums or explicit_tracks)
            or not artist and era and context_requested):
        return result
    route = "library_genre_era"
    if artist:
        route = "related_tracks" if explicit_tracks else "related_albums"
    return {"state": "structured", "facets": facets, "era": era, "artist": artist,
            "route": route}


# Broader taxonomy labels are supporting evidence only. They never satisfy
# a narrower requested style or a mood/occasion constraint.
GENRE_PARENT = {
    "classic rock": "rock", "acoustic rock": "rock", "folk rock": "rock",
    "soft rock": "rock", "hard rock": "rock", "progressive rock": "rock",
    "indie rock": "rock", "alternative rock": "rock", "country rock": "rock",
    "blues rock": "rock", "acoustic folk": "folk", "smooth jazz": "jazz",
    "vocal jazz": "jazz", "cool jazz": "jazz", "latin jazz": "jazz",
    "bebop": "jazz", "hard bop": "jazz", "modal jazz": "jazz",
    "jazz fusion": "jazz", "piano jazz": "jazz", "traditional jazz": "jazz",
    "classic soul": "soul", "neo soul": "soul", "southern soul": "soul",
    "deep soul": "soul", "northern soul": "soul", "psychedelic soul": "soul",
    "roots reggae": "reggae", "dub reggae": "reggae", "reggae fusion": "reggae",
    "traditional folk": "folk", "contemporary folk": "folk", "indie folk": "folk",
    "folk pop": "folk", "synth pop": "pop", "indie pop": "pop",
    "dance pop": "pop", "traditional pop": "pop",
    "classical crossover": "classical", "baroque": "classical",
    "chamber music": "classical", "orchestral": "classical",
}
# Joint service categories provide family evidence, not a narrower verified style.
GENRE_UMBRELLA = {"r b soul": {"rhythm and blues", "soul"},
                  "hip hop rap": {"hip hop"}, "pop rock": {"pop", "rock"}}
GENERIC_LABELS = {"music", "unknown", "other", "holiday", "christmas"}


def genre_label_family(labels: list[str]) -> set[str]:
    """Bounded explicit taxonomy normalization for comparative ranking."""
    concepts = set()
    for label in labels:
        normalized = _words(label)
        if not normalized or normalized in GENERIC_LABELS:
            continue
        if normalized in GENRE_UMBRELLA:
            concepts.update(GENRE_UMBRELLA[normalized])
            continue
        facet = _concept("genre", normalized)
        concept = facet["concept"] if facet else normalized
        concepts.add(concept)
        if parent := GENRE_PARENT.get(concept):
            concepts.add(parent)
    return concepts


def genre_affinity(seed_labels: list[str], candidate_labels: list[str]) -> int:
    """Metadata overlap is a ranking hint, not proof of acoustic similarity."""
    seed = genre_label_family(seed_labels)
    candidate = genre_label_family(candidate_labels)
    if not seed or not candidate:
        return 1
    return 2 if seed & candidate else 0


def seasonal_context(name: str, labels: list[str], album: str = "") -> bool:
    """Recognize explicit seasonal labels or unambiguous title phrases only."""
    if any(_words(label) in {
        "holiday", "christmas", "christmas music", "holiday music",
        "halloween", "hanukkah", "chanukah", "kwanzaa", "seasonal",
    } for label in labels):
        return True
    return any(_contains_phrase(_words(title), phrase)
               for title in (name, album) for phrase in (
                   "christmas", "xmas", "santa claus", "jingle bells", "jingle bell",
                   "hanukkah", "chanukah", "kwanzaa", "halloween", "silent night", "o holy night",
               ))


def genre_metadata_plan(query: str, era_range: tuple[int, int] | None) -> dict[str, Any]:
    """An explicit genre request may use a label outside the known vocabulary."""
    normalized = _words(query)
    facet = _concept("genre", normalized) or {
        "kind": "genre", "value": normalized, "concept": normalized,
    }
    return {"facets": [{**facet, "value": query}], "artist": "",
            "era": {"from": era_range[0], "to": era_range[1]} if era_range else None}


def plan_album_rank(entry: dict[str, Any]) -> tuple[int, int, int]:
    evidence = entry["plan_evidence"]
    exact = sum(m.get("match") == "exact" for m in evidence["matched"])
    return len(evidence["matched"]), exact, len(evidence.get("supporting", []))


def plan_album_evidence(plan: dict[str, Any], genres: list[str],
                        year: Any, related: bool) -> dict[str, Any]:
    """Album evidence uses native metadata, never title/category mood inference."""
    matched = []
    missing = []
    supporting = []
    for facet in plan["facets"]:
        value = facet["value"]
        if facet["kind"] == "genre":
            aliases = GENRES.get(facet["concept"], (facet["concept"],))
            label = next((g for g in genres if _words(g) in aliases), None)
            if label:
                matched.append({"kind": "genre", "value": value,
                                "origin": "genre_metadata", "match": "exact", "phrase": label})
                continue
            child = next((g for g in genres
                          if GENRE_PARENT.get(_words(g)) == facet["concept"]), None)
            if child:
                matched.append({"kind": "genre", "value": value, "origin": "genre_metadata",
                                "match": "subgenre", "phrase": child})
                continue
            parent = GENRE_PARENT.get(facet["concept"])
            broad = next((g for g in genres
                          if (parent and _words(g) == parent)
                          or facet["concept"] in GENRE_UMBRELLA.get(_words(g), set())), None)
            if broad:
                supporting.append({"kind": "genre_family", "value": value,
                                   "origin": "genre_metadata", "phrase": broad})
        missing.append({"kind": facet["kind"], "value": value})
    era = plan["era"]
    if era:
        value = str(era["from"]) if era["from"] == era["to"] else (
            f"{era['from']}–{era['to']}"
        )
        if type(year) is int and era["from"] <= year <= era["to"]:
            matched.append({"kind": "era", "value": value, "origin": "release_year",
                            "match": "exact", "phrase": str(year)})
        else:
            missing.append({"kind": "era", "value": value})
    if plan["artist"]:
        if related:
            matched.append({"kind": "relation", "value": plan["artist"],
                            "origin": "native_relation", "match": "exact",
                            "phrase": "Provider similar artist"})
        else:
            missing.append({"kind": "relation", "value": plan["artist"]})
    return {"matched": matched, "missing": missing, "supporting": supporting}
