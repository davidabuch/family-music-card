"""Search relevance for the standalone PWA; never changes playback identity."""
from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from collections import Counter, OrderedDict
from collections.abc import Callable
from concurrent.futures import Future
from difflib import SequenceMatcher
from typing import Any

KINDS = ("artists", "albums", "tracks", "playlists", "radio")


MEDIA_TYPES = {"artist": "artists", "album": "albums", "song": "tracks",
               "track": "tracks", "playlist": "playlists"}


def media_query(query: str) -> tuple[str, str]:
    """Recognize explicit media intent without rewriting ordinary title phrases."""
    match = re.fullmatch(r"(artist|album|song|track|playlist)\s*:\s*(.+)",
                         query.strip(), re.I)
    if not match:
        match = re.fullmatch(
            r"(?:find|show|recommend)(?: me)?(?: the)? (artist|album|song|track|playlist) (.+)",
            query.strip(), re.I,
        )
    if match:
        return MEDIA_TYPES[match[1].lower()], match[2].strip()
    # A bare playlist prefix or multiword title followed by "playlist" is
    # conventional explicit media intent. Do not parse ordinary song titles
    # such as "Song 2", or the literal name "The Playlist".
    match = re.fullmatch(r"playlist\s+(.+)", query.strip(), re.I)
    if not match:
        match = re.fullmatch(r"(\S+(?:\s+\S+)+)\s+playlist", query.strip(), re.I)
    if match:
        return "playlists", match[1].strip()
    return "", query


def canonical(value: Any) -> str:
    """Compare aliases without rewriting the original provider query."""
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"['’]", "", text)
    text = re.sub(r"[^\w]+", " ", text).strip()
    return re.sub(r"^the\s+", "", text)


_ROMAN_SUFFIXES = {
    roman: str(number) for number, roman in enumerate(
        ("ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi",
         "xii", "xiii", "xiv", "xv", "xvi", "xvii", "xviii", "xix", "xx"), 2
    )
}


def _without_connector(value: str) -> str:
    words = value.split()
    return " ".join(word for i, word in enumerate(words)
                    if word != "and" or i in (0, len(words) - 1))


def _numeral_equivalent(left: str, right: str) -> bool:
    # Only compare a terminal Roman numeral to an actual decimal suffix.
    # Never globally rewrite I, X, mix, artist identity or playback metadata.
    a, b = left.split(), right.split()
    return (len(a) >= 2 and len(b) >= 2 and a[:-1] == b[:-1]
            and (_ROMAN_SUFFIXES.get(a[-1]) == b[-1]
                 or _ROMAN_SUFFIXES.get(b[-1]) == a[-1]))


def _exact_score(query: str, value: Any) -> int:
    name = canonical(value)
    if not name or not query:
        return 0
    if name == query:
        return 100
    if name.replace(" ", "") == query.replace(" ", ""):
        return 98
    a, b = _without_connector(query), _without_connector(name)
    if len(a.split()) >= 2 and a == b:
        return 98
    if _numeral_equivalent(query, name):
        return 98
    return 0


def match_score(query: str, value: Any) -> int:
    """Exact/alias matches precede token and conservative approximate matches."""
    name = canonical(value)
    if not name or not query:
        return 0
    if exact := _exact_score(query, value):
        return exact
    if set(query.split()) <= set(name.split()):
        return 75
    if len(query) >= 5 and SequenceMatcher(None, query, name).ratio() >= 0.85:
        return 60
    return 0


def _combined_exact(query: str, title: Any, artist: Any) -> bool:
    """Compare complete artist and title phrases in either order, with aliases."""
    words = query.split()
    for split in range(1, len(words)):
        first = canonical(" ".join(words[:split]))
        second = canonical(" ".join(words[split:]))
        if ((_exact_score(first, artist) and _exact_score(second, title))
                or (_exact_score(first, title) and _exact_score(second, artist))):
            return True
    return False


def item_score(query: str, item: dict[str, Any], artist_intent: bool) -> int:
    title = item.get("name")
    artists = [a.get("name") for a in item.get("artists", []) if isinstance(a, dict)]
    title_score = match_score(query, title)
    artist_score = max((match_score(query, artist) for artist in artists), default=0)
    for artist in artists:
        combined = set(canonical(title).split()) | set(canonical(artist).split())
        terms = set(query.split())
        if title_score < 98 and artist_score < 98 and (
            (terms and terms == combined) or _combined_exact(query, title, artist)
        ):
            return 120
        if terms <= combined and title_score < 75 and artist_score < 75:
            title_score = max(title_score, 80)
    if artist_intent and artist_score >= 98:
        return 110
    return max(title_score, artist_score)


