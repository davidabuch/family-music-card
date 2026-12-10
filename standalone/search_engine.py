"""Search relevance for the standalone PWA; never changes playback identity."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from difflib import SequenceMatcher
from typing import Any

KINDS = ("artists", "albums", "tracks", "playlists", "radio")


def canonical(value: Any) -> str:
    """Compare aliases without rewriting the original provider query."""
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"['’]", "", text)
    text = re.sub(r"[^\w]+", " ", text).strip()
    return re.sub(r"^the\s+", "", text)


def match_score(query: str, value: Any) -> int:
    """Exact/compact matches precede token and conservative approximate matches."""
    name = canonical(value)
    if not name or not query:
        return 0
    if name == query:
        return 100
    if name.replace(" ", "") == query.replace(" ", ""):
        return 98
    if set(query.split()) <= set(name.split()):
        return 75
    if len(query) >= 5 and SequenceMatcher(None, query, name).ratio() >= 0.85:
        return 60
    return 0


def item_score(query: str, item: dict[str, Any], artist_intent: bool) -> int:
    title = item.get("name")
    artists = [a.get("name") for a in item.get("artists", []) if isinstance(a, dict)]
    title_score = match_score(query, title)
    artist_score = max((match_score(query, artist) for artist in artists), default=0)
    for artist in artists:
        combined = set(canonical(title).split()) | set(canonical(artist).split())
        terms = set(query.split())
        if terms and terms == combined and title_score < 98 and artist_score < 98:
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


def rank(query: str, results: dict[str, Any], limit: int) -> dict[str, Any]:
    key = canonical(query)
    unique = {kind: _unique(results.get(kind, [])) for kind in KINDS}
    artist_intent = any(match_score(key, i.get("name")) >= 98 for i in unique["artists"])
    ordered = {}
    for kind, items in unique.items():
        ordered[kind] = sorted(
            items, key=lambda item: -item_score(key, item, artist_intent)
        )[:limit]
    top = None
    if artist_intent:
        top = {"kind": "artists", "item": ordered["artists"][0]}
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
    return {**ordered, "top_result": top}


def variant(query: str) -> str | None:
    """At most one additional request, only after a weak initial result."""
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
    original = retrieve(query)
    result = rank(query, original, limit)
    alternate = variant(query) if result["top_result"] is None else None
    status = "complete"
    if alternate and alternate.casefold() != query.casefold():
        try:
            extra = retrieve(alternate)
        except recoverable_errors:
            status = "partial"
        else:
            combined = {kind: original.get(kind, []) + extra.get(kind, []) for kind in KINDS}
            result = rank(query, combined, limit)
    result["search_meta"] = {"engine": "2", "status": status}
    return result
