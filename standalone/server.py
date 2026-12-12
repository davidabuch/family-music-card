"""Standalone Family Music local web/PWA server.

This service talks directly to Music Assistant's authenticated HTTP API.
It does not require Home Assistant credentials or a Home Assistant session.
"""

from __future__ import annotations

import html
import json
import logging
import mimetypes
import os
import re
import secrets
import signal
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import zip_longest
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

try:
    from standalone.context_search import (
        genre_affinity,
        genre_metadata_plan,
        interpret_context,
        interpret_plan,
        plan_album_evidence,
        plan_album_rank,
        rank_context,
        seasonal_context,
        select_context_categories,
    )
    from standalone.search_engine import (
        SearchCache,
        canonical,
        enhanced_search,
        is_name_only_apple_artist,
        media_query,
        rank,
    )
    from standalone.temporary_groups import Observation, TemporaryGroups
except ModuleNotFoundError:  # Direct execution inside the standalone App image.
    from context_search import (
        genre_affinity,
        genre_metadata_plan,
        interpret_context,
        interpret_plan,
        plan_album_evidence,
        plan_album_rank,
        rank_context,
        seasonal_context,
        select_context_categories,
    )
    from search_engine import (
        SearchCache,
        canonical,
        enhanced_search,
        is_name_only_apple_artist,
        media_query,
        rank,
    )
    from temporary_groups import Observation, TemporaryGroups

ROOT = Path(__file__).resolve().parent
WEB_ROOT = ROOT / "web"

MA_URL = os.environ.get("MA_URL", "http://127.0.0.1:8095").rstrip("/")
MA_TOKEN = os.environ.get("MA_TOKEN", "")
PORT = int(os.environ.get("PORT", "8099"))
MAX_JSON_BODY_BYTES = 64 * 1024
MAX_MA_RESPONSE_BYTES = 8 * 1024 * 1024
REQUEST_TIMEOUT_SECONDS = 15
MAX_CONCURRENT_REQUESTS = 6
API_REQUEST_SLOTS = threading.BoundedSemaphore(MAX_CONCURRENT_REQUESTS)
SEARCH_REQUEST_SLOTS = threading.BoundedSemaphore(2)
PROGRESSIVE_SEARCH_SLOT = threading.BoundedSemaphore(1)
SEARCH_CACHE = SearchCache()
ARTWORK_CACHE_TTL = 3600
ARTWORK_CACHE_MAX_BYTES = 24 * 1024 * 1024
ARTWORK_CACHE: dict[str, tuple[float, str, bytes]] = {}
ARTWORK_CACHE_LOCK = threading.Lock()


PLAYER_ALLOWLIST = {
    item.strip()
    for item in os.environ.get("FAMILY_MUSIC_PLAYER_IDS", "").split(",")
    if item.strip()
}


NATIVE_SONOS_SESSIONS: set[str] = set()
GROUP_LOCK = threading.RLock()
TEMPORARY_GROUPS = TemporaryGroups()
APP_VERSION = "0.2.113"
REQUEST_CONTEXT = threading.local()
_LOGGER = logging.getLogger("family_music.standalone")


def diagnostic(phase: str, **detail: Any) -> None:
    """Bounded structured origin evidence; never include URLs, tokens or media."""
    detail.setdefault("request_id", getattr(REQUEST_CONTEXT, "request_id", ""))
    allowed = {key: str(value).replace("\n", " ")[:180] for key, value in detail.items()
               if key in {"request_id", "selected", "target", "action", "error_type", "members"}}
    try:
        _LOGGER.warning("Family Music %s %s", phase, json.dumps(allowed, separators=(",", ":")))
    except Exception:
        # Response correlation headers and the bounded browser trace remain available.
        pass


class MAError(RuntimeError):
    """Raised when Music Assistant rejects a command."""


class AuthorizationError(ValueError):
    """Raised when a caller targets a destination outside Family Music scope."""


class MAClient:
    """Minimal synchronous Music Assistant HTTP API client."""

    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token

    def command(self, command: str, **args: Any) -> Any:
        if not self.token:
            raise MAError("Music Assistant token is not configured")
        payload = json.dumps(
            {
                "message_id": secrets.token_hex(8),
                "command": command,
                "args": args,
            }
        ).encode()
        request = urllib.request.Request(
            f"{self.base_url}/api",
            data=payload,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=12) as response:
                raw = response.read(MAX_MA_RESPONSE_BYTES + 1)
                if len(raw) > MAX_MA_RESPONSE_BYTES:
                    raise MAError("Music Assistant response exceeded safety limit")
        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", "replace")
            raise MAError(f"Music Assistant HTTP {err.code}: {detail}") from err
        except urllib.error.URLError as err:
            raise MAError(f"Unable to reach Music Assistant: {err.reason}") from err

        data = json.loads(raw or b"{}")
        if isinstance(data, dict) and data.get("error"):
            error = data["error"]
            if isinstance(error, dict):
                message = error.get("message") or error.get("details") or str(error)
            else:
                message = str(error)
            raise MAError(message)
        if isinstance(data, dict) and "result" in data:
            return data["result"]
        return data


client = MAClient(MA_URL, MA_TOKEN)


def _json_bytes(value: Any) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _item_image(item: dict[str, Any]) -> str | dict[str, str] | None:
    image = item.get("image")
    if isinstance(image, str):
        return image
    metadata = item.get("metadata")
    if isinstance(metadata, dict):
        images = metadata.get("images")
        if isinstance(images, list):
            for entry in images:
                if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                    # Keep MA's proxy identifier: the browser can fetch artwork
                    # through our authenticated MA proxy instead of relying on
                    # the original provider CDN being reachable on the device.
                    proxy_id = entry.get("proxy_id")
                    if isinstance(proxy_id, str) and len(proxy_id) == 64 and all(
                        character in "0123456789abcdefABCDEF" for character in proxy_id
                    ):
                        return {"path": entry["path"], "proxy_id": proxy_id}
                    return entry["path"]
    return None


def normalize_item(item: Any) -> dict[str, Any]:
    if not isinstance(item, dict):
        return {}
    result = {
        "uri": item.get("uri"),
        "name": item.get("name") or item.get("title"),
        "media_type": item.get("media_type") or item.get("type"),
        "image": _item_image(item),
        "favorite": bool(item.get("favorite", False)),
        "duration": item.get("duration"),
    }
    mappings = item.get("provider_mappings") or []
    providers = sorted({
        str(mapping.get("provider_instance") or mapping.get("provider_domain") or "")
        .split("--")[0]
        for mapping in mappings
        if isinstance(mapping, dict)
    })
    if providers:
        result["providers"] = providers
    instances = sorted({str(m.get("provider_instance")) for m in mappings
                        if isinstance(m, dict) and m.get("provider_instance")})
    if instances:
        result["provider_instances"] = instances
    artists = item.get("artists")
    if isinstance(artists, list):
        result["artists"] = [
            {"name": artist.get("name"), "uri": artist.get("uri")}
            for artist in artists
            if isinstance(artist, dict)
        ]
    album = item.get("album")
    if isinstance(album, dict):
        result["album"] = {"name": album.get("name"), "uri": album.get("uri")}
    return {key: value for key, value in result.items() if value is not None}