def _unique(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Never merge distinct provider or edition URIs based on text alone.
    seen: set[str] = set()
    result = []
    for item in items:
        uri = item.get("uri")
        if not isinstance(uri, str) or not uri or uri in seen:
            continue
        seen.add(uri)
        result.append(item)
    return result


def _recording_key(item: dict[str, Any], kind: str) -> tuple[Any, ...] | None:
    """Identity requires a single authoritative ID and compatible edition metadata."""
    id_type = "isrc" if kind == "tracks" else "barcode"
    ids = {pair[1].upper() for pair in item.get("external_ids", [])
           if isinstance(pair, (list, tuple)) and len(pair) == 2
           and pair[0] == id_type and isinstance(pair[1], str) and pair[1]}
    title = _credit_name(item.get("name"))
    artists = tuple(sorted({_credit_name(a.get("name")) for a in item.get("artists", [])
                            if isinstance(a, dict) and a.get("name")}))
    if len(ids) != 1 or not title or not artists or "version" not in item:
        return None
    identity = next(iter(ids))
    if kind == "tracks":
        duration = item.get("duration")
        if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3}[0-9]{7}", identity):
            return None
        if isinstance(duration, bool) or not isinstance(duration, (int, float)):
            return None
        if duration <= 0:
            return None
    elif not re.fullmatch(r"[0-9]{8,14}", identity):
        return None
    return identity, title, artists, _credit_name(item["version"])