def get_players() -> list[dict[str, Any]]:
    raw = client.command("players/all")
    players = [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
    if PLAYER_ALLOWLIST:
        players = [item for item in players if item.get("player_id") in PLAYER_ALLOWLIST]
    players.sort(key=lambda item: str(item.get("name") or item.get("display_name") or ""))
    return players


def _allowed_destination_ids(players: list[dict[str, Any]] | None = None) -> set[str] | None:
    """Return all queue/player IDs Family Music is permitted to address."""
    if not PLAYER_ALLOWLIST:
        return None
    scoped_players = get_players() if players is None else players
    allowed = set(PLAYER_ALLOWLIST)
    for player in scoped_players:
        for key in ("player_id", "active_source", "synced_to"):
            value = player.get(key)
            if isinstance(value, str) and value:
                allowed.add(value)
    return allowed


def _require_allowed_destination(
    destination_id: str, players: list[dict[str, Any]] | None = None
) -> None:
    allowed = _allowed_destination_ids(players)
    if allowed is not None and destination_id not in allowed:
        raise AuthorizationError("Destination is outside the configured Family Music scope")


def get_queues(players: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    raw = client.command("player_queues/all")
    queues = [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
    allowed = _allowed_destination_ids(players)
    if allowed is not None:
        queues = [queue for queue in queues if queue.get("queue_id") in allowed]
    return queues


def _sonos_group_context(
    player_id: str, players: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Resolve authoritative native-Sonos membership for one physical player."""
    players = get_players() if players is None else players
    by_id = {
        str(player.get("player_id")): player
        for player in players
        if isinstance(player.get("player_id"), str)
    }
    selected = by_id.get(player_id)
    if not selected:
        raise ValueError("Selected player not found")
    if selected.get("provider") != "sonos" or selected.get("type") == "group":
        raise ValueError("Dynamic grouping is available only for physical Sonos speakers")

    leader_id = str(selected.get("synced_to") or player_id)
    leader = by_id.get(leader_id)
    if not leader or leader.get("provider") != "sonos":
        raise ValueError("Sonos group coordinator is unavailable")

    member_ids = {leader_id}
    for key in ("group_members", "group_childs"):
        values = leader.get(key)
        if isinstance(values, list):
            member_ids.update(str(value) for value in values if isinstance(value, str))

    can_group_with = {
        str(value)
        for value in (leader.get("can_group_with") or [])
        if isinstance(value, str)
    }
    physical = [
        player
        for player in players
        if player.get("provider") == "sonos"
        and player.get("type") != "group"
        and isinstance(player.get("player_id"), str)
    ]
    return {
        "leader_id": leader_id,
        "leader": leader,
        "selected": selected,
        "member_ids": member_ids,
        "can_group_with": can_group_with,
        "players": physical,
        "by_id": by_id,
    }


def change_sonos_group(player_id: str, member_id: str, action: str) -> dict[str, Any]:
    with GROUP_LOCK:
        return _change_sonos_group(player_id, member_id, action)


def _change_sonos_group(player_id: str, member_id: str, action: str) -> dict[str, Any]:
    """Join/leave a physical Sonos member using Music Assistant native grouping."""
    context = _sonos_group_context(player_id)
    leader_id = context["leader_id"]
    member_ids = context["member_ids"]
    member = context["by_id"].get(member_id)
    if not member or member.get("provider") != "sonos" or member.get("type") == "group":
        raise ValueError("Group member must be a physical Sonos speaker")
    if member.get("available") is False:
        raise ValueError("Group member is unavailable")

    if action == "join":
        if member_id in member_ids:
            return {"accepted": True, "already_member": True, "leader_id": leader_id}
        if member_id not in context["can_group_with"]:
            raise ValueError("This speaker cannot join the selected Sonos group")
        if member.get("synced_to") and member.get("synced_to") != leader_id:
            raise ValueError("Speaker is already participating in another Sonos group")
        child_members = member.get("group_members") or member.get("group_childs") or []
        if child_members:
            raise ValueError("Speaker is already coordinating another Sonos group")
        before = _ownership_observation(member_ids | {member_id})
        diagnostic("group_service_start", selected=player_id, target=member_id, action=action)
        result = client.command(
            "players/cmd/group_many",
            target_player=leader_id,
            child_player_ids=[member_id],
        )
        diagnostic("group_service_accepted", selected=player_id, target=member_id, action=action)
        if before is not None:
            TEMPORARY_GROUPS.changed(before, player_id, member_id, "join")
        return {"accepted": True, "outcome": "accepted", "leader_id": leader_id,
                "confirmation_timeout_ms": 30000, "result": result}

    if action == "leave":
        if member_id not in member_ids:
            return {"accepted": True, "already_removed": True, "leader_id": leader_id}
        remaining_ids = [item for item in member_ids if item != member_id]
        if not remaining_ids:
            raise ValueError("At least one Sonos speaker must remain in the session")
        # Explicit manual changes relinquish the old cleanup lease. Never guess
        # that a surviving subset is still ours after a coordinator handoff.
        TEMPORARY_GROUPS.forget(member_ids)
        diagnostic("group_service_start", selected=player_id, target=member_id, action=action)
        result = client.command("players/cmd/ungroup", player_id=member_id)
        diagnostic("group_service_accepted", selected=player_id, target=member_id, action=action)
        if member_id != leader_id:
            return {"accepted": True, "leader_id": leader_id, "result": result}

        # Music Assistant transfers sync leadership when an active leader is
        # ungrouped. Re-observe authoritative topology so the UI follows the
        # surviving session instead of staying attached to the removed leader.
        refreshed = get_players()
        successor_id = None
        for candidate_id in sorted(remaining_ids):
            try:
                candidate_context = _sonos_group_context(candidate_id, refreshed)
            except ValueError:
                continue
            if (candidate_context["leader_id"] in remaining_ids
                    and member_id not in candidate_context["member_ids"]):
                successor_id = candidate_context["leader_id"]
                break
        return {
            "accepted": True,
            "leader_id": successor_id,
            "selected_player_id": successor_id,
            "result": result,
        }

    raise ValueError("Invalid group action")



def _cleanup_observation(member_ids: frozenset[str] | set[str]) -> Observation:
    """Read fresh native topology/transport, requiring MA agreement and scope.

    Use configured MA device addresses, not arbitrary discovery results. Native
    SOAP queries have explicit timeouts and bypass SoCo's topology cache.
    """
    from soco import SoCo

    raw = client.command("players/all")
    if not isinstance(raw, list):
        raise ValueError("Music Assistant topology unavailable")
    players = [item for item in raw if isinstance(item, dict)]
    by_id = {player.get("player_id"): player for player in players}
    permanent_ids = {player.get("player_id") for player in players if player.get("type") == "group"}
    groups, leaders, states = {}, {}, {}
    protected = set()
    for member_id in member_ids:
        _require_allowed_destination(member_id, players)
        player = by_id.get(member_id, {})
        if (player.get("provider") != "sonos" or player.get("type") == "group"
                or player.get("available") is not True):
            raise ValueError("Cannot verify physical speaker availability")
        source = player.get("active_source")
        if source in permanent_ids or player.get("synced_to") in permanent_ids:
            protected.add(member_id)
        address = (player.get("device_info") or {}).get("ip_address")
        if not address:
            raise ValueError("Physical speaker address unavailable")
        speaker = SoCo(address)
        payload = speaker.zoneGroupTopology.GetZoneGroupState([], timeout=2)["ZoneGroupState"]
        if len(payload) > 1024 * 1024:
            raise ValueError("Sonos topology exceeds safety limit")
        topology = ElementTree.fromstring(payload)
        matches = []
        for group in topology.iter("ZoneGroup"):
            # Include satellites too: a bonded pair must not be mistaken for a solo.
            ids = frozenset(node.attrib["UUID"] for node in group.iter()
                            if node.tag in {"ZoneGroupMember", "Satellite"})
            if member_id in ids:
                matches.append((ids, group.attrib.get("Coordinator")))
        if len(matches) != 1:
            raise ValueError("Native Sonos group is ambiguous")
        groups[member_id], leaders[member_id] = matches[0]
        ma_context = _sonos_group_context(member_id, players)
        if (ma_context["member_ids"] != set(groups[member_id])
                or ma_context["leader_id"] != leaders[member_id]):
            raise ValueError("Native and Music Assistant topology disagree")
        transport = speaker.avTransport.GetTransportInfo([("InstanceID", 0)], timeout=2)
        native_state = {
            "PAUSED_PLAYBACK": "paused", "STOPPED": "idle", "NO_MEDIA_PRESENT": "off",
        }.get(transport.get("CurrentTransportState"), "unknown")
        states[member_id] = native_state if (
            transport.get("CurrentTransportStatus") == "OK"
            and player.get("state") in {"paused", "idle", "off"}
        ) else "unknown"
    return Observation(groups, leaders, states, protected)


def _ownership_observation(member_ids: set[str]) -> Observation | None:
    try:
        return _cleanup_observation(member_ids)
    except Exception:
        # Failure to earn an automatic cleanup lease must not break manual grouping.
        TEMPORARY_GROUPS.forget(member_ids)
        diagnostic("cleanup_ownership_not_acquired", members=sorted(member_ids))
        return None


def _idle_cleanup_tick(stop: threading.Event | None = None) -> None:
    with GROUP_LOCK:
        TEMPORARY_GROUPS.tick(
            _cleanup_observation,
            lambda member: client.command("players/cmd/ungroup", player_id=member),
            lambda phase, members: diagnostic(phase, members=members),
            stop.is_set if stop is not None else lambda: False,
        )


def _idle_cleanup_worker(stop: threading.Event) -> None:
    # One backend task. No browser dependency, no network traffic without leases.
    while not stop.wait(30):
        _idle_cleanup_tick(stop)


def _name_tokens(value: str) -> set[str]:
    import re

    return set(re.findall(r"[a-z0-9]+", value.casefold()))


def _matching_item(wanted: str, candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    exact = [
        item for item in candidates
        if str(item.get("name") or "").casefold().strip() == wanted.casefold().strip()
    ]
    if exact:
        return exact[0]
    tokens = _name_tokens(wanted)
    return next(
        (item for item in candidates
         if tokens and tokens <= _name_tokens(str(item.get("name") or ""))),
        None,
    )


def _sonos_household():
    from soco.discovery import discover

    speakers = discover(timeout=3) or set()
    if not speakers:
        return None
    return sorted(speakers, key=lambda item: item.ip_address)[0]


def native_sonos_favorites() -> list[dict[str, Any]]:
    """Expose all native Sonos favorites, including items absent from MA."""
    try:
        speaker = _sonos_household()
        if speaker is None:
            return []
        entries = speaker.music_library.get_sonos_favorites() or []
    except Exception as err:
        print("[family-music] Sonos favorites unavailable: " + str(err), flush=True)
        return []
    result = []
    for index, entry in enumerate(entries):
        title = getattr(entry, "title", None)
        if not title:
            continue
        item_class = str(getattr(entry, "item_class", "") or "").lower()
        kind = (
            "playlist" if "playlist" in item_class else
            "album" if "album" in item_class else
            "radio" if "broadcast" in item_class or "radio" in item_class else
            "track"
        )
        result.append({
            "name": str(title),
            "media_type": kind,
            "image": getattr(entry, "album_art_uri", None),
            "uri": "sonos-favorite://" + str(index),
            "sonos_favorite": True,
        })
    return result


def resolve_group_sonos_favorite(entry: Any) -> str:
    """Find an unambiguous MA catalog equivalent for a Sonos favorite.

    MA virtual groups cannot be addressed through Sonos UPnP. Never redirect
    playback to an arbitrary physical speaker or guess among catalog matches.
    """
    title = str(getattr(entry, "title", "") or "").strip()
    item_class = str(getattr(entry, "item_class", "") or "").lower()
    kind = (
        "playlist" if "playlist" in item_class else
        "album" if "album" in item_class else
        "radio" if "broadcast" in item_class or "radio" in item_class else
        "track"
    )
    key = "radio" if kind == "radio" else kind + "s"
    raw = client.command(
        "music/search", search_query=title, media_types=[kind],
        limit=25, providers=["apple_music", "spotify"],
    )
    candidates = raw.get(key, []) if isinstance(raw, dict) else []
    matches = {
        str(item.get("uri")) for item in candidates
        if isinstance(item, dict)
        and str(item.get("name") or item.get("title") or "").casefold().strip()
        == title.casefold()
        and item.get("uri")
    }
    if len(matches) != 1:
        raise ValueError(
            "This Sonos favorite cannot be resolved uniquely for a speaker group. "
            "Use its Apple Music or Spotify catalog version instead."
        )
    return next(iter(matches))


def play_native_sonos_favorite(queue_id: str, uri: str) -> None:
    """Play a Sonos favorite on its matching physical Sonos speaker."""
    from soco.discovery import discover

    try:
        index = int(uri.removeprefix("sonos-favorite://"))
    except ValueError as err:
        raise ValueError("Invalid Sonos Favorite") from err
    if index < 0:
        raise ValueError("Invalid Sonos Favorite")
    queues = get_queues()
    queue = next((q for q in queues if q.get("queue_id") == queue_id), None)
    if queue is None:
        raise ValueError("Selected player queue not found")
    player_id = str(queue.get("queue_id") or "")
    players = get_players()
    player = next((p for p in players if p.get("player_id") == player_id), None)
    if player is None:
        raise ValueError("Selected player not found")
    speakers = discover(timeout=3) or set()
    speaker = next((sp for sp in speakers if sp.uid == player_id), None)
    source = speaker or _sonos_household()
    if source is None:
        raise ValueError("Sonos household is not reachable")
    entries = source.music_library.get_sonos_favorites() or []
    if index >= len(entries):
        raise ValueError("Sonos Favorite is no longer available; refresh Favorites")
    entry = entries[index]
    if speaker is None:
        # Virtual MA group: play only an unambiguous equivalent through MA.
        media = resolve_group_sonos_favorite(entry)
        client.command("player_queues/play_media", queue_id=queue_id, media=media)
        NATIVE_SONOS_SESSIONS.discard(queue_id)
        return
    coordinator = getattr(getattr(speaker, "group", None), "coordinator", None)
    speaker = coordinator or speaker
    play_sonos_favorite(speaker, entry)
    NATIVE_SONOS_SESSIONS.add(queue_id)


def play_sonos_favorite(speaker: Any, favorite: Any) -> None:
    """Follow the established Sonos favorite playback contract.

    Radio streams use their referenced URI and embedded resource metadata.
    Albums/playlists/tracks must be enqueued, not passed to play_uri.
    """
    reference = favorite.reference
    uri = reference.get_uri()
    source = speaker.music_source_from_uri(uri)
    if source in {"RADIO", "LINE_IN"} or reference.item_class == "object.item.audioItem.audioBook":
        speaker.play_uri(
            uri, title=favorite.title, meta=favorite.resource_meta_data or ""
        )
    else:
        speaker.clear_queue()
        speaker.add_to_queue(reference)
        speaker.play_from_queue(0)


def _native_sonos_transport(queue_id: str, action: str) -> bool:
    """Use the physical player when MA is not actively managing its queue."""
    REQUEST_CONTEXT.phase = "topology"
    diagnostic("transport_topology_start", selected=queue_id, action=action)
    queues = get_queues()
    queue = next((q for q in queues if q.get("queue_id") == queue_id), None)
    players = get_players()
    player = next((p for p in players if p.get("player_id") == queue_id), None)
    if (action == "play" and player and player.get("state") == "idle"
            and not player.get("synced_to")):
        return False
    if (
        queue_id not in NATIVE_SONOS_SESSIONS
        and queue
        and queue.get("state") in {"playing", "paused"}
    ):
        return False
    from soco.discovery import discover

    speaker = next(
        (sp for sp in (discover(timeout=3) or set()) if sp.uid == queue_id),
        None,
    )
    if speaker is None:
        return False
    speaker = _verified_coordinator(speaker)
    diagnostic("transport_topology_resolved", selected=queue_id, target=speaker.uid)
    REQUEST_CONTEXT.phase = "native_service"
    diagnostic("native_service_start", selected=queue_id, target=speaker.uid, action=action)
    try:
        getattr(speaker, action)()
    except Exception as err:
        # UPnP 701 means this source cannot perform the requested transition.
        # Music Assistant may still have a navigable album/playlist queue.
        # Fall back only for unsupported navigation, never for play/pause errors.
        if action in {"next", "previous"} and getattr(err, "error_code", None) == 701:
            NATIVE_SONOS_SESSIONS.discard(queue_id)
            return False
        raise
    diagnostic("native_service_accepted", selected=queue_id, target=speaker.uid, action=action)
    return True


def _verified_coordinator(speaker: Any) -> Any:
    """Resolve only from observed native membership; never pick an arbitrary speaker."""
    group = speaker.group
    coordinator = getattr(group, "coordinator", None)
    members = {member.uid for member in getattr(group, "members", [])}
    if (coordinator is None or speaker.uid not in members or coordinator.uid not in members
            or not coordinator.is_coordinator):
        raise ValueError("Cannot verify current Sonos coordinator; refresh and try again")
    _require_allowed_destination(coordinator.uid)
    return coordinator


def previous_transport(queue_id: str) -> dict[str, Any]:
    """Restart the current track unless it is already near its beginning.

    Select the same playback authority for both seeking and navigation.
    A Sonos source without a previous item may reject Previous with 701;
    that is an end-of-queue condition, not a server failure.
    """
    queues = get_queues()
    queue = next((q for q in queues if q.get("queue_id") == queue_id), None)
    players = get_players()
    player = next((p for p in players if p.get("player_id") == queue_id), None)
    ma_active = bool(
        queue and queue.get("state") in {"playing", "paused"}
        and queue_id not in NATIVE_SONOS_SESSIONS
    )
    if ma_active:
        elapsed = float(queue.get("elapsed_time") or 0)
        if elapsed >= 3:
            result = client.command("player_queues/seek", queue_id=queue_id, position=0)
            return {"result": result, "restarted": True}
        result = client.command("player_queues/previous", queue_id=queue_id)
        return {"result": result, "restarted": False}

    from soco.discovery import discover

    speaker = next(
        (sp for sp in (discover(timeout=3) or set()) if sp.uid == queue_id),
        None,
    )
    if speaker is None:
        raise ValueError("Selected Sonos speaker is unavailable")
    speaker = _verified_coordinator(speaker)
    # MA's current_media.elapsed_time can remain zero throughout playback.
    # Prefer the physical Sonos position; MA player.elapsed_time is a fallback.
    track = speaker.get_current_track_info() or {}
    position = str(track.get("position") or "")
    parts = position.split(":")
    if len(parts) == 3 and all(part.isdigit() for part in parts):
        elapsed = sum(int(part) * factor for part, factor in zip(parts, (3600, 60, 1)))
    else:
        elapsed = float((player or {}).get("elapsed_time") or 0)
    if elapsed >= 3:
        speaker.seek("0:00:00")
        return {"sonos_direct": True, "restarted": True}
    try:
        speaker.previous()
    except Exception as err:
        if str(getattr(err, "error_code", None)) == "701":
            raise ValueError(
                "This Sonos source has no available previous track"
            ) from err
        raise
    return {"sonos_direct": True, "restarted": False}


def sonos_playback_modes(queue_id: str) -> dict[str, Any]:
    """Read native Sonos play mode without modifying playback."""
    from soco.discovery import discover

    speaker = next(
        (sp for sp in (discover(timeout=3) or set()) if sp.uid == queue_id),
        None,
    )
    if speaker is None:
        return {"available": False}
    coordinator = getattr(getattr(speaker, "group", None), "coordinator", None)
    speaker = coordinator or speaker
    mode = str(speaker.play_mode or "NORMAL").upper()
    try:
        actions = speaker.avTransport.GetCurrentTransportActions(
            [("InstanceID", 0)]
        ).get("Actions", "")
        available_actions = {action.strip().lower() for action in actions.split(",")}
    except Exception:
        available_actions = set()
    return {
        "available": True,
        "can_previous": (
            "previous" in available_actions or "seek" in available_actions
        ) if available_actions else None,
        "shuffle": mode.startswith("SHUFFLE"),
        "repeat": (
            "one" if mode.endswith("ONE") else
            "all" if "REPEAT" in mode else "off"
        ),
    }


def set_sonos_playback_mode(queue_id: str, action: str, value: Any) -> dict[str, Any]:
    from soco.discovery import discover

    speaker = next(
        (sp for sp in (discover(timeout=3) or set()) if sp.uid == queue_id),
        None,
    )
    if speaker is None:
        raise ValueError("Selected Sonos speaker is unavailable")
    coordinator = getattr(getattr(speaker, "group", None), "coordinator", None)
    speaker = coordinator or speaker
    current = str(speaker.play_mode or "NORMAL").upper()
    shuffle = current.startswith("SHUFFLE")
    repeat = "one" if current.endswith("ONE") else "all" if "REPEAT" in current else "off"
    if action == "shuffle" and isinstance(value, bool):
        shuffle = value
    elif action == "repeat" and value in {"off", "all", "one"}:
        repeat = value
    else:
        raise ValueError("Invalid playback mode")
    # SoCo uses Sonos' native AVTransport play modes.
    target = (
        "SHUFFLE_REPEAT_ONE" if shuffle and repeat == "one" else
        "SHUFFLE" if shuffle and repeat == "all" else
        "SHUFFLE_NOREPEAT" if shuffle else
        "REPEAT_ONE" if repeat == "one" else
        "REPEAT_ALL" if repeat == "all" else "NORMAL"
    )
    speaker.play_mode = target
    return {"sonos_direct": True, "mode": target}


def merge_sonos_favorites(result: dict[str, list[dict[str, Any]]],
                          sonos_items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Resolve Sonos titles to MA playable URIs; never expose unplayable entries."""
    for sonos_item in sonos_items:
        kind = sonos_item["media_type"]
        key = "radio" if kind == "radio" else f"{kind}s"
        existing = result.setdefault(key, [])
        match = _matching_item(sonos_item["name"], existing)
        if match is None:
            try:
                found = client.command(
                    "music/search", search_query=sonos_item["name"],
                    media_types=[kind], limit=25,
                )
                candidates = found.get(key, []) if isinstance(found, dict) else []
                match = _matching_item(sonos_item["name"], candidates)
            except MAError:
                continue
        if not match:
            continue
        resolved = normalize_item(match)
        if not resolved.get("uri"):
            continue
        if any(item.get("uri") == resolved["uri"] for item in existing):
            continue
        resolved["sonos_favorite"] = True
        if not resolved.get("image") and sonos_item.get("image"):
            resolved["image"] = sonos_item["image"]
        existing.append(resolved)
    return result


def _visible_playlist(item: dict[str, Any]) -> bool:
    """Exclude only explicitly configured source instances; fail open for unknown mappings."""
    configured = os.environ.get("FAMILY_MUSIC_EXCLUDED_PLAYLIST_INSTANCES", "")
    excluded = {value.strip() for value in configured.split(",") if value.strip()}
    instances = set(item.get("provider_instances", []))
    return not (excluded and instances and instances.issubset(excluded))


def favorites(limit: int = 40) -> dict[str, list[dict[str, Any]]]:
    commands = {
        "artists": "music/artists/library_items",
        "albums": "music/albums/library_items",
        "tracks": "music/tracks/library_items",
        "playlists": "music/playlists/library_items",
        "radio": "music/radios/library_items",
    }
    result: dict[str, list[dict[str, Any]]] = {}
    for key, command in commands.items():
        raw = client.command(
            command,
            favorite=True,
            limit=limit,
            offset=0,
            order_by="sort_name",
            summary=False,
        )
        result[key] = [normalized for item in raw if isinstance(item, dict)
                       for normalized in [normalize_item(item)]
                       if key != "playlists" or _visible_playlist(normalized)]
    # MA may import saved Apple Music/Spotify playlists without marking them
    # as MA favorites. Show them as saved library items without changing flags.
    saved = client.command(
        "music/playlists/library_items",
        limit=500,
        offset=0,
        order_by="sort_name",
        summary=False,
    )
    known = {item.get("uri") for item in result["playlists"]}
    for item in saved if isinstance(saved, list) else []:
        if not isinstance(item, dict):
            continue
        normalized = normalize_item(item)
        if (_visible_playlist(normalized) and normalized.get("uri") not in known
                and set(normalized.get("providers", [])) & {"apple_music", "spotify"}):
            normalized["saved_library"] = True
            result["playlists"].append(normalized)
            known.add(normalized.get("uri"))
    result["sonos_favorites"] = native_sonos_favorites()
    return result




FAVORITE_ACCOUNT_INSTANCES = {
    "david": ("spotify--Q5Eakxzw", "apple_music--qpuX24cG"),
    "kaelah": ("spotify--ooVGVwHn",),
    "alexis": ("apple_music--ydAVUe7w",),
}


def _unambiguous_personal_track(item: dict[str, Any], instance: str) -> bool:
    """Do not attribute globally favorited tracks shared across family accounts."""
    mappings = item.get("provider_instances", [])
    same_service = [value for value in mappings
                    if value.split("--")[0] == instance.split("--")[0]]
    return instance in same_service and len(same_service) == 1


def account_favorites(profile: str, limit: int = 40) -> dict[str, list[dict[str, Any]]]:
    """Fetch actual provider-scoped favorites, not inferred cross-account mappings."""
    if profile not in FAVORITE_ACCOUNT_INSTANCES:
        raise ValueError("Unknown favorites profile")
    commands = {
        "artists": "music/artists/library_items",
        "albums": "music/albums/library_items",
        "tracks": "music/tracks/library_items",
        "playlists": "music/playlists/library_items",
        "radio": "music/radios/library_items",
    }
    result: dict[str, list[dict[str, Any]]] = {key: [] for key in commands}
    for instance in FAVORITE_ACCOUNT_INSTANCES[profile]:
        source = "apple" if instance.startswith("apple_music--") else "spotify"
        for kind, command in commands.items():
            raw = client.command(
                command, provider=instance, favorite=True, limit=limit,
                offset=0, order_by="sort_name", summary=False,
            )
            for item in raw if isinstance(raw, list) else []:
                if not isinstance(item, dict):
                    continue
                normalized = normalize_item(item)
                if kind == "tracks" and not _unambiguous_personal_track(normalized, instance):
                    continue
                if kind == "playlists" and not _visible_playlist(normalized):
                    continue
                normalized["favorite_source"] = source
                if not any(existing.get("uri") == normalized.get("uri")
                           and existing.get("favorite_source") == source
                           for existing in result[kind]):
                    result[kind].append(normalized)
        # Include imported/saved playlists, scoped to the account instance.
        saved = client.command(
            "music/playlists/library_items", provider=instance, limit=500,
            offset=0, order_by="sort_name", summary=False,
        )
        for item in saved if isinstance(saved, list) else []:
            if not isinstance(item, dict):
                continue
            normalized = normalize_item(item)
            if not _visible_playlist(normalized):
                continue
            normalized["favorite_source"] = source
            if not any(existing.get("uri") == normalized.get("uri")
                       and existing.get("favorite_source") == source
                       for existing in result["playlists"]):
                normalized["saved_library"] = True
                result["playlists"].append(normalized)
    result["sonos_favorites"] = native_sonos_favorites() if profile == "david" else []
    return result


def favorite_ownership_diagnostic() -> dict[str, Any]:
    """Read-only provider-scoped MA probe; never infer ownership from mappings."""
    instances = {
        "david": "apple_music--qpuX24cG",
        "alexis": "apple_music--ydAVUe7w",
    }
    result: dict[str, Any] = {
        "note": "Provider association does not prove favorite ownership.",
        "accounts": {},
    }
    for name, instance in instances.items():
        account: dict[str, Any] = {}
        for kind in ("playlists", "tracks", "albums"):
            try:
                raw = client.command(
                    f"music/{kind}/library_items",
                    provider=instance,
                    favorite=True,
                    limit=15,
                    offset=0,
                    order_by="sort_name",
                    summary=False,
                )
                items = [normalize_item(item) for item in raw if isinstance(item, dict)]
                account[kind] = {
                    "count_sample": len(items),
                    "items": [{"name": item.get("name"), "uri": item.get("uri"),
                               "favorite": item.get("favorite"),
                               "provider_instances": item.get("provider_instances", [])}
                              for item in items],
                }
            except (MAError, ValueError, TypeError) as err:
                account[kind] = {"error": type(err).__name__, "detail": str(err)[:160]}
        result["accounts"][name] = account
    return result


def recents(queue_id: str, limit: int = 40) -> list[dict[str, Any]]:
    raw = client.command(
        "music/recently_played_items",
        limit=limit,
        queue_id=queue_id,
        fully_played_only=False,
    )
    return [normalize_item(item) for item in raw if isinstance(item, dict)]


def _search_reference_source(query: str) -> str:
    """Recognize explicit service references without interpreting arbitrary titles."""
    native = re.match(r"^((?:spotify|apple_music)(?:--[a-zA-Z0-9_-]+)?):", query.strip())
    if native:
        return native[1]
    if not re.match(r"^https?://", query.strip(), re.I):
        return ""
    try:
        host = urllib.parse.urlsplit(query.strip()).hostname
    except ValueError:
        return ""
    return {
        "open.spotify.com": "spotify", "spotify.link": "spotify",
        "music.apple.com": "apple_music", "itunes.apple.com": "apple_music",
    }.get(host, "")


def _search_reference_allowed(query: str, profile: str, providers: list[str],
                              domains: set[str]) -> bool:
    source = _search_reference_source(query)
    if not source:
        return True
    domain = source.split("--", 1)[0]
    if domain not in domains:
        return False
    if profile == "all":
        return True
    if "--" in source:
        return source in providers
    return any(p.split("--", 1)[0] == domain for p in providers)


def _scoped_native_search_item(raw: dict[str, Any], kind: str, profile: str,
                               providers: list[str], domains: set[str]) -> dict[str, Any] | None:
    """Validate returned native identity, not merely the requested MA filters.

    A domain-only URI needs an actual same-item account mapping for named
    profiles. Never relabel a foreign instance URI or infer playlist ownership.
    The unfiltered Everyone view retains its existing shared-catalog behavior.
    """
    if profile == "all" and len(domains) == 2:
        return raw
    uri = raw.get("uri")
    if not isinstance(uri, str) or "://" not in uri:
        return None
    source, path = uri.split("://", 1)
    domain = source.split("--", 1)[0]
    media, _, item_id = path.partition("/")
    expected_kind = "radio" if kind == "radio" else kind[:-1]
    if domain not in domains or media != expected_kind or not item_id:
        return None
    if raw.get("media_type") not in (None, expected_kind):
        return None
    mappings = [m for m in raw.get("provider_mappings") or [] if isinstance(m, dict)]
    if profile == "all":
        return {**raw, "provider_mappings": [
            m for m in mappings if m.get("provider_domain") == domain
            or str(m.get("provider_instance", "")).split("--", 1)[0] == domain
        ]}
    if "--" in source and source not in providers:
        return None
    matching = [m for m in mappings if m.get("provider_instance") in providers
                and str(m["provider_instance"]).split("--", 1)[0] == domain
                and m.get("item_id") == item_id
                and m.get("provider_domain", domain) == domain
                and ("--" not in source or m["provider_instance"] == source)]
    instances = {m["provider_instance"] for m in matching}
    if "--" not in source:
        if len(instances) != 1:
            return None
        # A shared/domain-only playlist or station cannot establish an
        # individual's account identity merely through one of several mappings.
        if kind in ("playlists", "radio") and any(
            str(m.get("provider_instance", "")).split("--", 1)[0] == domain
            and m.get("provider_instance") not in instances for m in mappings
        ):
            return None
        instance = next(iter(instances))
    else:
        if mappings and source not in instances:
            return None
        instance = source
    declared = raw.get("provider")
    if isinstance(declared, str) and "--" in declared and declared != instance:
        return None
    scoped = {**raw, "uri": f"{instance}://{path}", "provider_mappings": matching}
    if source != instance:
        # Mapping evidence identifies a catalog item, not personal favorites.
        scoped.pop("favorite", None)
    return scoped


def search(query: str, provider: str = "all", limit: int = 40,
           profile: str = "all") -> dict[str, list[dict[str, Any]]]:
    if profile not in ("all", *FAVORITE_ACCOUNT_INSTANCES):
        raise ValueError("Unknown search profile")
    if provider not in ("all", "apple", "spotify"):
        raise ValueError("Unknown search provider")
    domains = {"apple": {"apple_music"}, "spotify": {"spotify"},
               "all": {"apple_music", "spotify"}}[provider]
    providers = ([instance for instance in FAVORITE_ACCOUNT_INSTANCES[profile]
                  if instance.split("--")[0] in domains]
                 if profile != "all" else sorted(domains))
    if not providers or not _search_reference_allowed(query, profile, providers, domains):
        return {key: [] for key in ("artists", "albums", "tracks", "playlists", "radio")}
    raw = client.command(
        "music/search",
        search_query=query,
        media_types=["artist", "album", "track", "playlist", "radio"],
        limit=limit,
        providers=providers,
    )
    if not isinstance(raw, dict):
        return {}
    return {
        key: [normalize_item(scoped) for item in raw.get(key, [])
              if isinstance(item, dict)
              and (scoped := _scoped_native_search_item(item, key, profile, providers, domains))
              is not None]
        for key in ("artists", "albums", "tracks", "playlists", "radio")
    }


def _search_availability(item: dict[str, Any]) -> str:
    """Report mapping evidence, not a guarantee that playback will succeed."""
    uri = item.get("uri")
    mappings = [m for m in item.get("provider_mappings") or [] if isinstance(m, dict)]
    if not isinstance(uri, str) or "://" not in uri:
        return "unknown"
    provider, path = uri.split("://", 1)
    if provider != "library":
        if "/" not in path:
            return "unknown"
        item_id = path.split("/", 1)[1]
        mappings = [
            m for m in mappings
            if m.get("item_id") == item_id
            and (m.get("provider_instance") == provider
                 or ("--" not in provider and m.get("provider_domain") == provider))
        ]
    if any(m.get("available") is True for m in mappings):
        return "reported_available"
    if mappings and all(m.get("available") is False for m in mappings):
        return "reported_unavailable"
    return "unknown"


def _normalize_search_item(item: dict[str, Any]) -> dict[str, Any]:
    """Retain search-only evidence; do not modify favorites or playback."""
    normalized = normalize_item(item)
    normalized["search_availability"] = _search_availability(item)
    # Keep only a service-brand curator label hint, not a private owner name.
    # Music Assistant's owner is a display label, not verified identity.
    uri = str(normalized.get("uri", ""))
    owner = item.get("owner")
    if "/playlist/" in uri and isinstance(owner, str):
        label = owner.strip().casefold()
        domain = uri.split("://", 1)[0].split("--", 1)[0]
        if ((domain == "spotify" and label == "spotify")
                or (domain == "apple_music" and (
                    label == "apple music" or label.startswith("apple music ")
                ))):
            normalized["search_curator_label"] = True
    if isinstance(item.get("version"), str):
        normalized["version"] = item["version"]
    normalized["external_ids"] = [
        list(pair) for pair in item.get("external_ids") or []
        if isinstance(pair, (list, tuple)) and len(pair) == 2
        and pair[0] in ("isrc", "barcode") and isinstance(pair[1], str)
    ]
    metadata = item.get("metadata") or {}
    explicit = metadata.get("explicit") if isinstance(metadata, dict) else None
    if isinstance(explicit, bool):
        normalized["explicit"] = explicit
    return normalized


def _detail_route(uri: str, profile: str, provider: str,
                  hint: str = "") -> tuple[str, str, str]:
    """Constrain detail reads to known catalog identities and the selected scope."""
    instances = {i for values in FAVORITE_ACCOUNT_INSTANCES.values() for i in values}
    domains = {"apple_music", "spotify"}
    allowed = instances if profile == "all" else set(FAVORITE_ACCOUNT_INSTANCES.get(profile, ()))
    if profile not in ("all", *FAVORITE_ACCOUNT_INSTANCES):
        raise ValueError("Unknown search profile")
    if provider not in ("all", "apple", "spotify"):
        raise ValueError("Unknown search provider")
    match = re.fullmatch(
        r"([a-zA-Z0-9_-]+)://(artist|album|track)/([a-zA-Z0-9._-]{1,160})", uri
    ) if isinstance(uri, str) else None
    if not match:
        raise ValueError("Expected an exact artist, album or track catalog URI")
    source, kind, item_id = match.groups()
    domain = source.split("--")[0]
    if source == "library":
        if profile != "all" or provider != "all" or not item_id.isdecimal():
            raise ValueError("Shared library item outside selected search scope")
        return source, kind, item_id
    if domain not in domains or (provider != "all" and domain !=
                                 {"apple": "apple_music", "spotify": "spotify"}[provider]):
        raise ValueError("Item outside selected music service")
    scoped = {i for i in allowed if i.split("--")[0] == domain}
    if source != domain:
        if source not in scoped:
            raise ValueError("Item outside selected account")
        return source, kind, item_id
    if hint:
        if hint not in scoped:
            raise ValueError("Source outside selected account")
        return hint, kind, item_id
    if len(scoped) == 1:
        return next(iter(scoped)), kind, item_id
    # No domain-wide lookup when multiple accounts could be selected.
    raise ValueError("Choose an explicit provider source to review this item")


def _detail_mappings(item: dict[str, Any], source: str) -> list[dict[str, Any]]:
    return [m for m in item.get("provider_mappings") or []
            if isinstance(m, dict) and m.get("provider_instance") == source
            and isinstance(m.get("item_id"), str)
            and re.fullmatch(r"[a-zA-Z0-9._-]{1,160}", m["item_id"])]


def _detail_uri(source: str, kind: str, item_id: str) -> str:
    return f"{source}://{kind}/{item_id}"


def _detail_item(raw: Any, source: str, kind: str,
                 item_id: str = "") -> dict[str, Any] | None:
    if not isinstance(raw, dict) or raw.get("media_type") != kind:
        return None
    uri = raw.get("uri", "")
    if source == "library":
        if item_id and uri != _detail_uri("library", kind, item_id):
            return None
        if not isinstance(uri, str) or not re.fullmatch(
            r"(library|apple_music(?:--[a-zA-Z0-9_-]+)?|spotify(?:--[a-zA-Z0-9_-]+)?)"
            r"://(artist|album|track)/[a-zA-Z0-9._-]{1,160}", uri
        ):
            return None
        normalized = _normalize_search_item(raw)
        # Shared library playback retains MA's existing routing policy.
    else:
        mappings = _detail_mappings(raw, source)
        if item_id:
            mappings = [m for m in mappings if m["item_id"] == item_id]
        ids = {m["item_id"] for m in mappings}
        if len(ids) != 1:
            return None
        normalized = _normalize_search_item(raw)
        normalized["uri"] = _detail_uri(source, kind, next(iter(ids)))
        normalized["provider_instances"] = [source]
        normalized["providers"] = [source.split("--")[0]]
        normalized["search_availability"] = (
            "reported_available" if any(m.get("available") is True for m in mappings)
            else "reported_unavailable" if all(m.get("available") is False for m in mappings)
            else "unknown"
        )
    for key in ("disc_number", "track_number", "year"):
        value = raw.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            normalized[key] = value
    if kind == "album" and isinstance(raw.get("album_type"), str):
        normalized["album_type"] = raw["album_type"]
    return normalized


def _parse_album_era(era: str) -> tuple[int, int] | None:
    if not era:
        return None
    match = re.fullmatch(r"(18[0-9]{2}|19[0-9]{2}|20[0-9]{2})-"
                         r"(18[0-9]{2}|19[0-9]{2}|20[0-9]{2})", era)
    if not match:
        raise ValueError("Expected a release year or decade")
    start, end = map(int, match.groups())
    if start != end and (start % 10 or end != start + 9):
        raise ValueError("Expected a release year or decade")
    return start, end


def _filter_era_albums(result: dict[str, Any], era: tuple[int, int]) -> None:
    """Filter verified catalog entries by their reported album release year."""
    start, end = era
    entries = result["albums"]
    matches = []
    stats = {"from": start, "to": end, "scanned": len(entries), "unknown_year": 0,
             "outside_era": 0, "other_release": 0, "matched": 0}
    for entry in entries:
        if (entry.get("album_type") not in ("album", "compilation", "live", "soundtrack")
                or str(entry.get("version", "")).strip().casefold() in ("single", "ep")):
            stats["other_release"] += 1
            continue
        year = entry.get("year")
        if type(year) is not int or not 1800 <= year <= 2099:
            stats["unknown_year"] += 1
        elif start <= year <= end:
            matches.append(entry)
        else:
            stats["outside_era"] += 1
    result["albums"] = matches
    stats["matched"] = len(matches)
    result["era"] = stats


def _curated_name_matches(name: str, query: str) -> list[str]:
    """Name evidence only; never claim acoustic or mood classification."""
    ignored = {"a", "an", "the", "for", "music", "songs", "appropriate", "please"}
    terms = set(re.findall(r"[^\W_]+", query.casefold())) - ignored
    words = set(re.findall(r"[^\W_]+", name.casefold()))
    return sorted(terms & words)


def _curated_playlist_entries(rows: list, source: str, spotify: bool,
                              query: str) -> tuple[list[dict[str, Any]], bool]:
    entries = []
    seen: set[str] = set()
    limited = False
    for raw in rows:
        if not isinstance(raw, dict) or raw.get("name") == "..":
            continue
        entry = _detail_item(raw, source, "playlist")
        if (not entry or not entry.get("name") or not _visible_playlist(entry)
                or entry["search_availability"] == "reported_unavailable"):
            limited = True
            continue
        if not spotify and not entry["uri"].split("/playlist/", 1)[-1].startswith("ra."):
            limited = True
            continue
        if entry["uri"] in seen:
            continue
        seen.add(entry["uri"])
        if len(entries) >= 50:
            limited = True
            break
        entry["matched_terms"] = _curated_name_matches(str(entry["name"]), query)
        entries.append(entry)
    return entries, limited


def _combine_curated_categories(result: dict[str, Any], source: str, root: str,
                                query: str, deadline: float) -> None:
    """Read at most three complementary categories within one verified account."""
    selected = select_context_categories(result["categories"])
    if not selected:
        result["status"] = ("choose_category" if result["categories"]
                            else "empty_or_unconfirmed")
        return
    combined: dict[str, Any] = {"sections": [], "unique_count": 0, "returned_count": 0}
    result["combined"] = combined
    by_uri: dict[str, dict[str, Any]] = {}
    completed = 0
    for category in selected:
        identity = {"id": category["id"], "name": category["name"]}
        section = {**identity, "status": "skipped_budget", "count": 0}
        combined["sections"].append(section)
        # In-flight native commands retain the existing transport timeout.
        # Do not begin additional work after the combined admission budget.
        if time.monotonic() >= deadline:
            result["limited"] = True
            continue
        try:
            rows = client.command("music/browse", path=f"{root}/{category['id']}")
            if not isinstance(rows, list):
                raise MAError("Unexpected category playlist listing")
            entries, limited = _curated_playlist_entries(rows, source, True, query)
        except (MAError, TimeoutError, ValueError, OSError):
            section["status"] = "request_failed"
            result["limited"] = True
            continue
        completed += 1
        section["status"] = "limited" if limited else (
            "returned" if entries else "empty_or_unconfirmed"
        )
        section["count"] = len(entries)
        result["limited"] = result["limited"] or limited
        for entry in entries:
            # Keep the first verified title and metadata. Other categories
            # contribute only directly observed membership of the exact URI.
            existing = by_uri.setdefault(entry["uri"], {**entry, "curated_categories": []})
            existing["curated_categories"].append(identity)
    entries = list(by_uri.values())
    rank_context(entries, result["semantic"])
    combined["unique_count"] = len(entries)
    result["items"] = entries[:100]
    combined["returned_count"] = len(result["items"])
    result["limited"] = result["limited"] or len(entries) > 100
    if not completed and all(s["status"] == "request_failed" for s in combined["sections"]):
        result["status"] = "request_failed"
    else:
        result["status"] = ("limited" if result["limited"] else
                            "returned" if entries else "empty_or_unconfirmed")


def _curated_catalog_terms(query: str, intent: dict[str, Any]) -> list[str]:
    """Original first; one bounded alternate from the interpreted facets."""
    facets = {f["kind"]: f["concept"] for f in intent["facets"]}
    if facets.get("genre"):
        alternate = " ".join(filter(None, (
            facets.get("occasion") or facets.get("mood"), facets["genre"],
        )))
    else:
        alternate = " ".join(filter(None, (facets.get("mood"), facets.get("occasion"))))
    return [query, alternate] if alternate and alternate.casefold() != query.casefold() else [query]


def _era_playlist_terms(query: str, plan: dict[str, Any]) -> list[str]:
    era = plan["era"]
    period = str(era["from"]) + ("s" if era["from"] != era["to"] else "")
    short = period[2:] if 1950 <= era["from"] <= 1990 and period.endswith("s") else period
    concepts = [f["concept"] for f in plan["facets"]]
    genre = next((f["concept"] for f in plan["facets"] if f["kind"] == "genre"), None)
    focus = genre or " ".join(concepts)
    candidates = [query, " ".join([short, *concepts]), f"{period} {focus}"]
    return list(dict.fromkeys(candidates))


def _playlist_context_description(raw: dict[str, Any]) -> str:
    metadata = raw.get("metadata")
    value = metadata.get("description") if isinstance(metadata, dict) else None
    if not isinstance(value, str):
        return ""
    # Bound provider text and strip markup. Return only facet evidence, not
    # raw descriptions, to the client.
    return re.sub(r"<[^>]{0,500}>", " ", html.unescape(value[:2400])).strip()


def _search_curated_catalog(result: dict[str, Any], source: str, query: str,
                            deadline: float, terms: list[str] | None = None) -> None:
    """Playlist-only search on one selected native instance, never the shared library."""
    intent = result["semantic"]
    if intent["state"] != "structured":
        result["status"] = "scope_unsupported"
        return
    catalog: dict[str, Any] = {
        "sections": [], "unique_count": 0, "returned_count": 0,
        "account_catalog_may_be_incomplete": True,
    }
    result["catalog"] = catalog
    by_uri: dict[str, dict[str, Any]] = {}
    completed = 0
    for term in terms if terms is not None else _curated_catalog_terms(query, intent):
        section = {"query": term, "status": "skipped_budget", "count": 0}
        catalog["sections"].append(section)
        # A successful native search does not prove full provider coverage.
        # Do not issue another query once enough complete text evidence exists.
        if len([x for x in by_uri.values()
                if not x["context_evidence"]["missing"] and not x.get("context_conflicts")]) >= 3:
            section["status"] = "skipped_sufficient"
            continue
        if time.monotonic() >= deadline:
            result["limited"] = True
            continue
        try:
            raw = client.command("music/search", search_query=term,
                                 media_types=["playlist"], limit=20, providers=[source])
            if not isinstance(raw, dict) or not isinstance(raw.get("playlists"), list):
                raise MAError("Unexpected playlist catalog response")
            rows = raw["playlists"]
            limited = len(rows) >= 20
            entries = []
            seen: set[str] = set()
            for row in rows[:20]:
                entry = _detail_item(row, source, "playlist")
                if not entry or not entry.get("name") or not _visible_playlist(entry):
                    limited = True
                    continue
                ident = entry["uri"].split("/playlist/", 1)[-1]
                # Never reconstruct catalog playlists from merged library
                # mappings, accept a foreign URI, or conflate stations.
                if (row.get("uri") not in (entry["uri"],
                        f"{source.split('--')[0]}://playlist/{ident}")
                        or ident.startswith("ra.")
                        or entry["search_availability"] == "reported_unavailable"):
                    limited = True
                    continue
                if entry["uri"] in seen:
                    continue
                seen.add(entry["uri"])
                entry["matched_terms"] = _curated_name_matches(str(entry["name"]), query)
                entry["_context_description"] = _playlist_context_description(row)
                entries.append(entry)
            rank_context(entries, intent)
        except (MAError, TimeoutError, ValueError, OSError):
            section["status"] = "request_failed"
            result["limited"] = True
            continue
        completed += 1
        section["count"] = len(entries)
        section["status"] = "limited" if limited else (
            "returned" if entries else "empty_or_unconfirmed"
        )
        result["limited"] = result["limited"] or limited
        for entry in entries:
            existing = by_uri.setdefault(entry["uri"], {**entry, "catalog_queries": []})
            existing["catalog_queries"].append(term)
    entries = list(by_uri.values())
    rank_context(entries, intent)
    catalog["description_count"] = sum(bool(x.pop("_context_description", "")) for x in entries)
    catalog["unique_count"] = len(entries)
    result["items"] = entries
    catalog["returned_count"] = len(entries)
    if not completed and all(s["status"] == "request_failed" for s in catalog["sections"]):
        result["status"] = "request_failed"
    else:
        result["status"] = ("limited" if result["limited"] else
                            "returned" if entries else "empty_or_unconfirmed")


def search_curated(query: str, profile: str = "all", provider: str = "all",
                   mode: str = "context", source: str = "",
                   category: str = "", combine: bool = False,
                   catalog: bool = False) -> dict[str, Any]:
    """Explicit provider-curated browse, with no cross-account calls or playback."""
    query = query.strip()
    if len(query) > 80 or mode not in ("context", "categories", "stations"):
        raise ValueError("Invalid curated search")
    if profile not in ("all", *FAVORITE_ACCOUNT_INSTANCES):
        raise ValueError("Unknown search profile")
    if provider not in ("all", "apple", "spotify"):
        raise ValueError("Unknown search provider")
    if category and not re.fullmatch(r"[a-zA-Z0-9._-]{1,160}", category):
        raise ValueError("Invalid curated category identity")
    if category and not source:
        raise ValueError("Choose a source first")
    if combine and (not source or category or mode != "context"):
        raise ValueError("Combined discovery requires a source and no manual category")
    if catalog and (not source or category or combine or mode != "context"):
        raise ValueError("Playlist catalog discovery requires one explicit source")
    domains = {"all": {"spotify", "apple_music"}, "apple": {"apple_music"},
               "spotify": {"spotify"}}[provider]
    if mode != "context":
        domains &= {"spotify"} if mode == "categories" else {"apple_music"}
    sources = [{"id": instance, "label": _artist_source_label(instance),
                "kind": "categories" if instance.startswith("spotify--") else "stations"}
               for owner, instances in FAVORITE_ACCOUNT_INSTANCES.items()
               if profile in ("all", owner)
               for instance in instances if instance.split("--")[0] in domains]
    result: dict[str, Any] = {
        "scope": "provider_curated", "query": query, "mode": mode,
        "semantic": interpret_context(query), "sources": sources,
        "source": None, "categories": [], "selected": None,
        "items": [], "status": "choose_source" if sources else "scope_unsupported",
        "limited": False, "combined": None, "combine_requested": combine,
        "catalog": None, "catalog_requested": catalog,
    }
    if not source:
        return result
    chosen = next((entry for entry in sources if entry["id"] == source), None)
    if chosen is None:
        raise ValueError("Curated source outside selected account or service")
    result["source"] = chosen
    spotify = chosen["kind"] == "categories"
    if category and not spotify:
        raise ValueError("Stations do not have browse categories")
    if combine and not spotify:
        raise ValueError("Combined categories require a Spotify source")
    deadline = time.monotonic() + 10
    if catalog:
        _search_curated_catalog(result, source, query, deadline)
        return result
    try:
        root = f"{source}://{'categories' if spotify else 'stations'}"
        rows = client.command("music/browse", path=root)
        if not isinstance(rows, list):
            raise MAError("Unexpected curated listing")
        if spotify:
            seen: set[str] = set()
            for raw in rows:
                if not isinstance(raw, dict) or raw.get("name") == "..":
                    continue
                ident, name = raw.get("item_id"), raw.get("name")
                if (not isinstance(ident, str)
                        or not re.fullmatch(r"[a-zA-Z0-9._-]{1,160}", ident)
                        or not isinstance(name, str) or not name.strip()
                        or raw.get("provider") != source
                        or raw.get("path") != f"{root}/{ident}"):
                    result["limited"] = True
                    continue
                if ident in seen:
                    continue
                seen.add(ident)
                if len(result["categories"]) >= 50:
                    result["limited"] = True
                    break
                result["categories"].append({
                    "id": ident, "name": name[:160],
                    "matched_terms": _curated_name_matches(name, query),
                })
            rank_context(result["categories"], result["semantic"])
            if combine and result["semantic"]["state"] == "structured":
                _combine_curated_categories(result, source, root, query, deadline)
                return result
            if not category:
                result["status"] = ("choose_category" if result["categories"]
                                    else "empty_or_unconfirmed")
                return result
            selected = next((c for c in result["categories"] if c["id"] == category), None)
            if selected is None:
                raise ValueError("Category is not in the verified native listing")
            result["selected"] = selected
            rows = client.command("music/browse", path=f"{root}/{category}")
            if not isinstance(rows, list):
                raise MAError("Unexpected category playlist listing")
        result["items"], limited = _curated_playlist_entries(rows, source, spotify, query)
        result["limited"] = result["limited"] or limited
        rank_context(result["items"], result["semantic"],
                     result["selected"]["name"] if result["selected"] else "")
        result["status"] = ("limited" if result["limited"] else
                            "returned" if result["items"] else "empty_or_unconfirmed")
    except (MAError, TimeoutError, OSError):
        result["status"] = "request_failed"
    return result


def _genre_evidence_summary(items: list[dict[str, Any]]) -> dict[str, int]:
    exact = sum(any(m["kind"] == "genre" and m["match"] == "exact"
                    for m in i["plan_evidence"]["matched"]) for i in items)
    subgenre = sum(any(m["kind"] == "genre" and m["match"] == "subgenre"
                       for m in i["plan_evidence"]["matched"]) for i in items)
    broader = sum(not any(m["kind"] == "genre" for m in i["plan_evidence"]["matched"])
                  and bool(i["plan_evidence"]["supporting"]) for i in items)
    return {"exact": exact, "subgenre": subgenre, "broader": broader,
            "unconfirmed": len(items) - exact - subgenre - broader}


def search_genre(query: str, profile: str = "all", provider: str = "all",
                 kind: str = "tracks", genre_id: str = "",
                 era: str = "", source: str = "") -> dict[str, Any]:
    """Browse shared taxonomy or explicitly scoped native genre candidates."""
    query = query.strip()
    if not query or len(query) > 80:
        raise ValueError("Genre search requires 1–80 characters")
    if profile not in ("all", *FAVORITE_ACCOUNT_INSTANCES):
        raise ValueError("Unknown search profile")
    if provider not in ("all", "apple", "spotify"):
        raise ValueError("Unknown search provider")
    if kind not in ("artists", "albums", "tracks"):
        raise ValueError("Unknown genre media kind")
    era_range = _parse_album_era(era)
    if era_range is not None and kind != "albums":
        raise ValueError("Genre era browsing requires albums")
    if genre_id and not re.fullmatch(r"[1-9][0-9]{0,9}", genre_id):
        raise ValueError("Invalid genre identity")
    domains = {"all": {"apple_music", "spotify"}, "apple": {"apple_music"},
               "spotify": {"spotify"}}[provider]
    sources = [{"id": instance, "label": _artist_source_label(instance)}
               for owner, instances in FAVORITE_ACCOUNT_INSTANCES.items()
               if profile in ("all", owner)
               for instance in instances if instance.split("--")[0] in domains]
    plan = genre_metadata_plan(query, era_range)
    result: dict[str, Any] = {
        "query": query, "kind": kind, "era_range": era, "choices": [],
        "selected": None, "items": [], "status": "choose_genre",
        "scope": "shared_library", "limited": False, "plan": plan,
        "profile": profile, "provider": provider, "sources": sources,
        "source": None, "catalog": None, "unique_count": 0,
        "library_supported": profile == provider == "all",
        "evidence_summary": {"exact": 0, "subgenre": 0, "broader": 0, "unconfirmed": 0},
    }
    if source:
        choice = next((s for s in sources if s["id"] == source), None)
        if choice is None or genre_id:
            raise ValueError("Choose one in-scope native catalog or a shared library genre")
        result["source"] = choice
        result["scope"] = "native_catalog"
        _plan_catalog_items(result, source, time.monotonic() + 10, kind)
        result["evidence_summary"] = _genre_evidence_summary(result["items"])
        return result
    # Shared taxonomy has no account ownership. Named scopes offer explicit
    # native sources only, without reading the shared library.
    if not result["library_supported"]:
        if genre_id:
            raise ValueError("Shared genre outside selected search scope")
        result["status"] = "choose_source" if sources else "scope_unsupported"
        return result
    try:
        rows = client.command("music/genres/library_items", search=query,
                              content_type="music", hide_empty=True,
                              limit=26, offset=0, summary=False)
        if not isinstance(rows, list):
            raise MAError("Unexpected genre listing")
    except (MAError, TimeoutError, ValueError, OSError):
        result["status"] = "request_failed"
        return result
    seen: set[str] = set()
    choices = result["choices"]
    result["limited"] = len(rows) > 25
    result["taxonomy_evidence"] = {"received": len(rows), "rejected": 0, "verified": 0}
    evidence = result["taxonomy_evidence"]
    for raw in rows[:25]:
        if not isinstance(raw, dict) or raw.get("media_type") != "genre":
            evidence["rejected"] += 1
            continue
        # MA 2.10.15 stores music/general content_type as SQL NULL.
        # The upstream query explicitly selects music; still reject a
        # conflicting spoken-word taxonomy or unverifiable identity.
        if raw.get("content_type") not in (None, "music"):
            evidence["rejected"] += 1
            continue
        uri = raw.get("uri", "")
        match = re.fullmatch(r"library://genre/([1-9][0-9]{0,9})",
                             uri if isinstance(uri, str) else "")
        name = raw.get("name")
        if not match or not isinstance(name, str) or not name.strip():
            evidence["rejected"] += 1
            continue
        ident = match[1]
        if ident in seen:
            continue
        seen.add(ident)
        choices.append({"id": ident, "name": name[:160]})
    evidence["verified"] = len(choices)
    result["limited"] = result["limited"] or evidence["rejected"] > 0
    if not genre_id:
        if not choices:
            result["status"] = "unverified_taxonomy" if rows else "empty_or_unconfirmed"
        return result
    chosen = next((g for g in choices if g["id"] == genre_id), None)
    if chosen is None:
        raise ValueError("Genre is not in the verified search results")
    result["selected"] = chosen
    cap = 200 if era_range is not None else 100
    try:
        rows = client.command(f"music/{kind}/library_items", genre=int(genre_id),
                              limit=cap + 1, offset=0, summary=False)
        if not isinstance(rows, list):
            raise MAError("Unexpected genre media listing")
        result["limited"] = result["limited"] or len(rows) > cap
        media_type = {"artists": "artist", "albums": "album", "tracks": "track"}[kind]
        seen.clear()
        for raw in rows[:cap]:
            item = _detail_item(raw, "library", media_type)
            if not item or not re.fullmatch(
                    rf"library://{media_type}/[0-9]+", item.get("uri", "")):
                result["limited"] = True
                continue
            if item["uri"] in seen:
                continue
            seen.add(item["uri"])
            item["native_genres"] = _plan_genre_labels(raw)
            evidence = plan_album_evidence(plan, item["native_genres"], item.get("year"), False)
            for match in evidence["matched"] + evidence["supporting"]:
                if match["kind"] in ("genre", "genre_family"):
                    match["origin"] = "library_metadata"
            item["plan_evidence"] = evidence
            result["items"].append(item)
        if era_range is not None:
            filtered = {"albums": result["items"]}
            _filter_era_albums(filtered, era_range)
            result["items"] = filtered["albums"]
            result["era_stats"] = filtered["era"]
        result["items"].sort(key=plan_album_rank, reverse=True)
        result["unique_count"] = len(result["items"])
        result["evidence_summary"] = _genre_evidence_summary(result["items"])
        result["status"] = ("limited" if result["limited"] else
                            "returned" if result["items"] else "empty_or_unconfirmed")
    except (MAError, TimeoutError, ValueError, OSError):
        result["status"] = "request_failed"
    return result


def search_detail(uri: str, profile: str = "all", provider: str = "all",
                  source_hint: str = "", catalog: str = "",
                  era: str = "") -> dict[str, Any]:
    """Read the selected item and its actual album, without sending queue commands."""
    source, kind, item_id = _detail_route(uri, profile, provider, source_hint)
    era_range = _parse_album_era(era)
    if era_range is not None and kind != "artist":
        raise ValueError("Release-era browsing requires an artist")
    raw = client.command("music/item_by_uri", uri=_detail_uri(source, kind, item_id),
                         allow_update_metadata=False)
    selected = _detail_item(raw, source, kind, item_id)
    if not selected:
        raise MAError("Selected item could not be verified in this source")
    if kind == "artist":
        return _artist_detail(raw, selected, source, item_id, profile, provider, catalog,
                              era_range)
    if catalog:
        raise ValueError("Catalog selection is only supported for artists")
    result: dict[str, Any] = {"selected": selected, "album": None, "tracks": [],
                              "notice": "", "truncated": False}
    if kind == "album":
        album = selected
        album_id = item_id
        album_source = source
    else:
        raw_album = raw.get("album")
        if not isinstance(raw_album, dict):
            result["notice"] = "No album is identified for this song."
            return result
        # Search summaries may contain name-based synthetic album URIs.
        # Only full item metadata and exact same-source mappings may establish
        # the album identity. Never perform a title search to guess an edition.
        try:
            if source == "library":
                hints = {m.get("provider_instance") for m in
                         raw_album.get("provider_mappings") or []
                         if isinstance(m, dict) and m.get("provider_instance")}
                album_source, _, album_id = _detail_route(
                    raw_album.get("uri", ""), profile, provider,
                    next(iter(hints)) if len(hints) == 1 else "",
                )
            else:
                ids = {m["item_id"] for m in _detail_mappings(raw_album, source)}
                # A compact parent may omit mappings; verify its exact ID by
                # loading the album from the already verified track source.
                if not ids:
                    parent_uri = raw_album.get("uri", "")
                    match = re.fullmatch(
                        r"([a-zA-Z0-9_-]+)://album/([a-zA-Z0-9._-]{1,160})",
                        parent_uri if isinstance(parent_uri, str) else "",
                    )
                    if match and match[1] in (source, source.split("--")[0]):
                        ids.add(match[2])
                if len(ids) != 1:
                    raise ValueError("Album source is unverified")
                album_source, album_id = source, next(iter(ids))
            if raw_album.get("media_type") != "album":
                raise ValueError("Parent is not an album")
            album = _detail_item(raw_album, album_source, "album", album_id)
            if not album:
                # Library track album may be a compact ItemMapping; fetch full.
                raw_album = client.command("music/item_by_uri",
                                           uri=_detail_uri(album_source, "album", album_id),
                                           allow_update_metadata=False)
                album = _detail_item(raw_album, album_source, "album", album_id)
            if not album:
                raise ValueError("Album identity is unverified")
        except (MAError, ValueError, TimeoutError, OSError):
            result["notice"] = "The song is identified, but its exact album could not be verified."
            return result
    result["album"] = album
    try:
        raw_tracks = client.command("music/albums/album_tracks", item_id=album_id,
                                    provider_instance_id_or_domain=album_source,
                                    in_library_only=False)
        if not isinstance(raw_tracks, list):
            raise MAError("Unexpected track list")
        tracks = []
        seen = set()
        omitted = False
        for raw_track in raw_tracks[:200]:
            track = _detail_item(raw_track, album_source, "track")
            if not track:
                omitted = True
                continue
            if album_source != "library":
                parent = raw_track.get("album")
                # The upstream album controller can merge library/provider
                # editions. Reject tracks without proof of this album edition.
                if not isinstance(parent, dict):
                    omitted = True
                    continue
                parent_uri = parent.get("uri")
                native_parent = parent_uri in (
                    _detail_uri(album_source, "album", album_id),
                    _detail_uri(album_source.split("--")[0], "album", album_id),
                )
                mapped_parent = any(m["item_id"] == album_id
                                    for m in _detail_mappings(parent, album_source))
                if not (native_parent or mapped_parent):
                    omitted = True
                    continue
            if track["uri"] not in seen:
                tracks.append(track)
                seen.add(track["uri"])
        result["tracks"] = tracks
        result["truncated"] = len(raw_tracks) > 200
        if omitted:
            result["notice"] = "Some tracks could not be verified for this source or album edition."
        elif not tracks:
            result["notice"] = "No album tracks were returned."
    except (MAError, ValueError, TimeoutError, OSError):
        result["notice"] = "Album track list unavailable. Try again later."
    return result



def _artist_detail(raw: dict[str, Any], selected: dict[str, Any], source: str,
                   item_id: str, profile: str, provider: str,
                   catalog: str, era: tuple[int, int] | None = None) -> dict[str, Any]:
    """Browse native artist relations, never another name-based search."""
    anchor = _detail_uri(source, "artist", item_id)
    choices = [{
        "uri": anchor, "source": source, "label": "Saved library" if source == "library"
        else _artist_source_label(source),
    }]
    for owner, instances in FAVORITE_ACCOUNT_INSTANCES.items():
        if profile not in ("all", owner):
            continue
        for instance in instances:
            if instance == source:
                continue
            ids = {m["item_id"] for m in _detail_mappings(raw, instance)
                   if m.get("available") is True}
            if len(ids) != 1:
                continue
            uri = _detail_uri(instance, "artist", next(iter(ids)))
            try:
                _detail_route(uri, profile, provider)
            except ValueError:
                continue
            choices.append({"uri": uri, "source": instance,
                            "label": _artist_source_label(instance)})
    if era is not None and source == "library" and len(choices) > 1 and not catalog:
        return {"selected": selected, "catalog": None, "catalog_choices": choices,
                "albums": [], "top_tracks": [], "section_states": {},
                "era": {"from": era[0], "to": era[1], "choose_source": True},
                "catalog_completeness_unverified": True}
    # Everyone may browse an explicitly mapped catalog rather than being
    # trapped in a two-album saved library. Keep the selected source visible.
    chosen = catalog or (choices[1]["uri"] if source == "library" and len(choices) > 1
                         else anchor)
    choice = next((c for c in choices if c["uri"] == chosen), None)
    if choice is None:
        raise ValueError("Artist catalog is not linked to the selected identity")
    listing_source, _, listing_id = _detail_route(chosen, profile, provider)
    result: dict[str, Any] = {
        "selected": selected, "catalog": choice, "catalog_choices": choices,
        "albums": [], "top_tracks": [], "section_states": {},
        "tracks_label": "Saved songs" if listing_source == "library" else "Top songs",
        "catalog_completeness_unverified": True,
    }
    listings = (
        ("albums", "album", "artist_albums", 200),
        ("top_tracks", "track", "artist_tracks" if listing_source == "library"
         else "top_tracks", 50),
    )
    if era is not None:
        listings = listings[:1]
    for key, kind, command, limit in listings:
        try:
            items = client.command(
                "music/artists/" + command, item_id=listing_id,
                provider_instance_id_or_domain=listing_source,
            )
            if not isinstance(items, list):
                raise MAError("Unexpected artist listing")
            seen: set[str] = set()
            omitted = False
            for item in items[:limit]:
                # The native artist relation is the authority for association.
                # Some Apple credits have name-based pseudo-URIs; never use
                # those to resolve an artist or substitute another account.
                entry = _detail_item(item, listing_source, kind)
                if not entry or (listing_source == "library" and
                                 not entry["uri"].startswith("library://")):
                    omitted = True
                    continue
                if entry["uri"] not in seen:
                    result[key].append(entry)
                    seen.add(entry["uri"])
            result["section_states"][key] = (
                "limited" if omitted or len(items) > limit else
                "returned" if result[key] else "empty_or_unconfirmed"
            )
        except (MAError, TimeoutError, ValueError, OSError):
            result["section_states"][key] = "request_failed"
    if era is not None:
        _filter_era_albums(result, era)
    return result


def _artist_source_label(source: str) -> str:
    service = {"apple_music": "Apple Music", "spotify": "Spotify"}.get(
        source.split("--")[0], "Catalog"
    )
    owner = next((name for name, instances in FAVORITE_ACCOUNT_INSTANCES.items()
                  if source in instances), "")
    return f"{service} · {owner.title()}" if owner else service


def _song_relation_anchor(raw: dict[str, Any], source: str) -> dict[str, str] | None:
    """Resolve only an actual credited artist, never a guessed catalog name."""
    credits = raw.get("artists")
    if not isinstance(credits, list) or len(credits) != 1:
        return None
    credit = credits[0]
    if not isinstance(credit, dict):
        return None
    name = credit.get("name")
    uri = credit.get("uri")
    if not isinstance(name, str) or not name.strip() or not isinstance(uri, str):
        return None
    prefix = source.split("--")[0]
    native = re.fullmatch(r"([a-zA-Z0-9_-]+)://artist/([0-9]+)", uri)
    if not native:
        return None
    scheme, ident = native.groups()
    if scheme == "library":
        # MA resolves native tracks' artist credits to library equivalents.
        # Read only this exact linked artist, solely to verify one native ID.
        # Never search the shared library or treat it as account ownership.
        linked = client.command("music/item_by_uri", uri=uri, allow_update_metadata=False)
        if (not isinstance(linked, dict) or linked.get("uri") != uri
                or linked.get("media_type") != "artist"
                or canonical(linked.get("name")) != canonical(name)):
            return None
        ids = {m["item_id"] for m in _detail_mappings(linked, source)
               if m.get("available") is True and m["item_id"].isdecimal()}
        if len(ids) != 1:
            return None
        ident = next(iter(ids))
    elif scheme not in (prefix, source):
        return None
    return {"uri": _detail_uri(source, "artist", ident), "name": name}


def _discovery_title_key(item: dict[str, Any]) -> tuple[str, tuple[str, ...]] | None:
    """Diversity filter, not a recording identity or playback substitution."""
    name = canonical(item.get("name"))
    artists = tuple(sorted({canonical(a.get("name")) for a in item.get("artists", [])
                            if isinstance(a, dict) and a.get("name")}))
    return (name, artists) if name and artists else None


def _discovery_title_token(item: dict[str, Any]) -> str:
    # Ignore spacing variants for supplemental suggestion diversity only.
    return canonical(item.get("name")).replace(" ", "")


def _song_seasonal(raw: dict[str, Any]) -> bool:
    album = raw.get("album")
    return seasonal_context(str(raw.get("name") or ""), _plan_genre_labels(raw),
                            str(album.get("name") or "") if isinstance(album, dict) else "")


def _expand_related_songs(result: dict[str, Any], raw: dict[str, Any],
                          source: str, chosen: str, deadline: float) -> None:
    """Offer a separate artist-based discovery path when track results are sparse."""
    result["related_tracks"] = []
    result["related_sections"] = []
    result["related_anchor"] = None
    result["related_status"] = "not_needed"
    if not source.startswith("apple_music--"):
        result["related_status"] = "unsupported"
        return
    if len(result["tracks"]) >= 8:
        return
    result["related_status"] = "unverified_artist"
    if time.monotonic() >= deadline:
        result["related_status"] = "limited"
        return
    try:
        anchor = _song_relation_anchor(raw, source)
        if not anchor:
            return
        result["related_anchor"] = anchor
        if time.monotonic() >= deadline:
            result["related_status"] = "limited"
            return
        artists = client.command(
            "music/artists/similar_artists",
            item_id=anchor["uri"].rsplit("/", 1)[-1],
            provider_instance_id_or_domain=source,
            provider_filter=source, limit=25,
        )
        if not isinstance(artists, list):
            raise MAError("Unexpected song-artist relation listing")
    except (MAError, TimeoutError, ValueError, OSError):
        result["related_status"] = "request_failed"
        return
    seed_genres = _plan_genre_labels(raw)
    seed_seasonal = _song_seasonal(raw)
    related = []
    seen_artists = {anchor["uri"]}
    for row in artists[:25]:
        entry = _detail_item(row, source, "artist")
        if (not entry or entry["search_availability"] != "reported_available"
                or not entry["uri"].rsplit("/", 1)[-1].isdecimal()
                or not entry.get("name") or entry["uri"] in seen_artists):
            continue
        seen_artists.add(entry["uri"])
        related.append(entry)
        entry["native_genres"] = _plan_genre_labels(row)
    related.sort(key=lambda a: genre_affinity(seed_genres, a["native_genres"]), reverse=True)
    related = related[:4]

    # Top-track listings are a native artist relation, not acoustic similarity.
    # The upstream controller can resolve rows to library equivalents. Only
    # accept one verified mapping to the selected account, retaining its URI.
    seen = {chosen, result["selected"]["uri"], *(i["uri"] for i in result["tracks"])}
    # For discovery only, avoid repeated compositions/title variants even
    # when different artists or credit aliases prevent identity comparison.
    # Do not merge these recordings or change any direct result.
    titles = {_discovery_title_token(item) for item in [result["selected"], *result["tracks"]]}
    groups = []
    for artist in related:
        provenance = {"uri": artist["uri"], "name": artist["name"]}
        section = {**provenance, "status": "skipped_budget", "count": 0,
                   "seasonal_excluded": 0, "repeated_title_excluded": 0}
        result["related_sections"].append(section)
        if time.monotonic() >= deadline:
            continue
        try:
            rows = client.command(
                "music/artists/top_tracks",
                item_id=artist["uri"].rsplit("/", 1)[-1],
                provider_instance_id_or_domain=source, provider_filter=source,
            )
            if not isinstance(rows, list):
                raise MAError("Unexpected related artist song listing")
            group = []
            candidates = []
            for row in rows[:50]:
                track = _detail_item(row, source, "track")
                if (not track or track["search_availability"] != "reported_available"
                        or not _discovery_title_key(track) or track["uri"] in seen):
                    continue
                labels = _plan_genre_labels(row)
                seasonal = _song_seasonal(row)
                if not seed_seasonal and seasonal:
                    section["seasonal_excluded"] += 1
                    continue
                affinity = genre_affinity(seed_genres, labels)
                candidates.append((seed_seasonal and seasonal, affinity, track))
            candidates.sort(key=lambda pair: pair[:2], reverse=True)
            for seasonal_match, affinity, track in candidates:
                title = _discovery_title_token(track)
                if title in titles or track["uri"] in seen:
                    section["repeated_title_excluded"] += 1
                    continue
                group.append({**track, "recommendation_artist": provenance,
                              "recommendation_genre_overlap": affinity == 2,
                              "recommendation_seasonal_match": seasonal_match})
                seen.add(track["uri"])
                titles.add(title)
                if len(group) == 3:
                    break
            groups.append(group)
            section["count"] = len(group)
            section["status"] = "returned" if group else "empty_or_unconfirmed"
        except (MAError, TimeoutError, ValueError, OSError):
            section["status"] = "request_failed"
    # Interleave top songs by artist so a single performer does not dominate.
    interleaved = [entry for row in zip_longest(*groups) for entry in row if entry is not None]
    # Favor shared genre metadata while keeping round-robin order on ties.
    result["related_tracks"] = sorted(
        interleaved, key=lambda entry: (entry["recommendation_seasonal_match"],
                                        entry["recommendation_genre_overlap"]), reverse=True,
    )
    states = {s["status"] for s in result["related_sections"]}
    result["related_status"] = (
        "limited" if states & {"skipped_budget", "request_failed"} and result["related_tracks"]
        else "request_failed" if states == {"request_failed"}
        else "limited" if "skipped_budget" in states
        else "returned" if result["related_tracks"] else "empty_or_unconfirmed"
    )


def search_discovery(uri: str, profile: str = "all", provider: str = "all",
                     source_hint: str = "", catalog: str = "") -> dict[str, Any]:
    """Read native artist or track relationships; never modify a queue."""
    source, kind, item_id = _detail_route(uri, profile, provider, source_hint)
    if kind not in ("track", "artist"):
        raise ValueError("Discovery requires an exact song or artist")
    result_key = "tracks" if kind == "track" else "artists"
    raw = client.command("music/item_by_uri", uri=_detail_uri(source, kind, item_id),
                         allow_update_metadata=False)
    selected = _detail_item(raw, source, kind, item_id)
    if not selected:
        raise MAError("Selected item could not be verified in this source")
    choices = []
    if source != "library":
        choices.append({"uri": selected["uri"], "label": _artist_source_label(source)})
    else:
        # Never ask MA for library-seeded recommendations: it can choose
        # a provider automatically. Require an explicit, verified native seed.
        for owner, instances in FAVORITE_ACCOUNT_INSTANCES.items():
            if profile not in ("all", owner):
                continue
            for instance in instances:
                ids = {m["item_id"] for m in _detail_mappings(raw, instance)
                       if m.get("available") is True}
                if len(ids) != 1:
                    continue
                candidate = _detail_uri(instance, kind, next(iter(ids)))
                try:
                    _detail_route(candidate, profile, provider)
                except ValueError:
                    continue
                choices.append({"uri": candidate, "label": _artist_source_label(instance)})
    result: dict[str, Any] = {"selected": selected, "catalog_choices": choices,
                              "catalog": None, result_key: [], "status": "choose_source"}
    if not choices:
        result["status"] = "no_verified_source"
        if catalog:
            raise ValueError("Discovery source is not linked to this item")
        return result
    if source == "library" and not catalog:
        return result
    chosen = catalog or choices[0]["uri"]
    choice = next((c for c in choices if c["uri"] == chosen), None)
    if choice is None:
        raise ValueError("Discovery source is not linked to this item")
    listing_source, _, listing_id = _detail_route(chosen, profile, provider)
    result["catalog"] = choice
    # Spotify's MA provider does not expose similar artists. Do not
    # convert this into a speculative name search or a different account.
    if kind == "artist" and listing_source.split("--")[0] == "spotify":
        result["status"] = "unsupported"
        return result
    deadline = time.monotonic() + 10
    try:
        command = ("music/tracks/similar_tracks" if kind == "track"
                   else "music/artists/similar_artists")
        args = {"item_id": listing_id, "provider_instance_id_or_domain": listing_source,
                "limit": 25}
        if kind == "artist":
            args["provider_filter"] = listing_source
        else:
            # MA prefers this instance but can internally fall back to mapped
            # providers. Only accept results mapped to the chosen catalog.
            args["preferred_provider_instances"] = [listing_source]
            args["allow_lookup"] = False
        items = client.command(command, **args)
        if not isinstance(items, list):
            raise MAError("Unexpected discovery listing")
        seen = {chosen}
        omitted = len(items) > 25
        for raw_item in items[:25]:
            entry = _detail_item(raw_item, listing_source, kind)
            if not entry or entry["search_availability"] == "reported_unavailable":
                omitted = True
                continue
            if entry["uri"] not in seen:
                result[result_key].append(entry)
                seen.add(entry["uri"])
        result["status"] = ("limited" if omitted else "returned" if result[result_key]
                            else "empty_or_unconfirmed")
    except (MAError, TimeoutError, ValueError, OSError):
        result["status"] = "request_failed"
    if kind == "track":
        _expand_related_songs(result, raw, listing_source, chosen, deadline)
    return result


def _plan_native_item(raw: Any, source: str, kind: str) -> dict[str, Any] | None:
    entry = _detail_item(raw, source, kind)
    if not entry or not entry.get("name") or entry["search_availability"] == "reported_unavailable":
        return None
    if kind == "artist" and is_name_only_apple_artist(entry):
        return None
    ident = entry["uri"].split(f"/{kind}/", 1)[-1]
    if raw.get("uri") not in (entry["uri"], _detail_uri(source.split("--")[0], kind, ident)):
        return None
    return entry


def _plan_genre_labels(raw: dict[str, Any]) -> list[str]:
    metadata = raw.get("metadata")
    if not isinstance(metadata, dict) or not isinstance(metadata.get("genres"), list):
        return []
    return [g.strip() for g in metadata["genres"][:30]
            if isinstance(g, str) and 0 < len(g.strip()) <= 160]


def _plan_tracks_from_albums(albums: list[dict[str, Any]], source: str,
                             plan: dict[str, Any], deadline: float,
                             section: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    """Read at most two verified album editions per related artist."""
    tracks = []
    limited = len(albums) > 2
    section["album_lists_read"] = 0
    section["album_lists_failed"] = 0
    for album in albums[:2]:
        if time.monotonic() >= deadline:
            limited = True
            break
        album_id = album["uri"].rsplit("/", 1)[-1]
        try:
            rows = client.command(
                "music/albums/album_tracks", item_id=album_id,
                provider_instance_id_or_domain=source, in_library_only=False,
            )
            if not isinstance(rows, list):
                raise MAError("Unexpected related album track list")
            section["album_lists_read"] += 1
            limited = limited or len(rows) > 10
            for raw in rows[:10]:
                entry = _detail_item(raw, source, "track")
                if not entry or entry["search_availability"] == "reported_unavailable":
                    limited = True
                    continue
                parent = raw.get("album")
                if not isinstance(parent, dict):
                    limited = True
                    continue
                native_parent = parent.get("uri") in (
                    album["uri"], _detail_uri(source.split("--")[0], "album", album_id),
                )
                mapped_parent = any(m["item_id"] == album_id
                                    for m in _detail_mappings(parent, source))
                if not (native_parent or mapped_parent):
                    limited = True
                    continue
                evidence = plan_album_evidence(
                    plan, _plan_genre_labels(raw), album.get("year"), related=True,
                )
                for match in evidence["matched"]:
                    if match["kind"] == "era":
                        match["origin"] = "album_release_year"
                entry["plan_evidence"] = evidence
                entry["plan_album"] = {
                    "uri": album["uri"], "name": album["name"], "year": album.get("year"),
                }
                tracks.append(entry)
        except (MAError, TimeoutError, ValueError, OSError):
            section["album_lists_failed"] += 1
            limited = True
    return tracks, limited


def _plan_related_albums(result: dict[str, Any], source: str, seed: str,
                         profile: str, provider: str, deadline: float) -> None:
    """Native seed relation, bounded album listings and optional verified tracks."""
    plan = result["plan"]
    track_route = plan["route"] == "related_tracks"
    seed_source, kind, _ = _detail_route(seed, profile, provider)
    if seed_source != source or kind != "artist":
        raise ValueError("Seed must be an exact artist in the selected source")
    discovery = search_discovery(seed, profile, provider)
    result["selected"] = discovery["selected"]
    result["relation_status"] = discovery["status"]
    result["status"] = discovery["status"]
    artists = discovery.get("artists", [])
    result["artists"] = artists
    result["limited"] = discovery["status"] == "limited" or len(artists) > 3
    if not artists:
        return
    entries: dict[str, dict[str, Any]] = {}
    era = plan["era"]
    for artist in artists[:3]:
        section = {"uri": artist["uri"], "name": artist["name"], "status": "skipped_budget",
                   "scanned": 0, "count": 0, "unknown_year": 0, "outside_era": 0,
                   "other_release": 0}
        result["sections"].append(section)
        if time.monotonic() >= deadline:
            result["limited"] = True
            continue
        _, _, ident = _detail_route(artist["uri"], profile, provider)
        try:
            rows = client.command("music/artists/artist_albums", item_id=ident,
                                  provider_instance_id_or_domain=source)
            if not isinstance(rows, list):
                raise MAError("Unexpected related artist album listing")
            omitted = len(rows) > 100
            candidates = []
            seen: set[str] = set()
            for raw in rows[:100]:
                entry = _plan_native_item(raw, source, "album")
                if not entry:
                    omitted = True
                    continue
                if entry["uri"] in seen:
                    continue
                seen.add(entry["uri"])
                entry["native_genres"] = _plan_genre_labels(raw)
                candidates.append(entry)
            section["scanned"] = len(candidates)
            if era:
                filtered = {"albums": candidates}
                _filter_era_albums(filtered, (era["from"], era["to"]))
                candidates = filtered["albums"]
                for key in ("unknown_year", "outside_era", "other_release"):
                    section[key] = filtered["era"][key]
            if track_route:
                candidates, track_limited = _plan_tracks_from_albums(
                    candidates, source, plan, deadline, section,
                )
                omitted = omitted or track_limited
            for entry in candidates:
                if not track_route:
                    entry["plan_evidence"] = plan_album_evidence(
                        plan, entry["native_genres"], entry.get("year"), related=True,
                    )
                existing = entries.setdefault(entry["uri"], {**entry, "related_artists": []})
                existing["related_artists"].append({"uri": artist["uri"], "name": artist["name"]})
            section["count"] = len(candidates)
            section["status"] = ("limited" if omitted else
                                 "returned" if candidates else "empty_or_unconfirmed")
            result["limited"] = result["limited"] or omitted
        except (MAError, TimeoutError, ValueError, OSError):
            section["status"] = "request_failed"
            result["limited"] = True
    ranked = sorted(entries.values(), key=plan_album_rank, reverse=True)
    result["unique_count"] = len(ranked)
    result["items"] = ranked[:60]
    result["limited"] = result["limited"] or len(ranked) > 60
    if result["sections"] and all(s["status"] == "request_failed" for s in result["sections"]):
        result["status"] = "request_failed"
    else:
        result["status"] = ("limited" if result["limited"] else
                            "returned" if ranked else "empty_or_unconfirmed")


def _plan_catalog_terms(plan: dict[str, Any], source: str) -> list[str]:
    genre = next((f["concept"] for f in plan["facets"] if f["kind"] == "genre"), None)
    genre = genre or " ".join(f["concept"] for f in plan["facets"])
    era = plan["era"]
    period = str(era["from"]) + ("s" if era["to"] != era["from"] else "")
    # Spotify's documented year field applies to albums; genre: does not.
    # MA 2.10.15 passes these terms through to the provider search.
    if source.startswith("spotify--"):
        year = str(era["from"]) if era["from"] == era["to"] else (
            f"{era['from']}-{era['to']}"
        )
        first = f"{genre} year:{year}"
    else:
        first = f"{genre} albums {period}"
    return [first, f"{genre} {period}", genre]


def _plan_catalog_albums(result: dict[str, Any], source: str, deadline: float) -> None:
    """Existing compound genre/era route shares native catalog retrieval."""
    _plan_catalog_items(result, source, deadline, "albums")


def _plan_catalog_items(result: dict[str, Any], source: str,
                        deadline: float, kind: str) -> None:
    """Bounded exact-account media retrieval; metadata, not phrases, is evidence."""
    plan = result["plan"]
    era = plan["era"]
    genre = next((f["concept"] for f in plan["facets"] if f["kind"] == "genre"), None)
    genre = genre or " ".join(f["concept"] for f in plan["facets"])
    label = {"artists": "artists", "albums": "albums", "tracks": "songs"}[kind]
    media_type = kind[:-1]
    terms = _plan_catalog_terms(plan, source) if era else [f"{genre} {label}", genre]
    catalog: dict[str, Any] = {
        "sections": [], "unique_count": 0, "returned_count": 0,
        "account_catalog_may_be_incomplete": True,
    }
    result["catalog"] = catalog
    by_uri: dict[str, dict[str, Any]] = {}
    completed = 0
    for term in terms:
        section = {"query": term, "status": "skipped_budget", "scanned": 0, "count": 0,
                   "unknown_year": 0, "outside_era": 0, "other_release": 0}
        catalog["sections"].append(section)
        if time.monotonic() >= deadline:
            result["limited"] = True
            continue
        try:
            raw = client.command("music/search", search_query=term, media_types=[media_type],
                                 providers=[source], limit=20)
            if not isinstance(raw, dict) or not isinstance(raw.get(kind), list):
                raise MAError("Unexpected native catalog response")
            rows = raw[kind]
            omitted = len(rows) >= 20
            candidates = []
            seen: set[str] = set()
            for row in rows[:20]:
                entry = _plan_native_item(row, source, media_type)
                if not entry:
                    omitted = True
                    continue
                if entry["uri"] in seen:
                    continue
                seen.add(entry["uri"])
                entry["native_genres"] = _plan_genre_labels(row)
                candidates.append(entry)
            section["scanned"] = len(candidates)
            if era:
                filtered = {"albums": candidates}
                _filter_era_albums(filtered, (era["from"], era["to"]))
                for key in ("unknown_year", "outside_era", "other_release"):
                    section[key] = filtered["era"][key]
                candidates = filtered["albums"]
            for entry in candidates:
                entry["plan_evidence"] = plan_album_evidence(
                    plan, entry["native_genres"], entry.get("year"), related=False,
                )
                existing = by_uri.setdefault(entry["uri"], {**entry, "catalog_queries": []})
                existing["catalog_queries"].append(term)
            section["count"] = len(candidates)
            section["status"] = ("limited" if omitted else
                                 "returned" if section["count"] else "empty_or_unconfirmed")
            result["limited"] = result["limited"] or omitted
            completed += 1
        except (MAError, TimeoutError, ValueError, OSError):
            section["status"] = "request_failed"
            result["limited"] = True
    ranked = sorted(by_uri.values(), key=plan_album_rank, reverse=True)
    result["items"] = ranked
    result["unique_count"] = catalog["unique_count"] = catalog["returned_count"] = len(ranked)
    if not completed and all(s["status"] == "request_failed" for s in catalog["sections"]):
        result["status"] = "request_failed"
    else:
        result["status"] = ("limited" if result["limited"] else
                            "returned" if ranked else "empty_or_unconfirmed")


def _plan_seed_credit_items(raw: dict[str, Any], source: str,
                            kind: str) -> list[dict[str, Any]]:
    """Use same-source album/track credits as ranking hints, never identities."""
    rows = raw.get(kind + "s")
    if not isinstance(rows, list):
        return []
    prefixes = (source + "://artist/", source.split("--")[0] + "://artist/")
    entries = []
    for row in rows[:20]:
        entry = _plan_native_item(row, source, kind)
        if not entry:
            continue
        # A scoped native media record can supply a weak name-only credit.
        # Reject explicitly foreign or library credits rather than letting
        # the ordinary ranker normalize away their account distinction.
        entry["artists"] = [
            credit for credit in entry.get("artists", [])
            if isinstance(credit.get("name"), str) and credit["name"].strip()
            and (credit.get("uri") in (None, "") or
                 (isinstance(credit["uri"], str) and credit["uri"].startswith(prefixes)))
        ]
        entries.append(entry)
    return entries


def search_plan(query: str, profile: str = "all", provider: str = "all",
                source: str = "", seed: str = "", library: bool = False,
                genre_id: str = "", playlists: bool = False) -> dict[str, Any]:
    """Plan a compound request, executing only explicitly selected evidence paths."""
    query = query.strip()
    if not query or len(query) > 160:
        raise ValueError("Compound search requires 1–160 characters")
    if profile not in ("all", *FAVORITE_ACCOUNT_INSTANCES):
        raise ValueError("Unknown search profile")
    if provider not in ("all", "apple", "spotify"):
        raise ValueError("Unknown search provider")
    plan = interpret_plan(query)
    domains = {"all": {"apple_music", "spotify"}, "apple": {"apple_music"},
               "spotify": {"spotify"}}[provider]
    sources = [{"id": instance, "label": _artist_source_label(instance),
                "supported": instance.startswith("apple_music--")}
               for owner, instances in FAVORITE_ACCOUNT_INSTANCES.items()
               if profile in ("all", owner)
               for instance in instances if instance.split("--")[0] in domains]
    result: dict[str, Any] = {
        "query": query, "plan": plan, "profile": profile, "provider": provider,
        "status": "unsupported", "source": None, "sources": [], "seeds": [],
        "selected": None, "artists": [], "sections": [], "items": [],
        "limited": False, "unique_count": 0, "genre": None, "catalog": None,
        "library_supported": profile == provider == "all", "playlist_mode": playlists,
    }
    if playlists and (plan["route"] != "library_genre_era" or not source or seed
                      or library or genre_id):
        raise ValueError("Context playlists require one explicit native era-plan source")
    if plan["state"] != "structured":
        return result
    if plan["route"] == "library_genre_era":
        result["library_supported"] = result["library_supported"] and any(
            f["kind"] == "genre" for f in plan["facets"]
        )
        if seed or (library and source) or (genre_id and not library):
            raise ValueError("Choose either a native album catalog or the shared library")
        result["sources"] = [{**s, "supported": True} for s in sources]
        if source:
            choice = next((s for s in result["sources"] if s["id"] == source), None)
            if choice is None:
                raise ValueError("Compound discovery source outside selected account or service")
            result["source"] = choice
            if playlists:
                result["semantic"] = {"state": "structured", "facets": plan["facets"],
                                      "era": plan["era"]}
                _search_curated_catalog(result, source, query, time.monotonic() + 10,
                                        _era_playlist_terms(query, plan))
                result["unique_count"] = len(result["items"])
            else:
                _plan_catalog_albums(result, source, time.monotonic() + 10)
            return result
        if not library:
            result["status"] = ("choose_library" if result["library_supported"] else
                                "choose_source" if sources else "scope_unsupported")
            return result
        if not result["library_supported"]:
            result["status"] = "scope_unsupported"
            return result
        facet = next(f for f in plan["facets"] if f["kind"] == "genre")
        era = plan["era"]
        data = search_genre(facet["concept"], profile, provider, "albums", genre_id,
                            f"{era['from']}-{era['to']}")
        result["genre"] = data
        result["status"] = data["status"]
        result["limited"] = data["limited"]
        for entry in data["items"]:
            selected_name = data["selected"]["name"]
            evidence = plan_album_evidence(plan, [selected_name], entry.get("year"), False)
            for match in evidence["matched"] + evidence["supporting"]:
                if match["kind"] in ("genre", "genre_family"):
                    match["origin"] = "library_taxonomy"
            result["items"].append({**entry, "plan_evidence": evidence})
        result["unique_count"] = len(result["items"])
        return result
    if library or genre_id or (seed and not source):
        raise ValueError("Related albums require an explicit artist source")
    result["sources"] = sources
    result["status"] = "choose_source" if sources else "scope_unsupported"
    if not source:
        return result
    choice = next((s for s in sources if s["id"] == source), None)
    if choice is None:
        raise ValueError("Compound discovery source outside selected account or service")
    result["source"] = choice
    if not choice["supported"]:
        result["status"] = "relation_unsupported"
        return result
    deadline = time.monotonic() + 10
    if seed:
        _plan_related_albums(result, source, seed, profile, provider, deadline)
        return result
    try:
        # Global MA search suppresses library-mapped artist identities. Restore
        # only explicitly available mappings for the selected native instance.
        raw = client.command("music/search", search_query=plan["artist"],
                             media_types=["artist", "album", "track"],
                             limit=20, providers=["library", source])
        if not isinstance(raw, dict) or not isinstance(raw.get("artists"), list):
            raise MAError("Unexpected artist seed response")
        rows = raw["artists"]
        result["limited"] = len(rows) >= 20
        by_uri: dict[str, dict[str, Any]] = {}
        for row in rows[:20]:
            entry = _plan_native_item(row, source, "artist")
            linked = (isinstance(row, dict)
                      and bool(re.fullmatch(r"library://artist/[0-9]+", str(row.get("uri", ""))))
                      and any(m.get("available") is True for m in _detail_mappings(row, source)))
            if not entry and linked:
                entry = _detail_item(row, source, "artist")
            if not entry or not entry.get("name"):
                result["limited"] = True
                continue
            existing = by_uri.setdefault(entry["uri"], entry)
            if linked:
                existing["seed_library_mapping"] = True
        # Reuse the established Search 2.0 name/credit relevance rules.
        # Preserve linked library evidence as a final stable tie-break.
        # Only exact-source native media can contribute ranking credits;
        # no automatic seed selection, correction or new provider call.
        ranked = rank(plan["artist"], {
            "artists": sorted(by_uri.values(),
                              key=lambda x: bool(x.get("seed_library_mapping")), reverse=True),
            "albums": _plan_seed_credit_items(raw, source, "album"),
            "tracks": _plan_seed_credit_items(raw, source, "track"),
        }, 20, allow_correction=False)
        result["seeds"] = ranked["artists"]
        result["status"] = "choose_seed" if result["seeds"] else "empty_or_unconfirmed"
    except (MAError, TimeoutError, ValueError, OSError):
        result["status"] = "request_failed"
    return result


def _normalize_search_candidates(
    raw: Any, profile: str, provider: str, providers: list[str], domains: set[str],
    *, library_preview: bool = False, include_library: bool = True,
) -> tuple[dict[str, list[dict[str, Any]]], int]:
    """Normalize original candidates with the same exact-account rules for every path."""
    if not isinstance(raw, dict):
        raise MAError("Unexpected search response")
    kinds = ("artists", "albums", "tracks", "playlists", "radio")
    result: dict[str, list[dict[str, Any]]] = {kind: [] for kind in kinds}
    scope_filtered = 0
    for kind in kinds:
        for item in raw.get(kind, []):
            if not isinstance(item, dict):
                continue
            if not str(item.get("uri", "")).startswith("library://"):
                if not library_preview:
                    scoped = _scoped_native_search_item(item, kind, profile, providers, domains)
                    if scoped is None:
                        scope_filtered += 1
                        continue
                    normalized = _normalize_search_item(scoped)
                    if profile != "all":
                        instance = scoped["uri"].split("://", 1)[0]
                        normalized["provider_instances"] = [instance]
                        normalized["providers"] = [instance.split("--", 1)[0]]
                    result[kind].append(normalized)
                continue
            if not include_library:
                scope_filtered += 1
                continue
            normalized = _normalize_search_item(item)
            if profile == "all" and provider == "all":
                result[kind].append(normalized)
                continue
            # Merged library mappings cannot prove personal playlist or
            # favorite ownership. Only restore catalog identities here.
            if kind not in ("artists", "albums", "tracks"):
                continue
            for mapping in item.get("provider_mappings") or []:
                if not isinstance(mapping, dict) or mapping.get("available") is not True:
                    continue
                instance = mapping.get("provider_instance")
                domain = mapping.get("provider_domain")
                item_id = mapping.get("item_id")
                if not isinstance(instance, str) or not isinstance(item_id, str):
                    continue
                if not (instance in providers or (profile == "all" and domain in domains)):
                    continue
                scoped = dict(normalized)
                scoped["uri"] = f"{instance}://{kind[:-1]}/{item_id}"
                scoped["providers"] = [domain or instance.split("--")[0]]
                scoped["provider_instances"] = [instance]
                scoped["search_availability"] = "reported_available"
                scoped.pop("favorite", None)
                result[kind].append(scoped)
    return result, scope_filtered


def search_v2(query: str, provider: str = "all", limit: int = 40,
              profile: str = "all", *, library_preview: bool = False) -> dict[str, Any]:
    """Restore MA's library-suppressed catalog matches without widening account scope."""
    if profile not in ("all", *FAVORITE_ACCOUNT_INSTANCES):
        raise ValueError("Unknown search profile")
    if provider not in ("all", "apple", "spotify"):
        raise ValueError("Unknown search provider")
    domains = {"apple": {"apple_music"}, "spotify": {"spotify"},
               "all": {"apple_music", "spotify"}}[provider]
    providers = ([instance for instance in FAVORITE_ACCOUNT_INSTANCES[profile]
                  if instance.split("--")[0] in domains]
                 if profile != "all" else sorted(domains))
    kinds = ("artists", "albums", "tracks", "playlists", "radio")
    query = query.strip()
    if not query or len(query) > 160:
        raise ValueError("Search must contain 1–160 characters")
    if library_preview and (len(query) < 3 or re.match(r"^[a-z][a-z0-9+.-]*:", query, re.I)):
        return {**rank(query, {}, limit), "search_meta": {
            "engine": "2", "status": "results", "stage": "library",
            "upstream_calls": 0, "upstream_ms": 0,
        }}

    upstream_calls = 0
    upstream_ms = 0.0
    scope_filtered = 0
    reference_allowed = _search_reference_allowed(
        media_query(query)[1], profile, providers, domains,
    )

    def retrieve(term: str) -> dict[str, Any]:
        nonlocal upstream_calls, upstream_ms, scope_filtered
        if not providers or not reference_allowed:
            return {kind: [] for kind in kinds}
        # MA 2.10.15 suppresses mapped provider results even when the library
        # is omitted from the search. Explicitly include those library items.
        started = time.monotonic()
        upstream_calls += 1
        try:
            raw = client.command(
                "music/search", search_query=term,
                media_types=["artist", "album", "track", "playlist", "radio"],
                limit=limit, providers=["library"] if library_preview else ["library", *providers],
            )
        finally:
            upstream_ms += (time.monotonic() - started) * 1000
        result, filtered = _normalize_search_candidates(
            raw, profile, provider, providers, domains, library_preview=library_preview,
        )
        scope_filtered += filtered
        return result

    if library_preview:
        result = rank(query, retrieve(media_query(query)[1]), limit)
        result["search_meta"] = {"engine": "2", "status": "results", "stage": "library"}
    else:
        result = enhanced_search(query, retrieve, limit, (MAError, TimeoutError))
        result["search_meta"]["stage"] = "full"
    result["search_meta"].update({"upstream_calls": upstream_calls,
                                  "upstream_ms": round(upstream_ms)})
    if not reference_allowed:
        result["search_meta"]["reference_outside_scope"] = True
    if scope_filtered:
        result["search_meta"]["scope_filtered_count"] = scope_filtered
        result["search_meta"]["status"] = "partial"
    if profile != "all":
        # MA selects one streaming account per domain before instance filtering.
        # The returned catalog may be incomplete even when the HTTP call succeeds.
        result["search_meta"]["account_catalog_may_be_incomplete"] = True
    return result


PROGRESSIVE_SOURCES = ("library", "apple_music", "spotify")
PROGRESSIVE_KINDS = ("artists", "albums", "tracks", "playlists", "radio")


def _progressive_source_map(profile: str) -> dict[str, str]:
    if profile == "all":
        return {source: source for source in PROGRESSIVE_SOURCES}
    instances = FAVORITE_ACCOUNT_INSTANCES.get(profile, ())
    by_domain = {source.split("--", 1)[0]: source for source in instances}
    if len(instances) != 2 or set(by_domain) != {"apple_music", "spotify"}:
        return {}
    return {"library": "library", **by_domain}


def _progressive_allowed(query: str, provider: str, profile: str) -> bool:
    return (provider == "all" and bool(_progressive_source_map(profile))
            and 3 <= len(query) <= 160
            and not re.match(r"^[a-z][a-z0-9+._-]*:", query, re.I)
            and not _search_reference_source(media_query(query)[1]))


def _named_progressive_candidates(
    term: str, profile: str, source_map: dict[str, str], labels: list[str], limit: int,
) -> tuple[dict[str, Any], int]:
    """One exact-instance query (or the existing bounded aggregate fallback)."""
    native = [source_map[label] for label in labels if label != "library"]
    library_only = not native
    scoped = native or [source_map[label] for label in PROGRESSIVE_SOURCES[1:]]
    domains = {source.split("--", 1)[0] for source in scoped}
    raw = client.command(
        "music/search", search_query=term,
        media_types=["artist", "album", "track", "playlist", "radio"],
        limit=limit, providers=[source_map[label] for label in labels],
    )
    return _normalize_search_candidates(
        raw, profile, "all", scoped, domains, library_preview=library_only,
        include_library="library" in labels,
    )


def _shared_search_candidates(term: str, providers: list[str],
                              limit: int) -> dict[str, Any]:
    raw = client.command("music/search", search_query=term,
                         media_types=["artist", "album", "track", "playlist", "radio"],
                         limit=limit, providers=providers)
    if not isinstance(raw, dict):
        raise MAError("Unexpected search response")
    result: dict[str, Any] = {}
    for kind in PROGRESSIVE_KINDS:
        items = raw.get(kind, [])
        if not isinstance(items, list):
            raise MAError("Unexpected search category")
        result[kind] = []
        for item in items[:limit]:
            if not isinstance(item, dict):
                continue
            uri = item.get("uri", "")
            scheme = uri.split("://", 1)[0].split("--", 1)[0] if isinstance(uri, str) else ""
            if scheme in providers and "://" in uri:
                result[kind].append(_normalize_search_item(item))
    return result


def _merge_progressive_parts(parts: dict[str, dict[str, Any]]) -> dict[str, Any]:
    # Stable library / Apple / Spotify ordering regardless of arrival order.
    # Rank and consolidate once across original candidates, not ranked snapshots.
    return {
        kind: [item for row in zip_longest(
            *(parts[source].get(kind, []) for source in PROGRESSIVE_SOURCES if source in parts)
        ) for item in row if item is not None]
        for kind in PROGRESSIVE_KINDS
    }


def progressive_shared_search(query: str, emit: Callable[[dict[str, Any]], None],
                              limit: int = 40, *, profile: str = "all") -> dict[str, Any]:
    """Read-only shared or exact dual-account catalog with independent snapshots."""
    if not _progressive_allowed(query, "all", profile):
        raise ValueError("Progressive search requires ordinary dual-service catalog text")
    source_map = _progressive_source_map(profile)
    started = time.monotonic()
    _, search_term = media_query(query)
    parts: dict[str, dict[str, Any]] = {}
    states = dict.fromkeys(PROGRESSIVE_SOURCES, "pending")
    timings: dict[str, int] = {}
    fallback_calls = 0
    fallback_ms = 0
    scope_filtered = 0

    def retrieve(source: str) -> tuple[dict[str, Any] | None, int, int]:
        begin = time.monotonic()
        filtered = 0
        try:
            if profile == "all":
                data = _shared_search_candidates(search_term, [source], limit)
            else:
                data, filtered = _named_progressive_candidates(
                    search_term, profile, source_map, [source], limit,
                )
        except (MAError, TimeoutError, ValueError, OSError):
            data = None
        return data, round((time.monotonic() - begin) * 1000), filtered

    def snapshot(data: dict[str, Any], *, final: bool) -> dict[str, Any]:
        uncertain = bool(scope_filtered) or any(
            value in ("request_failed", "empty_or_unconfirmed") for value in states.values()
        )
        data["search_meta"] = {
            "engine": "2", "stage": "full" if final else "stream",
            "status": "partial" if uncertain or data.get("search_meta", {}).get("status")
            == "partial" else "results",
            "source_states": dict(states), "source_ms": dict(timings),
            "elapsed_ms": round((time.monotonic() - started) * 1000),
            "catalog_completeness_unverified": True,
            "fallback_calls": fallback_calls, "fallback_ms": fallback_ms,
        }
        if profile != "all":
            data["search_meta"]["account_catalog_may_be_incomplete"] = True
        if scope_filtered:
            data["search_meta"]["scope_filtered_count"] = scope_filtered
        return data

    def receive(source: str, outcome: tuple[dict[str, Any] | None, int, int]) -> None:
        nonlocal scope_filtered
        data, elapsed, filtered = outcome
        scope_filtered += filtered
        timings[source] = elapsed
        if data is None:
            states[source] = "request_failed"
        else:
            parts[source] = data
            states[source] = ("results_returned" if any(data.values()) else
                              "no_library_matches" if source == "library" else
                              "empty_or_unconfirmed")
        emit(snapshot(rank(query, _merge_progressive_parts(parts), limit), final=False))

    # One admitted progressive request, two catalog workers maximum. The
    # library starts first; no provider request is made for each keystroke.
    receive("library", retrieve("library"))
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="catalog-search") as pool:
        futures = {pool.submit(retrieve, source): source for source in PROGRESSIVE_SOURCES[1:]}
        for future in as_completed(futures):
            receive(futures[future], future.result())

    combined = _merge_progressive_parts(parts)
    if "request_failed" in states.values():
        return snapshot(rank(query, combined, limit), final=True)

    # Preserve the existing bounded alternative-query behavior, without
    # repeating the original aggregate query. Never retry a failed service.
    def fallback(term: str) -> dict[str, Any]:
        nonlocal fallback_calls, fallback_ms, scope_filtered
        if term == search_term:
            return combined
        fallback_calls += 1
        begin = time.monotonic()
        try:
            if profile == "all":
                return _shared_search_candidates(term, list(PROGRESSIVE_SOURCES), limit)
            data, filtered = _named_progressive_candidates(
                term, profile, source_map, list(PROGRESSIVE_SOURCES), limit,
            )
            scope_filtered += filtered
            return data
        finally:
            fallback_ms = round((time.monotonic() - begin) * 1000)

    final = enhanced_search(query, fallback, limit, (MAError, TimeoutError, OSError))
    return snapshot(final, final=True)


def cached_progressive_search(query: str, emit: Callable[[dict[str, Any]], None],
                              profile: str = "all") -> dict[str, Any]:
    return SEARCH_CACHE.get_or_load(
        ("progressive", query, "all", profile, 40),
        lambda: progressive_shared_search(query, emit, profile=profile),
    )


def cached_search_v2(query: str, provider: str = "all", limit: int = 40,
                     profile: str = "all") -> dict[str, Any]:
    """Do not share cache entries across query, profile, provider or limit."""
    key = (query, provider, profile, limit)
    return SEARCH_CACHE.get_or_load(
        key, lambda: search_v2(query, provider, limit, profile)
    )


def cached_library_preview(query: str, provider: str = "all",
                           profile: str = "all") -> dict[str, Any]:
    """One bounded library query, no remote fallback or cross-stage cache reuse."""
    return SEARCH_CACHE.get_or_load(
        ("library-preview", query, provider, profile, 8),
        lambda: search_v2(query, provider, 8, profile, library_preview=True),
    )


def resolve_sonos_artwork(players: list[dict[str, Any]]) -> None:
    """Replace inaccessible Sonos /getaa artwork with MA-searchable track art.

    Only enrich native Sonos sources, never change queue playback or other
    players. Search is bounded to one best matching track per unique song.
    """
    cache: dict[tuple[str, str], str | None] = {}
    for player in players:
        media = player.get("current_media")
        if not isinstance(media, dict):
            continue
        original = media.get("image_url")
        if not isinstance(original, str):
            continue
        parsed = urllib.parse.urlsplit(original)
        if parsed.port != 1400 or parsed.path != "/getaa":
            continue
        title, artist = media.get("title"), media.get("artist")
        if not isinstance(title, str) or not isinstance(artist, str) or not title or not artist:
            continue
        key = (title.casefold().strip(), artist.casefold().strip())
        if key not in cache:
            cache[key] = None
            try:
                matches = search(title + " " + artist, provider="apple", limit=8).get("tracks", [])
                for track in matches:
                    if str(track.get("name", "")).casefold().strip() != key[0]:
                        continue
                    artists = track.get("artists") or []
                    if not any(
                        str(a.get("name", "")).casefold().strip() == key[1]
                        for a in artists
                    ):
                        continue
                    image = track.get("image")
                    if isinstance(image, str) and image.startswith("https://"):
                        cache[key] = image
                        break
            except (MAError, ValueError, KeyError) as err:
                print("[family-music] Native artwork lookup unavailable: " + str(err), flush=True)
        if cache[key]:
            media["image_url"] = cache[key]


class ClientResponseDisconnected(Exception):
    """The downstream response socket closed or timed out while writing."""


class Handler(BaseHTTPRequestHandler):
    server_version = "FamilyMusic/0.1"

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(REQUEST_TIMEOUT_SECONDS)

    def handle_one_request(self) -> None:
        try:
            super().handle_one_request()
        except ClientResponseDisconnected:
            # The browser cannot receive another response. The endpoint's
            # finally blocks release all acquired slots; never retry a command.
            self.close_connection = True

    def end_headers(self) -> None:
        try:
            super().end_headers()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            raise ClientResponseDisconnected() from None

    def _write_response(self, body: bytes, *, flush: bool = False) -> None:
        try:
            self.wfile.write(body)
            if flush:
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            raise ClientResponseDisconnected() from None

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[family-music] {self.address_string()} - {fmt % args}", flush=True)

    def _send_json(self, value: Any, status: int = HTTPStatus.OK) -> None:
        body = _json_bytes(value)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("X-Family-Music-Version", APP_VERSION)
        if getattr(self, "request_id", None):
            self.send_header("X-Family-Music-Request-ID", self.request_id)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self._write_response(body)

    def _serve_artwork(self) -> None:
        """Retrieve image bytes only from the configured Music Assistant server.

        Never accept an arbitrary upstream URL: the caller supplies a relative
        image path, and the origin is always the trusted MA_URL.
        """
        from urllib.parse import urlsplit

        path = self._query().get("path", [""])[0]
        parsed = urlsplit(path)
        if (
            not path.startswith("/")
            or path.startswith("//")
            or parsed.scheme
            or parsed.netloc
            or not (
                parsed.path == "/getaa"
                if urllib.parse.urlsplit(self.path).path == "/api/sonos-artwork"
                else any(
                    parsed.path == prefix or parsed.path.startswith(prefix + "/")
                    for prefix in ("/imageproxy", "/api/imageproxy", "/api/image")
                )
            )
        ):
            self._send_json({"error": "invalid artwork path"}, HTTPStatus.BAD_REQUEST)
            return

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        origin = MA_URL
        headers = {"Authorization": f"Bearer {MA_TOKEN}"}
        if urllib.parse.urlsplit(self.path).path == "/api/sonos-artwork":
            host = self._query().get("host", [""])[0]
            permitted = {
                (player.get("device_info") or {}).get("ip_address")
                for player in get_players()
                if (player.get("device_info") or {}).get("manufacturer") == "SONOS"
            }
            if host not in permitted or not host or parsed.path != "/getaa":
                self._send_json(
                    {"error": "unrecognized Sonos artwork source"}, HTTPStatus.BAD_REQUEST
                )
                return
            origin = f"http://{host}:1400"
            headers = {}
        cache_key = origin + path
        now = time.monotonic()
        with ARTWORK_CACHE_LOCK:
            cached = ARTWORK_CACHE.get(cache_key)
            if cached and cached[0] > now:
                content_type, content = cached[1], cached[2]
            else:
                cached = None
        if cached is not None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "private, max-age=3600")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self._write_response(content)
            return
        request = urllib.request.Request(origin + path, headers=headers)
        try:
            with urllib.request.build_opener(NoRedirect).open(request, timeout=10) as response:
                content_type = response.headers.get("Content-Type", "").split(";")[0].lower()
                if content_type not in (
                    "image/jpeg", "image/png", "image/webp", "image/gif", "image/avif"
                ):
                    self._send_json(
                        {"error": "upstream did not return an image"}, HTTPStatus.BAD_GATEWAY
                    )
                    return
                content = response.read(5 * 1024 * 1024 + 1)
                if len(content) > 5 * 1024 * 1024:
                    self._send_json({"error": "artwork exceeds size limit"}, HTTPStatus.BAD_GATEWAY)
                    return
        except (urllib.error.URLError, TimeoutError, ValueError):
            self._send_json({"error": "artwork unavailable"}, HTTPStatus.BAD_GATEWAY)
            return

        # A truncated JPEG can return HTTP 200 and render only its top rows.
        # Reject it rather than caching broken artwork for an hour.
        if content_type == "image/jpeg" and not (
            len(content) >= 4 and content[:2] == b"\xff\xd8" and content[-2:] == b"\xff\xd9"
        ):
            self._send_json({"error": "incomplete JPEG artwork"}, HTTPStatus.BAD_GATEWAY)
            return

        with ARTWORK_CACHE_LOCK:
            # Evict expired entries first, then oldest entries to bound memory.
            for key, entry in list(ARTWORK_CACHE.items()):
                if entry[0] <= now:
                    del ARTWORK_CACHE[key]
            while (
                ARTWORK_CACHE
                and sum(len(entry[2]) for entry in ARTWORK_CACHE.values()) + len(content)
                > ARTWORK_CACHE_MAX_BYTES
            ):
                del ARTWORK_CACHE[next(iter(ARTWORK_CACHE))]
            if len(content) <= ARTWORK_CACHE_MAX_BYTES:
                ARTWORK_CACHE[cache_key] = (now + ARTWORK_CACHE_TTL, content_type, content)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "private, max-age=3600")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self._write_response(content)

    def _validate_write_request(self) -> bool:
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            self._send_json(
                {"error": "Content-Type must be application/json"},
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
            )
            return False

        origin = self.headers.get("Origin")
        if origin:
            parsed = urllib.parse.urlsplit(origin)
            host = self.headers.get("Host", "")
            if not parsed.scheme or not parsed.netloc or parsed.netloc != host:
                self._send_json(
                    {"error": "Cross-origin commands are not allowed"},
                    HTTPStatus.FORBIDDEN,
                )
                return False
        return True

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError) as err:
            raise ValueError("Invalid Content-Length") from err
        if length < 0:
            raise ValueError("Invalid Content-Length")
        if length > MAX_JSON_BODY_BYTES:
            raise ValueError("JSON body exceeds 64 KiB safety limit")
        raw = self.rfile.read(length) if length else b"{}"
        if length and len(raw) != length:
            raise ValueError("Incomplete request body")
        data = json.loads(raw or b"{}")
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _acquire_request_slot(self) -> bool:
        # Artwork loads arrive in bursts when Favorites opens. Queue briefly
        # instead of returning 503 for every request above the six-slot limit.
        path = urllib.parse.urlsplit(self.path).path
        wait_seconds = 20 if path in ("/api/artwork", "/api/sonos-artwork") else 2
        if API_REQUEST_SLOTS.acquire(timeout=wait_seconds):
            return True
        self._send_json(
            {"error": "Family Music is busy; retry shortly"},
            HTTPStatus.SERVICE_UNAVAILABLE,
        )
        return False

    def _query(self) -> dict[str, list[str]]:
        return urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)

    def do_GET(self) -> None:  # noqa: N802
        is_search = urllib.parse.urlsplit(self.path).path in (
            "/api/search", "/api/search-stream", "/api/search-detail", "/api/search-discovery",
            "/api/search-genre", "/api/search-curated", "/api/search-plan"
        )
        if is_search and not SEARCH_REQUEST_SLOTS.acquire(timeout=0.25):
            self._send_json({"error": "Search is busy; try again shortly"},
                            HTTPStatus.SERVICE_UNAVAILABLE)
            return
        try:
            if not self._acquire_request_slot():
                return
            try:
                self._do_GET()
            finally:
                API_REQUEST_SLOTS.release()
        finally:
            if is_search:
                SEARCH_REQUEST_SLOTS.release()

    def _serve_search_stream(self) -> None:
        query = self._query()
        term = query.get("q", [""])[0].strip()
        profile = query.get("profile", ["all"])[0]
        if not _progressive_allowed(term, query.get("provider", ["all"])[0], profile):
            self._send_json({"error": "Progressive search requires dual-service catalog text"},
                            HTTPStatus.BAD_REQUEST)
            return
        if not PROGRESSIVE_SEARCH_SLOT.acquire(blocking=False):
            self._send_json({"error": "Catalog search is busy; try again shortly"},
                            HTTPStatus.SERVICE_UNAVAILABLE)
            return
        try:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("X-Family-Music-Version", APP_VERSION)
            self.end_headers()
            self.close_connection = True

            def send(event: str, data: dict[str, Any]) -> None:
                self._write_response(_json_bytes({"event": event, "data": data}) + b"\n",
                                     flush=True)

            try:
                final = cached_progressive_search(
                    term, lambda data: send("snapshot", data), profile,
                )
                send("complete", final)
            except ClientResponseDisconnected:
                raise
            except Exception:
                # Upstream errors are not downstream disconnects.
                # Do not expose upstream credentials or raw exception text.
                send("error", {"error": "Catalog search interrupted; try again"})
        finally:
            PROGRESSIVE_SEARCH_SLOT.release()

    def _do_GET(self) -> None:
        path = urllib.parse.urlsplit(self.path).path
        try:
            if path == "/api/info":
                self._send_json({"frontend": "standalone", "version": APP_VERSION})
                return
            if path == "/api/health":
                players = get_players()
                self._send_json(
                    {
                        "ok": True,
                        "version": APP_VERSION,
                        "frontend": "standalone",
                        "ma_url": MA_URL,
                        "token_configured": bool(MA_TOKEN),
                        "player_count": len(players),
                    }
                )
                return
            if path in ("/api/artwork", "/api/sonos-artwork"):
                self._serve_artwork()
                return
            if path == "/api/state":
                # Keep the hot state path provider-free. Artwork recovery is
                # handled separately by the browser and cached there.
                started = time.monotonic()
                players = get_players()
                players_done = time.monotonic()
                queues = get_queues(players)
                self._send_json({"players": players, "queues": queues, "timing": {
                    "playersReadMs": round((players_done - started) * 1000),
                    "queuesReadMs": round((time.monotonic() - players_done) * 1000),
                }})
                return
            if path == "/api/queue-tracks":
                queue_id = self._query().get("queue_id", [""])[0]
                if not queue_id:
                    self._send_json({"error": "queue_id is required"}, HTTPStatus.BAD_REQUEST)
                    return
                _require_allowed_destination(queue_id)
                queues = get_queues()
                if not any(q.get("queue_id") == queue_id for q in queues):
                    self._send_json({"error": "Queue unavailable"}, HTTPStatus.BAD_REQUEST)
                    return
                raw = client.command("player_queues/items", queue_id=queue_id,
                                     limit=200, offset=0)
                items = raw if isinstance(raw, list) else []
                self._send_json({"items": [
                    {"index": index, "queue_item_id": item.get("queue_item_id"),
                     "name": (item.get("media_item") or {}).get("name") or item.get("name"),
                     "artists": [a.get("name") for a in
                                 ((item.get("media_item") or {}).get("artists") or [])
                                 if isinstance(a, dict)],
                     "uri": (item.get("media_item") or {}).get("uri")}
                    for index, item in enumerate(items) if isinstance(item, dict)
                ], "truncated": len(items) >= 200})
                return
            if path == "/api/native-modes":
                queue_id = self._query().get("queue_id", [""])[0]
                if queue_id:
                    _require_allowed_destination(queue_id)
                modes = sonos_playback_modes(queue_id) if queue_id else {"available": False}
                self._send_json(modes)
                return
            if path == "/api/diagnostics/favorite-ownership":
                if os.environ.get("FAMILY_MUSIC_ENABLE_OWNERSHIP_DIAGNOSTIC") != "1":
                    self._send_json({"error": "Diagnostic disabled"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json(favorite_ownership_diagnostic())
                return
            if path == "/api/favorites":
                profile = self._query().get("profile", ["all"])[0]
                self._send_json(favorites() if profile == "all" else account_favorites(profile))
                return
            if path == "/api/recents":
                query = self._query()
                queue_id = query.get("queue_id", [""])[0]
                if not queue_id:
                    self._send_json({"error": "queue_id is required"}, HTTPStatus.BAD_REQUEST)
                    return
                _require_allowed_destination(queue_id)
                self._send_json(recents(queue_id))
                return
            if path == "/api/search-discovery":
                query = self._query()
                self._send_json(search_discovery(query.get("uri", [""])[0],
                                                 query.get("profile", ["all"])[0],
                                                 query.get("provider", ["all"])[0],
                                                 query.get("source", [""])[0],
                                                 query.get("catalog", [""])[0]))
                return
            if path == "/api/search-plan":
                query = self._query()
                library = query.get("library", ["0"])[0]
                playlists = query.get("playlists", ["0"])[0]
                if library not in ("0", "1") or playlists not in ("0", "1"):
                    raise ValueError("Invalid compound discovery option")
                self._send_json(search_plan(query.get("q", [""])[0],
                                             query.get("profile", ["all"])[0],
                                             query.get("provider", ["all"])[0],
                                             query.get("source", [""])[0],
                                             query.get("seed", [""])[0],
                                             library == "1", query.get("genre", [""])[0],
                                             playlists == "1"))
                return
            if path == "/api/search-curated":
                query = self._query()
                combine = query.get("combine", ["0"])[0]
                catalog = query.get("catalog", ["0"])[0]
                if combine not in ("0", "1") or catalog not in ("0", "1"):
                    raise ValueError("Invalid curated discovery option")
                self._send_json(search_curated(query.get("q", [""])[0],
                                                query.get("profile", ["all"])[0],
                                                query.get("provider", ["all"])[0],
                                                query.get("mode", ["context"])[0],
                                                query.get("source", [""])[0],
                                                query.get("category", [""])[0],
                                                combine == "1", catalog == "1"))
                return
            if path == "/api/search-genre":
                query = self._query()
                self._send_json(search_genre(query.get("q", [""])[0],
                                              query.get("profile", ["all"])[0],
                                              query.get("provider", ["all"])[0],
                                              query.get("kind", ["tracks"])[0],
                                              query.get("genre", [""])[0],
                                              query.get("era", [""])[0],
                                              query.get("source", [""])[0]))
                return
            if path == "/api/search-detail":
                query = self._query()
                self._send_json(search_detail(query.get("uri", [""])[0],
                                              query.get("profile", ["all"])[0],
                                              query.get("provider", ["all"])[0],
                                              query.get("source", [""])[0],
                                              query.get("catalog", [""])[0],
                                              query.get("era", [""])[0]))
                return
            if path == "/api/search-stream":
                self._serve_search_stream()
                return
            if path == "/api/search":
                query = self._query()
                term = query.get("q", [""])[0].strip()
                provider = query.get("provider", ["all"])[0]
                if not term:
                    self._send_json({"error": "q is required"}, HTTPStatus.BAD_REQUEST)
                    return
                profile = query.get("profile", ["all"])[0]
                engine = query.get("engine", ["legacy"])[0]
                stage = query.get("stage", ["full"])[0]
                if stage == "library" and engine == "2":
                    self._send_json(cached_library_preview(term, provider, profile))
                elif stage != "full":
                    self._send_json({"error": "Unknown search stage"}, HTTPStatus.BAD_REQUEST)
                elif engine == "2":
                    self._send_json(cached_search_v2(term, provider, profile=profile))
                elif engine == "legacy":
                    self._send_json(search(term, provider, profile=profile))
                else:
                    self._send_json({"error": "Unknown search engine"}, HTTPStatus.BAD_REQUEST)
                return
            self._serve_static(path)
        except ClientResponseDisconnected:
            raise
        except (MAError, ValueError, json.JSONDecodeError) as err:
            self._send_json({"error": str(err)}, HTTPStatus.BAD_GATEWAY)
        except Exception as err:
            # Sonos UPnP failures must return JSON, not drop the HTTP connection.
            print(f"[family-music] Playback error: {err}", flush=True)
            self._send_json({"error": f"Sonos playback failed: {err}"}, HTTPStatus.BAD_GATEWAY)

    def do_POST(self) -> None:  # noqa: N802
        if not self._acquire_request_slot():
            return
        try:
            self._do_POST()
        finally:
            API_REQUEST_SLOTS.release()

    def _do_POST(self) -> None:
        self.request_id = secrets.token_hex(8)
        REQUEST_CONTEXT.phase = "validation"
        path = urllib.parse.urlsplit(self.path).path
        try:
            if not self._validate_write_request():
                return
            body = self._read_json()
            candidate = body.get("request_id", "")
            if (isinstance(candidate, str) and len(candidate) <= 64
                    and candidate.replace("-", "").isalnum()):
                self.request_id = candidate
            REQUEST_CONTEXT.request_id = self.request_id
            if path == "/api/play":
                queue_id = str(body.get("queue_id") or "")
                media = body.get("media")
                if not queue_id or not media:
                    self._send_json(
                        {"error": "queue_id and media are required"},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                _require_allowed_destination(queue_id)
                TEMPORARY_GROUPS.activity({queue_id})
                if isinstance(media, str) and media.startswith("sonos-favorite://"):
                    play_native_sonos_favorite(queue_id, media)
                    result = {"sonos_direct": True}
                else:
                    result = client.command(
                        "player_queues/play_media",
                        queue_id=queue_id,
                        media=media,
                    )
                    NATIVE_SONOS_SESSIONS.discard(queue_id)
                self._send_json({"ok": True, "result": result})
                return
            if path == "/api/play-queue-index":
                queue_id = str(body.get("queue_id") or "")
                index = body.get("index")
                if not queue_id or type(index) is not int or not 0 <= index < 200:
                    self._send_json(
                        {"error": "Invalid queue or track index"}, HTTPStatus.BAD_REQUEST
                    )
                    return
                _require_allowed_destination(queue_id)
                queues = get_queues()
                if not any(q.get("queue_id") == queue_id and
                           q.get("state") in {"playing", "paused"} for q in queues):
                    self._send_json({"error": "Active queue unavailable"}, HTTPStatus.BAD_REQUEST)
                    return
                TEMPORARY_GROUPS.activity({queue_id})
                result = client.command("player_queues/play_index", queue_id=queue_id,
                                        index=index)
                self._send_json({"ok": True, "result": result})
                return
            if path == "/api/transport":
                queue_id = str(body.get("queue_id") or "")
                action = str(body.get("action") or "")
                command = {
                    "play": "player_queues/play",
                    "pause": "player_queues/pause",
                    "next": "player_queues/next",
                    "previous": "player_queues/previous",
                }.get(action)
                if not queue_id or not command:
                    self._send_json({"error": "invalid transport command"}, HTTPStatus.BAD_REQUEST)
                    return
                diagnostic("transport_received", request_id=self.request_id,
                           selected=queue_id, action=action)
                _require_allowed_destination(queue_id)
                if action == "play":
                    TEMPORARY_GROUPS.activity({queue_id})
                if action == "previous":
                    result = previous_transport(queue_id)
                elif _native_sonos_transport(queue_id, action):
                    result = {"sonos_direct": True}
                else:
                    REQUEST_CONTEXT.phase = "ma_service"
                    diagnostic("ma_service_start", selected=queue_id,
                               target=queue_id, action=action)
                    result = client.command(command, queue_id=queue_id)
                    diagnostic("ma_service_accepted", selected=queue_id,
                               target=queue_id, action=action)
                self._send_json({"ok": True, "result": result})
                return
            if path == "/api/group-member":
                player_id = str(body.get("player_id") or "")
                member_id = str(body.get("member_id") or "")
                action = str(body.get("action") or "")
                if not player_id or not member_id:
                    self._send_json(
                        {"error": "player_id and member_id are required"},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                result = change_sonos_group(player_id, member_id, action)
                self._send_json({"ok": True, **result})
                return
            if path == "/api/native-mode-control":
                queue_id = str(body.get("queue_id") or "")
                if not queue_id:
                    self._send_json({"error": "queue_id is required"}, HTTPStatus.BAD_REQUEST)
                    return
                _require_allowed_destination(queue_id)
                result = set_sonos_playback_mode(
                    queue_id, str(body.get("action") or ""), body.get("value")
                )
                self._send_json({"ok": True, "result": result})
                return
            if path == "/api/queue-control":
                queue_id = str(body.get("queue_id") or "")
                action = str(body.get("action") or "")
                value = body.get("value")
                if not queue_id:
                    self._send_json({"error": "queue_id is required"}, HTTPStatus.BAD_REQUEST)
                    return
                _require_allowed_destination(queue_id)
                if action == "seek":
                    result = client.command(
                        "player_queues/seek", queue_id=queue_id, position=int(value)
                    )
                elif action == "shuffle" and isinstance(value, bool):
                    result = client.command(
                        "player_queues/shuffle", queue_id=queue_id, shuffle_enabled=value
                    )
                elif action == "repeat" and value in {"off", "all", "one"}:
                    result = client.command(
                        "player_queues/repeat", queue_id=queue_id, repeat_mode=value
                    )
                else:
                    self._send_json({"error": "invalid queue control"}, HTTPStatus.BAD_REQUEST)
                    return
                self._send_json({"ok": True, "result": result})
                return
            if path == "/api/mute":
                player_id = str(body.get("player_id") or "")
                muted = body.get("muted")
                if not player_id or not isinstance(muted, bool):
                    self._send_json({"error": "invalid player_id or muted"}, HTTPStatus.BAD_REQUEST)
                    return
                _require_allowed_destination(player_id)
                result = client.command(
                    "players/cmd/volume_mute",
                    player_id=player_id,
                    muted=muted,
                )
                self._send_json({"ok": True, "result": result})
                return
            if path == "/api/volume":
                player_id = str(body.get("player_id") or "")
                level = int(body.get("level"))
                if not player_id or not 0 <= level <= 100:
                    self._send_json({"error": "invalid player_id or level"}, HTTPStatus.BAD_REQUEST)
                    return
                _require_allowed_destination(player_id)
                result = client.command(
                    "players/cmd/volume_set",
                    player_id=player_id,
                    volume_level=level,
                )
                self._send_json({"ok": True, "result": result})
                return
            self._send_json({"error": "unknown endpoint"}, HTTPStatus.NOT_FOUND)
        except ClientResponseDisconnected:
            raise
        except AuthorizationError as err:
            self._send_json({"error": str(err)}, HTTPStatus.FORBIDDEN)
        except (MAError, ValueError, TypeError, json.JSONDecodeError) as err:
            diagnostic(f"{getattr(REQUEST_CONTEXT, 'phase', 'request')}_error",
                       request_id=self.request_id, error_type=type(err).__name__)
            self._send_json({"error": str(err)[:300], "request_id": self.request_id,
                             "outcome": "rejected" if isinstance(err, (ValueError, TypeError))
                             else "unknown"},
                            HTTPStatus.BAD_GATEWAY)
        except Exception as err:
            # SoCo exceptions are not MAError. Previously these escaped the
            # handler, closed the origin connection and became a proxy 502.
            diagnostic(f"{getattr(REQUEST_CONTEXT, 'phase', 'native_request')}_error",
                       request_id=self.request_id, error_type=type(err).__name__)
            self._send_json({"error": "Sonos command failed; outcome may be unknown. "
                             "Refresh before retrying.", "request_id": self.request_id,
                             "outcome": "unknown"},
                            HTTPStatus.BAD_GATEWAY)

    def _serve_static(self, path: str) -> None:
        relative = "index.html" if path in ("", "/") else path.lstrip("/")
        if path == "/favicon.ico":
            relative = "icons/approved-v2/favicon.ico"
        if path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):
            relative = "icons/approved-v2/icon-180.png"
        requested = (WEB_ROOT / relative).resolve()
        if WEB_ROOT.resolve() not in requested.parents and requested != WEB_ROOT.resolve():
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        if not requested.is_file():
            requested = WEB_ROOT / "index.html"
        body = requested.read_bytes()
        content_type, _ = mimetypes.guess_type(requested.name)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type or "application/octet-stream")
        self.send_header(
            "Cache-Control",
            (
                "no-cache"
                if requested.name in {"index.html", "service-worker.js", "manifest.webmanifest"}
                or path in {"/favicon.ico", "/apple-touch-icon.png",
                            "/apple-touch-icon-precomposed.png"}
                else "public,max-age=3600"
            ),
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self._write_response(body)


class FamilyMusicHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32


def main() -> None:
    server = FamilyMusicHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Family Music listening on http://0.0.0.0:{PORT}", flush=True)
    print(f"Music Assistant API: {MA_URL}", flush=True)
    def stop_server(signum: int, _frame: Any) -> None:
        print(f"Family Music received signal {signum}; shutting down", flush=True)
        # shutdown() must run in a different thread from serve_forever().
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop_server)
    signal.signal(signal.SIGINT, stop_server)
    cleanup_stop = threading.Event()
    cleanup_worker = threading.Thread(target=_idle_cleanup_worker, args=(cleanup_stop,),
                                      name="family-music-idle-cleanup", daemon=True)
    cleanup_worker.start()
    try:
        server.serve_forever(poll_interval=0.1)
    finally:
        cleanup_stop.set()
        server.server_close()
        # In-flight SOAP/MA calls are bounded; never delay container shutdown.
        cleanup_worker.join(timeout=1)
        print("Family Music shutdown complete", flush=True)


if __name__ == "__main__":
    main()