def _consolidate(items: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    """Keep all exact playback URIs; never deduplicate solely by title or duration."""
    if kind not in ("tracks", "albums"):
        return items
    # Apple Music omits contentRating for some recordings. Unknown is not
    # proof of clean or explicit. Permit unknown + false only for an otherwise
    # strong identity with no known explicit copy in the candidate set.
    explicit_keys = {
        key for item in items if item.get("explicit") is True
        if (key := _recording_key(item, kind)) is not None
    }
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    output: list[dict[str, Any]] = []
    for item in items:
        key = _recording_key(item, kind)
        if key is None:
            output.append(item)
            continue
        rating = item.get("explicit")
        # Never infer a rating for a source or merge a known rating conflict.
        if rating is None and key not in explicit_keys:
            rating = False
        candidates = groups.setdefault((*key, rating), [])
        match = None
        for candidate in candidates:
            sources = candidate.get("search_sources", [candidate])
            if kind == "albums" or all(
                abs(source["duration"] - item["duration"]) <= 2 for source in sources
            ):
                match = candidate
                break
        if match is None:
            copy = dict(item)
            output.append(copy)
            candidates.append(copy)
        else:
            if "search_sources" not in match:
                match["search_sources"] = [dict(match)]
            match["search_sources"].append(dict(item))
    # Prefer a source with stronger reported availability within a verified
    # recording group only. Do not hide or mutate the other source URIs.
    quality = {"reported_available": 2, "unknown": 1, "reported_unavailable": 0}
    for index, item in enumerate(output):
        sources = item.get("search_sources")
        if not sources:
            continue
        best = max(sources, key=lambda source: quality.get(
            source.get("search_availability", "unknown"), 1
        ))
        output[index] = {**best, "search_sources": sources}
    return output


def _credit_name(value: Any) -> str:
    """Keep articles here: two artists with similar names need distinct evidence."""
    return unicodedata.normalize("NFKC", str(value or "")).casefold().strip()


def _identity(uri: Any) -> tuple[str, str] | None:
    if not isinstance(uri, str) or "://" not in uri:
        return None
    provider, path = uri.split("://", 1)
    if not path.startswith("artist/"):
        return None
    return provider.split("--", 1)[0], path


def is_name_only_apple_artist(item: dict[str, Any]) -> bool:
    """MA can construct an Apple artist mapping from a credit name, not an ID."""
    identity = _identity(item.get("uri"))
    return bool(identity and identity[0] == "apple_music"
                and not identity[1][7:].isdecimal()
                and _credit_name(identity[1][7:]) == _credit_name(item.get("name")))


def _catalog_domain(item: dict[str, Any]) -> str:
    """Independent service evidence comes from actual native result URIs."""
    uri = item.get("uri")
    if not isinstance(uri, str) or "://" not in uri:
        return ""
    domain = uri.split("://", 1)[0].split("--", 1)[0]
    if domain not in ("apple_music", "spotify"):
        return ""
    if item.get("search_availability") == "reported_unavailable":
        return ""
    return domain


def _title_credit_key(item: dict[str, Any]) -> tuple[str, ...]:
    return tuple(sorted({_credit_name(a.get("name")) for a in item.get("artists", [])
                         if isinstance(a, dict) and a.get("name")}))


def _corroborated_title(query: str, unique: dict[str, Any]) -> tuple[str, tuple[str, ...]] | None:
    """Resolve a weak artist/title collision using independent native catalogs.

    Group only for ranking, never identity or playback consolidation. Require
    exact titles, distinct credited names and two service domains. Repeated
    editions on one service alone do not constitute corroboration.
    """
    groups: dict[tuple[str, tuple[str, ...]], list[dict[str, Any]]] = {}
    for kind in ("tracks", "albums"):
        for item in unique[kind]:
            if _exact_score(query, item.get("name")) < 98:
                continue
            credits = _title_credit_key(item)
            if not credits or any(canonical(credit) == query for credit in credits):
                continue
            if _catalog_domain(item):
                groups.setdefault((kind, credits), []).append(item)
    best = None
    best_score = (1, 0)
    for group, items in groups.items():
        domains = {_catalog_domain(item) for item in items}
        # Counts are bounded ranking hints, not popularity or recording identity.
        score = (len(domains), min(len(items), 6))
        if score[0] >= 2 and score > best_score:
            best, best_score = group, score
    return best


def _credit_strength(artist: dict[str, Any], credit: dict[str, Any]) -> int:
    identity = _identity(artist.get("uri"))
    credited = _identity(credit.get("uri"))
    if identity and credited and identity == credited:
        return 1 if is_name_only_apple_artist(credit) else 3
    if _credit_name(artist.get("name")) != _credit_name(credit.get("name")):
        return 0
    # A name-only credit (MA Apple Music may return one) is weaker than an ID.
    # Contradictory native IDs from the same provider are not evidence.
    if identity and credited and identity[0] == credited[0]:
        if credited[1][7:].casefold() != _credit_name(credit.get("name")):
            return 0
    return 1


def _artist_support(artist: dict[str, Any], results: dict[str, Any]) -> tuple[int, int]:
    direct: set[str] = set()
    names: set[str] = set()
    for kind in ("albums", "tracks"):
        for item in results[kind]:
            strength = max((_credit_strength(artist, credit)
                            for credit in item.get("artists", [])
                            if isinstance(credit, dict)), default=0)
            title = canonical(item.get("name"))
            if strength == 3:
                direct.add(title)
            if strength:
                names.add(title)
    return len(direct), len(names)


def _one_edit(left: str, right: str) -> bool:
    """One insertion, deletion, substitution or adjacent transposition."""
    if left == right or abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        diffs = [i for i, (a, b) in enumerate(zip(left, right, strict=True)) if a != b]
        return len(diffs) == 1 or (
            len(diffs) == 2 and diffs[1] == diffs[0] + 1
            and left[diffs[0]] == right[diffs[1]]
            and left[diffs[1]] == right[diffs[0]]
        )
    if len(left) > len(right):
        left, right = right, left
    i = next((i for i, ch in enumerate(left) if ch != right[i]), len(left))
    return left[i:] == right[i + 1:]


def _one_token_edit(query: str, target: str) -> bool:
    """Correct one token only; all other words must agree, including repeats."""
    if len(query) < 5 or len(query.split()) != len(target.split()):
        return False
    a, b = Counter(query.split()), Counter(target.split())
    removed = list((a - b).elements())
    added = list((b - a).elements())
    return (len(removed) == len(added) == 1
            and min(len(removed[0]), len(added[0])) >= 3
            and _one_edit(removed[0], added[0]))


def _artist_catalog_evidence(artists: list[dict[str, Any]],
                             unique: dict[str, Any]) -> tuple[int, set[str]]:
    """Count distinct credited titles and independent native service evidence."""
    titles: set[str] = set()
    domains: set[str] = set()
    for kind in ("albums", "tracks"):
        for item in unique[kind]:
            if any(_credit_strength(artist, credit)
                   for artist in artists for credit in item.get("artists", [])
                   if isinstance(credit, dict)):
                if item.get("search_availability") == "reported_unavailable":
                    continue
                title = canonical(item.get("name"))
                if title:
                    titles.add(title)
                    if domain := _catalog_domain(item):
                        domains.add(domain)
    return len(titles), domains


def _saved_artist(artist: dict[str, Any]) -> bool:
    return str(artist.get("uri", "")).startswith("library://") or artist.get("favorite") is True


def _playlist_choice(query: str, unique: dict[str, Any],
                     literal_artists: list[dict[str, Any]]) -> bool:
    """Prefer a corroborated curator-labeled playlist over a weaker artist claim."""
    if not literal_artists or any(_saved_artist(a) for a in literal_artists):
        return False
    _, artist_domains = _artist_catalog_evidence(literal_artists, unique)
    if len(artist_domains) >= 2:
        return False
    playlists = [p for p in unique["playlists"]
                 if _exact_score(query, p.get("name")) >= 98 and _catalog_domain(p)]
    return (len({_catalog_domain(p) for p in playlists}) >= 2
            and any(p.get("search_curator_label") is True for p in playlists))


def _strong_artist_alternative(query: str, unique: dict[str, Any],
                               literal: list[dict[str, Any]]) -> str | None:
    """Offer a one-edit alternative only when two catalogs corroborate it."""
    if not literal or any(_saved_artist(a) for a in literal):
        return None
    if _artist_catalog_evidence(literal, unique)[0]:
        return None
    groups: dict[str, list[dict[str, Any]]] = {}
    for artist in unique["artists"]:
        key = canonical(artist.get("name"))
        short_edit = (3 <= len(query) <= 4 and " " not in query
                      and " " not in key and _one_edit(query, key))
        if _one_token_edit(query, key) or short_edit:
            groups.setdefault(key, []).append(artist)
    choices = []
    for artists in groups.values():
        if len({_catalog_domain(a) for a in artists} - {""}) < 2:
            continue
        count, domains = _artist_catalog_evidence(artists, unique)
        if count >= 6 and len(domains) >= 2:
            choices.append((count, str(artists[0]["name"])))
    choices.sort(reverse=True)
    if choices and (len(choices) == 1 or choices[0][0] >= choices[1][0] + 3):
        return choices[0][1]
    return None


def _correction(query: str, unique: dict[str, Any],
                support: dict[str, tuple[int, int]],
                top: dict[str, Any] | None) -> tuple[str, str] | None:
    """Suggest only candidate-backed corrections, never invent provider queries."""
    if top and top["kind"] != "playlists":
        return None
    # Combined artist + title candidates require both actual fields and a
    # one-edit match of the entire token multiset. Distinct versions are not
    # treated as distinct spelling choices.
    combined: dict[str, str] = {}
    if not top:
        for kind in ("tracks", "albums"):
            for item in unique[kind]:
                title = item.get("name")
                if not isinstance(title, str) or not title.strip():
                    continue
                for credit in item.get("artists", []):
                    if not isinstance(credit, dict) or not credit.get("name"):
                        continue
                    artist = str(credit["name"])
                    display = f"{artist} {title}"
                    key = " ".join(sorted((canonical(artist) + " " + canonical(title)).split()))
                    if _one_token_edit(query, key):
                        combined.setdefault(key, display)
        if len(combined) == 1:
            return next(iter(combined.values())), "artist_title"
        if combined:
            return None
    # Namesakes and duplicate providers must not count as separate spelling
    # candidates. Corroborate an artist using distinct credited songs/albums.
    artists: dict[str, tuple[tuple[int, int], str]] = {}
    for artist in unique["artists"]:
        key = canonical(artist.get("name"))
        if not _one_token_edit(query, key):
            continue
        direct, named = support[artist["uri"]]
        if named < 2:
            continue
        score = (named, direct)
        if key not in artists or score > artists[key][0]:
            artists[key] = (score, str(artist["name"]))
    choices = sorted(artists.values(), key=lambda value: value[0], reverse=True)
    if choices and (len(choices) == 1 or choices[0][0][0] >= choices[1][0][0] + 2):
        return choices[0][1], "artist"
    return None


def rank(query: str, results: dict[str, Any], limit: int,
         *, allow_correction: bool = True) -> dict[str, Any]:
    intended_kind, term = media_query(query)
    key = canonical(term)
    unique = {kind: _unique(results.get(kind, [])) for kind in KINDS}
    # Apple name-only credit stubs are not browseable artist catalog identities.
    # Keep nested credit names for relevance, not as selectable seed results.
    unique["artists"] = [i for i in unique["artists"] if not is_name_only_apple_artist(i)]
    # An exact name alone is insufficient: different artists can share it.
    support = {i["uri"]: _artist_support(i, unique) for i in unique["artists"]}
    candidates = sorted(unique["artists"], key=lambda i: (
        -match_score(key, i.get("name")),
        -support[i["uri"]][1], -support[i["uri"]][0],
    ))
    artist = candidates[0] if candidates else None
    artist_intent = bool(artist and match_score(key, artist.get("name")) >= 98)
    literal_artists = [i for i in candidates if _exact_score(key, i.get("name")) >= 98]
    collision = None
    if (not intended_kind and artist_intent and artist is not None
            and support[artist["uri"]][1] <= 1):
        collision = _corroborated_title(key, unique)
        if collision:
            artist_intent = False
    playlist_intent = (not intended_kind and artist_intent
                       and _playlist_choice(key, unique, literal_artists))
    if intended_kind and intended_kind != "artists" or playlist_intent:
        artist_intent = False
    ordered = {}
    for kind, items in unique.items():
        if kind == "artists":
            ordered[kind] = candidates[:limit]
            continue
        if collision and kind == collision[0]:
            # Preserve provider order within a corroborated group. Never use
            # the names alone to merge different editions or native URIs.
            ranked = sorted(items, key=lambda item: (
                -int(_exact_score(key, item.get("name")) >= 98
                     and _title_credit_key(item) == collision[1]),
                -item_score(key, item, artist_intent),
            ))
        elif kind == "playlists":
            ranked = sorted(items, key=lambda item: (
                -item_score(key, item, False),
                -int(item.get("search_curator_label") is True),
            ))
        else:
            ranked = sorted(items, key=lambda item: -item_score(key, item, artist_intent))
        ordered[kind] = _consolidate(ranked, kind)[:limit]
        if kind in ("tracks", "albums"):
            ordered[kind] = [
                {**item, "search_relevance": item_score(key, item, artist_intent)}
                for item in ordered[kind]
            ]
    top = None
    if intended_kind:
        items = ordered[intended_kind]
        if items and item_score(key, items[0], artist_intent) >= 98:
            top = {"kind": intended_kind, "item": items[0]}
        return {**{kind: ordered[kind] if kind == intended_kind else [] for kind in KINDS},
                "top_result": top, "media_intent": intended_kind}
    if playlist_intent and ordered["playlists"]:
        top = {"kind": "playlists", "item": ordered["playlists"][0]}
    elif artist_intent:
        top = {"kind": "artists", "item": artist}
    elif collision and ordered[collision[0]]:
        top = {"kind": collision[0], "item": ordered[collision[0]][0]}
    else:
        best = 97
        for kind in ("tracks", "albums", "artists", "playlists"):
            if not ordered[kind]:
                continue
            item = ordered[kind][0]
            score = item_score(key, item, False)
            if score > best:
                top = {"kind": kind, "item": item}
                best = score
    result = {**ordered, "top_result": top}
    alternative = (_strong_artist_alternative(key, unique, literal_artists)
                   if allow_correction and top and top["kind"] == "artists" else None)
    if alternative:
        # Very short queries remain literal. A clear longer spelling may
        # rank first, but retain the exact typed-name artist choices.
        if len(key) >= 5 and not _corroborated_title(key, unique):
            corrected_result = rank(alternative, results, limit, allow_correction=False)
            if (corrected_result["top_result"]
                    and corrected_result["top_result"]["kind"] == "artists"):
                preferred = corrected_result["artists"]
                exact = [i for i in ordered["artists"] if i in literal_artists]
                corrected_result["artists"] = _unique(preferred[:1] + exact + preferred[1:])[:limit]
                corrected_result["playlists"] = ordered["playlists"]
                corrected_result["suggested_query"] = alternative
                corrected_result["correction_reason"] = "artist_collision"
                return corrected_result
        result["suggested_query"] = alternative
        result["correction_reason"] = "artist_alternative"
        return result
    if allow_correction and not playlist_intent and (
        suggestion := _correction(key, unique, support, top)
    ):
        corrected, reason = suggestion
        reranked = rank(corrected, results, limit, allow_correction=False)
        corrected_top = reranked["top_result"]
        if corrected_top and corrected_top["kind"] in ("artists", "tracks", "albums"):
            # Preserve the original typed query and existing candidate identities;
            # the user can explicitly submit the proposed spelling for more results.
            result = reranked
            result["playlists"] = ordered["playlists"]
            result["suggested_query"] = corrected
            result["correction_reason"] = reason
    return result


def variant(query: str) -> str | None:
    """At most one additional request, only after a weak initial result."""
    if re.match(r"^[a-z][a-z0-9+._-]*://|^(?:spotify|apple_music)(?:--[a-z0-9_-]+)?:",
                query, re.I):
        return None
    if re.match(r"^the\s+", query, re.IGNORECASE):
        return re.sub(r"^the\s+", "", query, flags=re.IGNORECASE)
    normalized = canonical(query)
    if normalized and normalized != query.casefold():
        return normalized
    if 1 <= len(query.split()) <= 3:
        return "The " + query
    return None


def enhanced_search(
    query: str,
    retrieve: Callable[[str], dict[str, Any]],
    limit: int,
    recoverable_errors: tuple[type[Exception], ...],
) -> dict[str, Any]:
    """Retain the original provider scope; return partial results on fallback errors."""
    query = query.strip()
    if not query or len(query) > 160:
        raise ValueError("Search must contain 1–160 characters")
    _, term = media_query(query)
    original = retrieve(term)
    result = rank(query, original, limit)
    # Do not let an unrelated exact-name hit prevent article-variant recovery.
    top = result["top_result"]
    weak_artist = (top and top["kind"] == "artists"
                   and len(original.get("artists", [])) > 1
                   and not any(_artist_support(
                       top["item"], {kind: original.get(kind, []) for kind in KINDS}
                   )))
    alternate = variant(term) if top is None or weak_artist else None
    status = "results"
    if alternate and alternate.casefold() != term.casefold():
        try:
            extra = retrieve(alternate)
        except recoverable_errors:
            status = "partial"
        else:
            combined = {kind: original.get(kind, []) + extra.get(kind, []) for kind in KINDS}
            result = rank(query, combined, limit)
    result["search_meta"] = {"engine": "2", "status": status}
    return result


class SearchCache:
    """Process-local, bounded TTL cache; never persist household query history."""

    def __init__(self, ttl: float = 30, max_entries: int = 64,
                 max_bytes: int = 8 * 1024 * 1024,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl = ttl
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self.clock = clock
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[Any, ...], tuple[float, bytes]] = OrderedDict()
        self._pending: dict[tuple[Any, ...], Future[tuple[float, bytes]]] = {}

    def _response(self, entry: tuple[float, bytes], started: float,
                  cache_status: str) -> dict[str, Any]:
        stored, payload = entry
        data = json.loads(payload)
        data.setdefault("search_meta", {}).update({
            "cache": cache_status,
            "cache_age_ms": round(max(0, self.clock() - stored) * 1000),
            "request_ms": round(max(0, self.clock() - started) * 1000),
        })
        return data

    def get_or_load(self, key: tuple[Any, ...],
                    load: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        started = self.clock()
        with self._lock:
            for expired in [k for k, v in self._entries.items() if started - v[0] >= self.ttl]:
                del self._entries[expired]
            entry = self._entries.get(key)
            if entry is not None:
                self._entries.move_to_end(key)
            pending = self._pending.get(key)
            leader = entry is None and pending is None
            if leader:
                pending = Future()
                self._pending[key] = pending
        if entry is not None:
            return self._response(entry, started, "hit")
        assert pending is not None
        if not leader:
            return self._response(pending.result(timeout=26), started, "coalesced")
        try:
            result = load()
            result.setdefault("search_meta", {})["origin_ms"] = round(
                max(0, self.clock() - started) * 1000
            )
            payload = json.dumps(result, separators=(",", ":"), ensure_ascii=False).encode()
            entry = (self.clock(), payload)
            # MA can omit a failing provider without exposing its status. Keep
            # the lifetime short and never persist empty or explicitly partial results.
            cacheable = (result["search_meta"].get("status") == "results"
                         and any(result.get(kind) for kind in KINDS)
                         and len(payload) <= self.max_bytes)
            with self._lock:
                if cacheable:
                    while self._entries and (
                        len(self._entries) >= self.max_entries
                        or sum(len(v[1]) for v in self._entries.values()) + len(payload)
                        > self.max_bytes
                    ):
                        self._entries.popitem(last=False)
                    if self.max_entries > 0:
                        self._entries[key] = entry
                pending.set_result(entry)
                self._pending.pop(key, None)
            return self._response(entry, started, "miss")
        except BaseException as error:
            with self._lock:
                if not pending.done():
                    pending.set_exception(error)
                self._pending.pop(key, None)
            raise
