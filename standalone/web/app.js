const APP_VERSION = "0.2.115";
const GROUP_CONFIRM_MS = 30000;
const state = {
  players: [],
  queues: [],
  selectedPlayerId: localStorage.getItem("family-music-player-id") || null,
  view: "now",
  provider: "all",
  searchEngine: localStorage.getItem("family-music-search-engine") === "legacy" ? "legacy" : "2",
  searchType: localStorage.getItem("family-music-search-engine") === "legacy" ? "albums" : "all",
  searchProfile: localStorage.getItem("family-music-search-profile") || "all",
  searchRequestId: 0,
  searchController: null,
  searchFullKey: null,
  singleResponseCatalog: localStorage.getItem("family-music-single-response") === "true",
  searchPreviewTimer: null,
  searchPreferenceEpoch: 0,
  searchResults: null,
  literalSearchQuery: null,
  searchDetail: null,
  searchDetailController: null,
  artistFilter: null,
  favoritesProvider: "all",
  favoritesProfile: localStorage.getItem("family-music-favorites-profile") || "all",
  favoritesResults: null,
  favoritesResultsProfile: null,
  favoritesLoadedAt: 0,
  favoritesLoading: false,
  pendingUri: null,
  pollTimer: null,
  pollFailures: 0,
  refreshPromise: null,
  stateAvailable: true,
  reconciliations: new Map(),
  volumeDragging: false,
  trackListOpen: false,
  trackListContext: null,
  trackListItems: [],
  trackListSignature: null,
  trackListRequest: 0,
  artworkHoldTimer: null,
  lastObservation: null,
  pendingMute: null,
  pendingVolume: null,
  volumeWrites: new Map(),
  artworkFallbackCache: new Map(),
  seeking: false,
  nativeModes: null,
  nativeModesPlayerId: null,
  nativeModesFetchedAt: 0,
  destinationOpen: false,
  balanceOpen: false,
  groupOpen: false,
  pendingGroup: null,
  lastGroupChange: null,
  actionTrace: [],
  transportPending: false,
  wholeHouseStopPending: false,
  wholeHouseStopConfirmUntil: 0,
};

const $ = (selector) => document.querySelector(selector);

async function within(promise, milliseconds) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = window.setTimeout(() => reject(new Error("Response timed out; outcome unknown")), milliseconds);
    })]);
  } finally { window.clearTimeout(timer); }
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: {"Content-Type": "application/json", ...(options.headers || {})},
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data?.error) {
    const reference = data.request_id || response.headers?.get("X-Family-Music-Request-ID") || "";
    const error = new Error((data?.error || `HTTP ${response.status}: proxy or non-JSON response`)
      + (reference ? ` (ref ${reference})` : ""));
    error.status = response.status;
    error.requestId = reference;
    error.outcome = data.outcome || "unknown";
    throw error;
  }
  return data;
}

function selectedPlayer() {
  return state.players.find((player) => player.player_id === state.selectedPlayerId) || null;
}

function selectedQueue() {
  const player = selectedPlayer();
  if (!player) return null;
  return (
    state.queues.find((queue) => queue.queue_id === player.player_id) ||
    state.queues.find((queue) => queue.queue_id === player.active_source) ||
    null
  );
}

function maQueueActive(queue = selectedQueue(), player = selectedPlayer()) {
  if (!queue || !["playing", "paused"].includes(queue.state)) return false;
  // The physical player's current source is authoritative. A stale MA queue
  // must not make native Sonos playback appear MA-controlled.
  if (observedPlayback(player) !== queue.state) return false;
  const queueUri = queue.current_item?.media_item?.uri;
  const physicalUri = player?.current_media?.uri;
  if (isPhysicalSonos(player) && (!queueUri || !physicalUri)) return false;
  if (queueUri && physicalUri && queueUri !== physicalUri) return false;
  return true;
}

function queueId() {
  return selectedQueue()?.queue_id || selectedPlayer()?.player_id || null;
}

function playerName(player) {
  return player?.name || player?.display_name || player?.player_id || "Speaker";
}

function isPhysicalSonos(player) {
  return Boolean(player?.provider === "sonos" && player?.type !== "group" &&
    String(player?.player_id || "").startsWith("RINCON_"));
}

function sonosGroupContext(player = selectedPlayer()) {
  if (!isPhysicalSonos(player)) return null;
  const leaderId = player.synced_to || player.player_id;
  const leader = state.players.find((item) => item.player_id === leaderId) || player;
  const memberIds = new Set([leaderId]);
  for (const key of ["group_members", "group_childs"]) {
    const values = Array.isArray(leader?.[key]) ? leader[key] : [];
    values.forEach((value) => memberIds.add(value));
  }
  return {leaderId, leader, memberIds};
}

function authoritativeGroupMembership(memberId, player = selectedPlayer()) {
  return Boolean(sonosGroupContext(player)?.memberIds.has(memberId));
}

function mediaName(item) {
  const media = item?.media_item || item || {};
  return media.name || media.title || item?.name || "Nothing playing";
}

function mediaArtist(item) {
  const media = item?.media_item || item || {};
  const artists = media.artists;
  if (Array.isArray(artists)) {
    const names = artists.map((artist) => artist?.name).filter(Boolean);
    if (names.length) return names.join(", ");
  }
  return media.artist || media.artist_name || media.album?.name || "";
}

function artworkUrl(value) {
  if (typeof value !== "string" || !value) return "";
  try {
    const url = new URL(value, window.location.href);
    if (url.origin === window.location.origin) return url.href;
    const host = url.hostname.toLowerCase();
    const isPrivateHost = host === "localhost" || host.endsWith(".local") ||
      /^127\./.test(host) || /^10\./.test(host) ||
      /^192\.168\./.test(host) ||
      /^172\.(1[6-9]|2[0-9]|3[01])\./.test(host);
    if (isPrivateHost && url.port === "1400" && url.pathname === "/getaa") {
      return "/api/sonos-artwork?host=" + encodeURIComponent(url.hostname) +
        "&path=" + encodeURIComponent(url.pathname + url.search);
    }
    if (isPrivateHost && /^\/(imageproxy|api\/imageproxy|api\/image)(\/|\?|$)/.test(url.pathname)) {
      return "/api/artwork?path=" + encodeURIComponent(url.pathname + url.search);
    }
    if (url.protocol === "https:") return url.href;
    return "";
  } catch {
    return "";
  }
}

function artworkFromImage(image) {
  if (typeof image === "string") return artworkUrl(image);
  if (!image || typeof image !== "object") return "";
  // MA returns Image objects with path and proxy_id, not just URL strings.
  // Prefer its authenticated imageproxy endpoint for every provider (including
  // Apple Music and Spotify), so browser/CDN/network differences cannot break art.
  if (typeof image.proxy_id === "string" && /^[a-f0-9]{64}$/i.test(image.proxy_id)) {
    return "/api/artwork?path=" +
      encodeURIComponent("/imageproxy/" + image.proxy_id + "?size=512&fmt=jpg");
  }
  return artworkUrl(image.path);
}

function mediaImage(item) {
  const media = item?.media_item || item || {};
  const images = media.metadata?.images;
  const candidates = [
    item?.image,
    media.image,
    media.image_url,
    ...(Array.isArray(images) ? images : []),
  ];
  for (const candidate of candidates) {
    const url = artworkFromImage(candidate);
    if (url) return url;
  }
  return "";
}

// Sonos-native Apple Music stations can return an inaccessible /getaa URL.
// On image failure, resolve the currently playing track via Music Assistant.
async function recoverSonosArtwork(imageNode, item, originalUrl) {
  if (!originalUrl.startsWith("/api/sonos-artwork?")) return;
  const title = mediaName(item);
  const artist = mediaArtist(item);
  if (!title || !artist || !imageNode.isConnected) return;
  const cacheKey = title.toLowerCase().trim() + "\n" + artist.toLowerCase().trim();
  let lookup = state.artworkFallbackCache.get(cacheKey);
  if (!lookup) {
    lookup = (async () => {
      const query = new URLSearchParams({q: title + " " + artist, provider: "apple"});
      const response = await fetch("/api/search?" + query, {cache: "no-store"});
      if (!response.ok) return "";
      const data = await response.json();
      const matches = Array.isArray(data.tracks) ? data.tracks : [];
      const norm = (value) => String(value || "").toLowerCase().trim();
      const track = matches.find((entry) =>
        norm(entry.name) === norm(title) &&
        (entry.artists || []).some((a) => norm(a.name) === norm(artist))
      );
      return track ? mediaImage(track) : "";
    })().catch(() => "");
    state.artworkFallbackCache.set(cacheKey, lookup);
    if (state.artworkFallbackCache.size > 100) {
      const oldest = state.artworkFallbackCache.keys().next().value;
      state.artworkFallbackCache.delete(oldest);
    }
  }
  const fallback = await lookup;
  if (fallback && fallback !== originalUrl && imageNode.isConnected &&
      imageNode.dataset.artworkSource === originalUrl) {
    imageNode.onerror = null;
    imageNode.src = fallback;
  }
}

function showToast(message, timeout = 1600) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("show");
  window.setTimeout(() => toast.classList.remove("show"), timeout);
}

function setView(view) {
  const enteringSearch = state.view !== "search" && view === "search";
  if (state.view === "search" && view !== "search") {
    $("#searchInput").blur?.();
    closeSearchDetail();
    closeSearchOptions();
  }
  if (state.view === "search" && view !== "search" && (state.searchController || state.searchPreviewTimer)) {
    cancelSearch();
    $("#searchBody").innerHTML = "";
  }
  state.view = view;
  document.querySelectorAll(".view").forEach((node) => node.classList.remove("active"));
  document.querySelectorAll(".tabbar button").forEach((node) => node.classList.remove("active"));
  $(`#${view}View`)?.classList.add("active");
  document.querySelector(`.tabbar button[data-view="${view}"]`)?.classList.add("active");
  if (view === "favorites") {
    if (state.favoritesResults) showFavorites(false);
    if (!state.favoritesResults || Date.now() - state.favoritesLoadedAt > 30000) {
      void loadFavorites();
    }
  }
  syncSearchViewport();
  if (view === "search") {
    syncSearchPreferences();
    syncSearchScope();
    syncClearSearch();
    if (enteringSearch) {
      closeSearchOptions();
      scrollSearchToTop();
    }
  }
  if (view === "recents") loadRecents();
  if (view === "wholehouse") renderWholeHouse();
}

// Read-only household overview: group members never become duplicate sessions.
function wholeHouseSessions() {
  const active = [], idle = [], seen = new Set();
  // Prefer an actively playing Music Assistant group over duplicate physical members.
  const activeGroups = state.players.filter(p => p.type === "group" &&
    p.available !== false && observedPlayback(p) === "playing");
  const groupedIds = new Set(activeGroups.flatMap(p =>
    [...(p.group_members || []), ...(p.group_childs || [])]));
  for (const player of [...activeGroups, ...state.players.filter(p => p.type !== "group")]) {
    if (!isPhysicalSonos(player) && player.type !== "group") continue;
    if (player.available === false) continue;
    if (isPhysicalSonos(player) && groupedIds.has(player.player_id)) continue;
    const leader = playbackPlayer(player);
    if (!leader) continue;
    const id = leader.player_id;
    if (seen.has(id)) continue;
    seen.add(id);
    const members = state.players.filter(p => p.player_id === id ||
      (p.synced_to === id && isPhysicalSonos(p) &&
        [...(leader.group_members || []), ...(leader.group_childs || [])].includes(p.player_id)));
    const label = members.length > 1 ? members.map(playerName).join(" + ") : playerName(leader);
    const playback = observedPlayback(leader);
    const queue = state.queues.find(q => q.queue_id === id || q.queue_id === leader.active_source);
    const queueActive = maQueueActive(queue, leader) && queue?.state === playback;
    const media = queueActive ? (queue?.current_item || leader.current_media) :
      (leader.current_media || queue?.current_item);
    const session = {id, label, playback, media, volume: leader.volume_level};
    (playback === "playing" ? active : idle).push(session);
  }
  return {active, idle};
}

function wholeHouseMarkup(session) {
  const art = mediaImage(session.media);
  return `<button class="whole-house-session" type="button" data-house-player="${escapeHtml(session.id)}">
    <span class="whole-house-art">${art ? `<img src="${escapeHtml(art)}" alt="">` : "♫"}</span>
    <span class="whole-house-copy"><strong>${escapeHtml(session.label)}</strong>
      <span>${escapeHtml(session.playback === "playing" ? mediaName(session.media) : "Not playing")}</span>
      <small>${escapeHtml(session.playback === "playing" ? mediaArtist(session.media) : "Tap to select")}</small></span>
    <span class="whole-house-chevron">›</span></button>`;
}

async function stopWholeHouse() {
  const button = $("#stopAllMusic");
  if (state.wholeHouseStopPending || !state.stateAvailable) return;
  const now = Date.now();
  if (now > state.wholeHouseStopConfirmUntil) {
    state.wholeHouseStopConfirmUntil = now + 10000;
    button.textContent = "Confirm Stop All";
    button.classList.add("confirm");
    window.setTimeout(() => {
      if (Date.now() >= state.wholeHouseStopConfirmUntil && !state.wholeHouseStopPending) {
        state.wholeHouseStopConfirmUntil = 0;
        button.textContent = "Stop All";
        button.classList.remove("confirm");
      }
    }, 10050);
    return;
  }
  state.wholeHouseStopConfirmUntil = 0;
  state.wholeHouseStopPending = true;
  button.disabled = true;
  button.textContent = "Stopping…";
  const failures = [];
  let stopped = 0;
  try {
    // Fresh observation immediately before the household-wide write. Use one
    // request per active session; never send commands to grouped child rooms.
    const refreshed = await refreshState();
    if (!refreshed) throw new Error("Cannot verify current house playback");
    const {active} = wholeHouseSessions();
    for (const session of active) {
      try {
        await within(api("/api/transport", {method:"POST",
          body:JSON.stringify({queue_id:session.id,action:"pause",
            request_id:crypto.randomUUID()})}), 15000);
        stopped++;
      } catch (error) {
        failures.push(session.label);
        traceAction("whole_house_stop_error", {player:session.id, error:error.message});
      }
    }
    await refreshState();
    showToast(failures.length
      ? `Paused ${stopped}; could not confirm: ${failures.join(", ")}`
      : stopped ? `Paused ${stopped} music ${stopped === 1 ? "session" : "sessions"}`
        : "No music currently playing", failures.length ? 6000 : 2600);
  } catch (error) {
    showToast(error.message, 4500);
  } finally {
    state.wholeHouseStopPending = false;
    button.disabled = false;
    button.textContent = "Stop All";
    button.classList.remove("confirm");
    renderWholeHouse();
  }
}

function renderWholeHouse() {
  const body = $("#wholeHouseBody");
  if (!body || state.view !== "wholehouse") return;
  const {active, idle} = wholeHouseSessions();
  const stopButton = $("#stopAllMusic");
  if (stopButton && !state.wholeHouseStopPending && !state.wholeHouseStopConfirmUntil) stopButton.disabled = active.length === 0;
  const expanded = body.querySelector("#idleRooms")?.open || false;
  body.innerHTML = `<p class="whole-house-summary">${active.length} active music ${active.length === 1 ? "session" : "sessions"}</p>
    <div class="whole-house-list">${active.length ? active.map(wholeHouseMarkup).join("") :
      '<p class="whole-house-empty">No Sonos rooms are currently playing.</p>'}</div>
    <details id="idleRooms" ${expanded ? "open" : ""}><summary>Other Rooms (${idle.length})</summary>
      <div class="whole-house-list">${idle.map(wholeHouseMarkup).join("")}</div></details>`;
  body.querySelectorAll("[data-house-player]").forEach(button => button.addEventListener("click", () => {
    const id = button.dataset.housePlayer;
    if (!state.players.some(player => player.player_id === id)) return;
    closeTrackList();
    state.selectedPlayerId = id;
    localStorage.setItem("family-music-player-id", id);
    setView("now");
    renderNow();
  }));
}

function renderPlayerSelect() {
  if (!state.players.length) return;
  if (!state.selectedPlayerId) {
    state.selectedPlayerId = state.players[0].player_id;
    localStorage.setItem("family-music-player-id", state.selectedPlayerId);
  }
}

// Playback observations come from MA's player model, never its retained queue.
// A synced physical member follows only a reciprocally observed coordinator.
function playbackPlayer(player = selectedPlayer()) {
  if (!player || player.available === false) return null;
  if (isPhysicalSonos(player) && player.synced_to) {
    const leader = state.players.find(p => p.player_id === player.synced_to);
    const members = [...(leader?.group_members || []), ...(leader?.group_childs || [])];
    return leader?.available !== false && members.includes(player.player_id) ? leader : null;
  }
  return player;
}

function observedPlayback(player = selectedPlayer()) {
  const value = playbackPlayer(player)?.state;
  return state.stateAvailable && ["playing", "paused", "idle", "off"].includes(value) ? value : null;
}

function destinationIsPlaying(player) {
  return observedPlayback(player) === "playing";
}

function destinationActivityMarkup(player, selected = false) {
  if (destinationIsPlaying(player)) {
    return '<span class="playing-equalizer" title="Playing" aria-label="Playing"><i></i><i></i><i></i></span>';
  }
  return selected
    ? '<span class="destination-selected" aria-label="Selected">●</span>'
    : '<span class="destination-activity" aria-hidden="true"></span>';
}

function updateDestinationActivity() {
  if (!state.destinationOpen) return;
  document.querySelectorAll(".destination-option[data-player]").forEach((button) => {
    const player = state.players.find((item) => item.player_id === button.dataset.player);
    const slot = button.querySelector(".destination-status");
    if (!slot || !player) return;
    slot.innerHTML = destinationActivityMarkup(player, player.player_id === state.selectedPlayerId);
  });
}

function formatTime(seconds) {
  const value = Math.max(0, Math.floor(Number(seconds) || 0));
  return `${Math.floor(value / 60)}:${String(value % 60).padStart(2, "0")}`;
}

function currentPosition(queue) {
  let position = Number(queue?.elapsed_time) || 0;
  const updated = Number(queue?.elapsed_time_last_updated);
  if (queue?.state === "playing" && Number.isFinite(updated)) position += Math.max(0, Date.now() / 1000 - updated);
  return position;
}

function currentMediaPosition(item, player) {
  let position = Number(item?.elapsed_time) || 0;
  const updated = Number(item?.elapsed_time_last_updated);
  if (player?.state === "playing" && Number.isFinite(updated) && updated > 0) {
    position += Math.max(0, Date.now() / 1000 - updated);
  }
  return position;
}

function effectiveVolume(player) {
  const pending = state.pendingVolume?.playerId === player?.player_id ? state.pendingVolume : null;
  if (pending && Date.now() < pending.expiresAt) return pending.level;
  const raw = player?.type === "group" ? player?.group_volume : player?.volume_level;
  return Number.isFinite(Number(raw)) ? Math.round(Number(raw)) : 0;
}

function nowTrackContext(player, queue) {
  if (!player) return null;
  const active = maQueueActive(queue, player);
  const media = active ? queue?.current_item?.media_item : player.current_media;
  // Album identity survives individual track advancement; queue/source changes
  // reset the list. Non-album sources retain their queue identity.
  const collection = media?.album?.uri || media?.album?.name ||
    queue?.radio_source?.uri || queue?.radio_source?.name ||
    queue?.current_item?.media_item?.media_type || "queue";
  return [player.player_id, player.active_source || "", active ? queue.queue_id : "native",
    collection].join("|");
}

function closeTrackList() {
  state.trackListOpen = false;
  state.trackListItems = [];
  state.trackListSignature = null;
  state.trackListRequest++;
}

async function openTrackList() {
  const player = selectedPlayer();
  const queue = selectedQueue();
  if (!maQueueActive(queue, player)) {
    showToast("Song list unavailable for this Sonos source", 2500);
    return;
  }
  const context = nowTrackContext(player, queue);
  state.trackListContext = context;
  state.trackListOpen = true;
  state.trackListItems = [];
  state.trackListSignature = null;
  const request = ++state.trackListRequest;
  renderNow();
  try {
    const data = await api("/api/queue-tracks?queue_id=" + encodeURIComponent(queue.queue_id));
    if (request !== state.trackListRequest || !state.trackListOpen ||
        nowTrackContext(selectedPlayer(), selectedQueue()) !== context) return;
    state.trackListItems = data.items || [];
    state.trackListSignature = null;
    renderNow();
  } catch (error) {
    if (request === state.trackListRequest) {
      closeTrackList();
      renderNow();
      showToast(error.message, 3000);
    }
  }
}

function renderTrackList(queue) {
  const panel = $("#trackListPanel");
  const art = $("#artwork");
  art.hidden = state.trackListOpen;
  panel.hidden = !state.trackListOpen;
  if (!state.trackListOpen) return;
  const activeId = queue?.current_item?.queue_item_id;
  const signature = JSON.stringify([state.trackListItems, activeId]);
  if (signature === state.trackListSignature) return;
  state.trackListSignature = signature;
  panel.innerHTML = '<div class="track-list-header"><strong>Up Next</strong>' +
    '<button id="backToArtwork" type="button" aria-label="Back to artwork" title="Back to artwork">▣</button></div>' +
    (state.trackListItems.length
      ? '<div class="track-list-scroll">' + state.trackListItems.map((item) =>
        '<button class="track-list-row' +
        (item.queue_item_id && item.queue_item_id === activeId ? ' current' : '') +
        '" type="button" data-index="' + item.index + '">' +
        '<span class="track-number">' + (item.index + 1) + '</span><span class="track-detail"><strong>' +
        escapeHtml(item.name || "Unknown track") + '</strong><small>' +
        escapeHtml((item.artists || []).join(", ")) + '</small></span></button>'
      ).join("") + '</div>'
      : '<div class="track-list-empty">Loading tracks, or no track list available…</div>');
  $("#backToArtwork").addEventListener("click", () => { closeTrackList(); renderNow(); });
  panel.querySelectorAll(".track-list-row").forEach(button => {
    button.addEventListener("click", async () => {
      const current = selectedQueue();
      if (!maQueueActive(current, selectedPlayer()) ||
          nowTrackContext(selectedPlayer(), current) !== state.trackListContext) {
        closeTrackList(); renderNow(); return;
      }
      button.disabled = true;
      try {
        await api("/api/play-queue-index", {method:"POST",
          body:JSON.stringify({queue_id:current.queue_id,index:Number(button.dataset.index)})});
        await refreshState();
      } catch (error) { showToast(error.message, 3000); }
      finally { button.disabled = false; }
    });
  });
}

function renderNow() {
  const player = selectedPlayer();
  const queue = selectedQueue();
  const trackContext = nowTrackContext(player, queue);
  if (state.trackListOpen && trackContext !== state.trackListContext) closeTrackList();
  // Music Assistant may retain the last queue item after a Sonos-native
  // station/source change. In that case the player media is authoritative.
  const queueActive = maQueueActive(queue, player) && queue.state === observedPlayback(player);
  const item = queueActive
    ? (queue?.current_item || player?.current_media || null)
    : (player?.current_media || queue?.current_item || null);
  $("#trackTitle").textContent = mediaName(item);
  $("#trackMeta").textContent = mediaArtist(item) || "—";
  $("#destinationName").textContent = player ? playerName(player) : "Speaker unavailable";
  $("#destination").classList.toggle("is-playing", destinationIsPlaying(player));

  const artwork = $("#artwork");
  const image = mediaImage(item);
  artwork.innerHTML = image ? `<img src="${escapeHtml(image)}" alt="">` : "<span>♪</span>";
  if (image.startsWith("/api/sonos-artwork?")) {
    const img = artwork.querySelector("img");
    img.dataset.artworkSource = image;
    img.onerror = () => { void recoverSonosArtwork(img, item, image); };
  }

  renderTrackList(queue);

  const playback = observedPlayback(player);
  const playing = playback === "playing";
  $("#playPause").disabled = playback === null;
  $("#playPause").title = playback === null ? "Playback state unavailable" : (playing ? "Pause" : "Play");
  $("#playPause").textContent = playing ? "❚❚" : "▶";

  const pendingMute = state.pendingMute?.playerId === player?.player_id ? state.pendingMute : null;
  const muted = pendingMute ? pendingMute.muted : Boolean(player?.volume_muted);
  $("#mute").textContent = muted ? "🔇" : "🔊";
  $("#mute").setAttribute("aria-pressed", String(muted));

  const volume = effectiveVolume(player);
  if (!state.volumeDragging) $("#volume").value = volume;
  $("#volumeValue").textContent = volume;

  const duration = Number(item?.duration || item?.media_item?.duration || 0);
  const position = Math.min(duration || Infinity, queueActive
    ? currentPosition(queue)
    : currentMediaPosition(item, player));
  if (!state.seeking && document.activeElement !== $("#progress")) $("#progress").value = duration > 0 ? position / duration * 100 : 0;
  $("#elapsed").textContent = formatTime(position);
  $("#remaining").textContent = `-${formatTime(Math.max(0, duration - position))}`;

  const queueControllable = maQueueActive(queue, player);
  const native = state.nativeModesPlayerId === player?.player_id
    ? state.nativeModes : null;
  const modesAvailable = queueControllable || Boolean(native?.available);
  const previous = $("#previous");
  // The physical Sonos transport is authoritative about station restrictions.
  const physicalCapabilities = state.nativeModesPlayerId === player?.player_id
    ? state.nativeModes : null;
  previous.disabled = physicalCapabilities?.can_previous === false;
  previous.title = previous.disabled
    ? "Previous unavailable for this Sonos source" : "Previous";
  previous.setAttribute("aria-label", previous.title);
  const shuffle = $("#shuffle");
  const repeat = $("#repeat");
  shuffle.disabled = !modesAvailable;
  repeat.disabled = !modesAvailable;
  // For physical Sonos, show its observed mode rather than a potentially
  // stale Music Assistant queue flag. For other players MA owns the mode.
  const nativeObserved = isPhysicalSonos(player) && native?.available;
  const shuffleOn = nativeObserved ? Boolean(native.shuffle)
    : queueControllable ? Boolean(queue.shuffle_enabled) : false;
  shuffle.classList.toggle("active", modesAvailable && shuffleOn);
  const repeatMode = nativeObserved ? native.repeat || "off"
    : queueControllable ? queue.repeat_mode || "off" : "off";
  repeat.classList.toggle("active", repeatMode !== "off");
  repeat.innerHTML = repeatMode === "one"
    ? '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m17 2 4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4m14-1v2a3 3 0 0 1-3 3H3"/><text x="12" y="15" font-size="9" text-anchor="middle" fill="currentColor" stroke="none">1</text></svg>'
    : '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m17 2 4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4m14-1v2a3 3 0 0 1-3 3H3"/></svg>';
  shuffle.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m18 14 4 4-4 4M18 2l4 4-4 4M2 18h2c6 0 8-12 14-12h4M2 6h2c2.7 0 4.5 2.4 6 5m4 2c1.5 2.6 3.3 5 6 5h2"/></svg>';
  repeat.setAttribute("aria-label", "Repeat " + (repeatMode === "one" ? "one" : repeatMode === "all" ? "all" : "off"));
  repeat.title = repeat.getAttribute("aria-label");
  shuffle.setAttribute("aria-label", "Shuffle " + (modesAvailable && shuffleOn ? "on" : "off"));
  shuffle.title = shuffle.getAttribute("aria-label");
}

async function refreshState({afterCurrent = false} = {}) {
  if (state.refreshPromise) {
    if (!afterCurrent) return state.refreshPromise;
    await state.refreshPromise;
    // Coalesce callers onto one successor, which starts after command acceptance.
    return refreshState();
  }
  state.refreshPromise = (async () => {
    try {
      const started = Date.now();
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 6000);
      let result;
      try { result = await api("/api/state", {signal: controller.signal, cache: "no-store"}); }
      finally { window.clearTimeout(timeout); }
      if (!Array.isArray(result.players) || !Array.isArray(result.queues)) {
        throw new Error("State observation unavailable");
      }
      state.stateAvailable = true;
      state.stateTiming = {readStartedAt: started,
        sincePreviousReadMs: state.stateTiming ? started - state.stateTiming.readStartedAt : null,
        roundTripMs: Date.now() - started, ...result.timing};
      state.players = Array.isArray(result.players)
        ? result.players.filter((p) => p.available !== false)
        : [];
      state.queues = Array.isArray(result.queues) ? result.queues : [];
      state.pollFailures = 0;
      if (state.pendingMute) {
        const acknowledged = state.players.find((p) => p.player_id === state.pendingMute.playerId);
        if (
          (acknowledged && Boolean(acknowledged.volume_muted) === state.pendingMute.muted) ||
          Date.now() >= state.pendingMute.expiresAt
        ) {
          state.pendingMute = null;
        }
      }
      renderPlayerSelect();
      if (state.pendingVolume) {
        const p = state.players.find((x) => x.player_id === state.pendingVolume.playerId);
        const actual = p?.type === "group" ? p?.group_volume : p?.volume_level;
        if (Number(actual) === state.pendingVolume.level ||
            Date.now() >= state.pendingVolume.expiresAt) {
          state.pendingVolume = null;
        }
      }
      renderNow();
      renderWholeHouse();
      const player = selectedPlayer();
      const observation = {selected: state.selectedPlayerId, playback: observedPlayback(),
        playerState: player?.state ?? null, queueState: selectedQueue()?.state ?? null,
        volume: player?.type === "group" ? player?.group_volume : player?.volume_level};
      const signature = JSON.stringify(observation);
      if (signature !== state.lastObservation) {
        traceAction("state_observed", {...observation, ...state.stateTiming});
        state.lastObservation = signature;
      }
      updateDestinationActivity();
      if (state.lastGroupChange?.outcome === "unknown") {
        reconcileGroupChange(state.lastGroupChange);
      }
      updateGroupOverlay();
      void refreshNativeModes();
      return true;
    } catch (error) {
      state.stateAvailable = false;
      renderNow();
      state.pollFailures = Math.min(state.pollFailures + 1, 4);
      showToast(error.message, 3000);
      return false;
    } finally {
      state.refreshPromise = null;
    }
  })();
  return state.refreshPromise;
}

// Only observations confirm a command. Up to seven reads in a six-second window
// (plus bounded in-flight reads), shared with polling. Never retry commands.
async function reconcileState(key, playerId, matches, requestId = null) {
  const token = {};
  state.reconciliations.set(key, token);
  const deadline = Date.now() + 6000;
  try {
    for (let attempt = 0; attempt < 7; attempt++) {
      if (state.reconciliations.get(key) !== token || state.selectedPlayerId !== playerId) return;
      const fresh = await refreshState({afterCurrent: attempt === 0});
      if (state.reconciliations.get(key) !== token || state.selectedPlayerId !== playerId) return;
      if (fresh && matches()) {
        traceAction("command_observed", {key, requestId, selected: playerId});
        return;
      }
      if (!fresh || Date.now() >= deadline || attempt === 6) break;
      await new Promise(resolve => window.setTimeout(resolve, 1000));
    }
    traceAction("confirmation_unavailable", {key, requestId, selected: playerId});
    showToast("Command accepted; state not yet confirmed", 3000);
  } finally {
    if (state.reconciliations.get(key) === token) state.reconciliations.delete(key);
  }
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function itemSubtitle(item) {
  const artists = Array.isArray(item?.artists)
    ? item.artists.map((artist) => artist?.name).filter(Boolean).join(", ")
    : "";
  if (item?.saved_library) return "Saved playlist · " + (providerOf(item) === "spotify" ? "Spotify" : "Apple Music");
  return artists || item?.album?.name || item?.media_type || "";
}

function itemMarkup(item, row = false, serviceMarkup = "") {
  const uri = escapeHtml(item?.uri || "");
  const name = escapeHtml(item?.name || "Music");
  const subtitle = escapeHtml(itemSubtitle(item));
  const imageUrl = mediaImage(item);
  const image = imageUrl
    ? `<img src="${escapeHtml(imageUrl)}" alt="" loading="lazy" decoding="async">`
    : "<span>♪</span>";
  if (row) {
    return `<button class="recent-item playable" data-uri="${uri}">
      <div class="thumb">${image}</div>
      <div><div class="title">${name}</div><div class="sub">${subtitle}</div>${serviceMarkup}</div>
    </button>`;
  }
  return `<button class="media-item playable" data-uri="${uri}">
    <div class="thumb">${image}</div>
    <div class="title">${name}</div>
    <div class="sub">${subtitle}</div>${serviceMarkup}
  </button>`;
}

function findItem(uri, collections) {
  for (const collection of collections) {
    const match = (collection || []).find((item) => item?.uri === uri);
    if (match) return match;
  }
  return null;
}

function wirePlayable(container, collections, onAccepted = null, onBrowse = null) {
  // Artwork proxy requests can be temporarily rejected during a large grid load.
  // Retry failed images with bounded backoff instead of leaving blank tiles.
  container.querySelectorAll(".playable img").forEach((img) => {
    let attempts = 0;
    const original = img.getAttribute("src");
    if (!original?.startsWith("/api/artwork?")) return;
    img.addEventListener("error", () => {
      if (++attempts > 3 || !img.isConnected) return;
      setTimeout(() => {
        if (!img.isConnected) return;
        const separator = original.includes("?") ? "&" : "?";
        img.src = original + separator + "retry=" + attempts;
      }, 750 * attempts * attempts);
    });
  });
  container.querySelectorAll(".playable").forEach((button) => {
    button.addEventListener("click", async () => {
      const item = findItem(button.dataset.uri, collections);
      if (!item) return;
      if (onBrowse) await onBrowse(item);
      else await playItem(item, button, onAccepted);
    });
  });
}

function markStarting(button) {
  document.querySelectorAll(".starting").forEach((node) => node.classList.remove("starting"));
  document.querySelectorAll(".feedback").forEach((node) => node.remove());
  button.classList.add("starting");
  button.setAttribute("aria-busy", "true");
  const feedback = document.createElement("span");
  feedback.className = "feedback";
  feedback.innerHTML = '<span class="spinner"></span><span>Starting…</span>';
  button.appendChild(feedback);
}

async function playItem(item, button, onAccepted = null) {
  const qid = queueId();
  if (!qid || !item?.uri) return;
  state.pendingUri = item.uri;
  markStarting(button);
  try {
    await api("/api/play", {
      method: "POST",
      body: JSON.stringify({queue_id: qid, media: item.uri}),
    });
    // Optional search preference recording cannot affect playback success.
    try { onAccepted?.(item); } catch (_) {}
    showToast(`Starting ${item.name || "music"}`);
    setView("now");
    await refreshState();
  } catch (error) {
    showToast(error.message, 3000);
    button.classList.remove("starting");
    button.removeAttribute("aria-busy");
    button.querySelector(".feedback")?.remove();
  } finally {
    state.pendingUri = null;
  }
}

function renderSections(target, data) {
  const sections = [
    ["Artists", data.artists],
    ["Albums", data.albums],
    ["Tracks", data.tracks],
    ["Playlists", data.playlists],
    ["Radio", data.radio],
    ["Sonos Favorites", data.sonos_favorites],
  ].filter(([, items]) => Array.isArray(items) && items.length);
  if (!sections.length) {
    target.innerHTML = '<div class="empty">Nothing here yet.</div>';
    return;
  }
  target.innerHTML = sections
    .map(([title, items]) => `<section class="section"><h3>${title}</h3><div class="grid">${items.map((item) => itemMarkup(item)).join("")}</div></section>`)
    .join("");
  target.querySelectorAll(".grid img").forEach((img, index) => {
    if (index < 4) {
      img.loading = "eager";
      img.fetchPriority = "high";
    }
  });
  wirePlayable(target, sections.map(([, items]) => items));
}

function providerOf(item) {
  if (item?.favorite_source) return item.favorite_source;
  if (item?.sonos_favorite || String(item?.uri || "").startsWith("sonos-favorite://")) return "sonos";
  const providers = item?.providers || [];
  if (providers.includes("apple_music")) return "apple";
  if (providers.includes("spotify")) return "spotify";
  const uri = String(item?.uri || "");
  if (uri.startsWith("apple_music://")) return "apple";
  if (uri.startsWith("spotify://")) return "spotify";
  return "library";
}

// Provider-instance mapping is a playback/library route, not proof of who favorited
// a shared item. Preserve items mapped to both profiles in both views.
const SPOTIFY_PROFILES = Object.freeze({
  david: "spotify--Q5Eakxzw",
  kaelah: "spotify--ooVGVwHn",
});

function filterFavoriteProfile(data, profile, provider = "all") {
  if (profile === "all") return data;
  const instance = SPOTIFY_PROFILES[profile];
  if (!instance) return data;
  // Apple Music has one configured account (David); native Sonos favorites
  // are shared household favorites. Both belong in David's combined view.
  // Music Assistant's cross-service provider mappings must never attribute
  // Apple Music items to Kaelah's Spotify account.
  const davidLibraryPlaylistIds = new Set(["19", "21", "22", "23", "25", "27"]);
  return Object.fromEntries(Object.entries(data || {}).map(([kind, items]) => [kind,
    (items || []).filter((item) => {
      const source = providerOf(item);
      if (source === "apple" || source === "sonos") return profile === "david";
      if (source === "spotify" || source === "library") {
        if (kind === "playlists") {
          const id = String(item?.uri || "").match(/^library:\/\/playlist\/(\d+)$/)?.[1];
          if (id && davidLibraryPlaylistIds.has(id)) return profile === "david";
          if (profile === "david") return false;
        }
        return Array.isArray(item?.provider_instances) && item.provider_instances.includes(instance);
      }
      return false;
    }),
  ]));
}

function filterFavoriteProvider(data, provider) {
  if (provider === "all") return data;
  const filtered = {};
  for (const [kind, items] of Object.entries(data || {})) {
    filtered[kind] = (items || []).filter((item) => providerOf(item) === provider);
  }
  return filtered;
}

function showFavorites(force = true) {
  const body = $("#favoritesBody");
  if (!state.favoritesResults) return;
  // Keep existing image nodes intact when merely returning to this tab.
  if (!force && body.querySelector(".media-item, .recent-item")) return;
  if (state.favoritesResultsProfile !== state.favoritesProfile) return;
  renderSections(body, filterFavoriteProvider(state.favoritesResults, state.favoritesProvider));
}

async function loadFavorites() {
  if (state.favoritesLoading) return;
  state.favoritesLoading = true;
  const requestedProfile = state.favoritesProfile;
  const body = $("#favoritesBody");
  if (!state.favoritesResults) {
    body.innerHTML = '<div class="empty">Loading favorites…</div>';
  }
  try {
    const data = await api(`/api/favorites?profile=${encodeURIComponent(requestedProfile)}`);
    if (requestedProfile !== state.favoritesProfile) return;
    state.favoritesResults = data;
    state.favoritesResultsProfile = requestedProfile;
    state.favoritesLoadedAt = Date.now();
    showFavorites();
  } catch (error) {
    if (requestedProfile === state.favoritesProfile) {
      body.innerHTML = `<div class="empty">${escapeHtml(error.message)}</div>`;
    }
  } finally {
    state.favoritesLoading = false;
    if (requestedProfile !== state.favoritesProfile) loadFavorites();
  }
}

async function loadRecents() {
  const body = $("#recentsBody");
  const qid = queueId();
  if (!qid) {
    body.innerHTML = '<div class="empty">Choose a speaker first.</div>';
    return;
  }
  body.innerHTML = '<div class="empty">Loading recents…</div>';
  try {
    const items = await api(`/api/recents?queue_id=${encodeURIComponent(qid)}`);
    body.innerHTML = items.length
      ? `<section class="section"><h3>Recently Played</h3><div class="recent-list">${items.map((item) => itemMarkup(item, true)).join("")}</div></section>`
      : '<div class="empty">Nothing played recently.</div>';
    wirePlayable(body, [items]);
  } catch (error) {
    body.innerHTML = `<div class="empty">${escapeHtml(error.message)}</div>`;
  }
}

const SEARCH_TYPES = {
  artists: "artists", albums: "albums", songs: "tracks",
  playlists: "playlists", radio: "radio",
};

// Deliberately narrow grammar: ordinary titles and unsupported free-form
// requests remain literal catalog searches. No guessed identities or LLM.
function conversationalText(query) {
  return String(query||"").trim()
    .replace(/^(?:(?:find|show|recommend|give)(?: me)?|play)\s+(?:some\s+)?/i,"")
    .replace(/^some\s+/i,"")
    .replace(/\bmusic (?:to listen to )?while\s+/i,"music for ");
}

const DECADE_NAMES={fifties:"1950s",sixties:"1960s",seventies:"1970s",eighties:"1980s",nineties:"1990s"};
const DECADE_PATTERN="(?:[5-9]0s|(?:18|19|20)\\d0s|fifties|sixties|seventies|eighties|nineties)";
function decadeText(value) {
  const lower=value.toLowerCase();
  return DECADE_NAMES[lower]||(lower.length===3?"19"+lower:lower);
}
function normalizePeriodText(text) {
  text=text.replace(new RegExp("(\\b(?:from|in)\\s+(?:the\\s+)?)[’']?("+DECADE_PATTERN+")\\b","gi"),
    (_,prefix,period)=>prefix+decadeText(period));
  const match=new RegExp("^(.*?)[’']?\\b("+DECADE_PATTERN+")\\s+(.+)$","i").exec(text);
  if(match){
    const candidate=(match[1]+match[3]).trim();
    const style=candidate.toLowerCase().replace(/\s+(music|albums|songs|tracks|artists)$/,"").replace(/-+/g," ");
    if(GENRE_INTENT_NAMES.has(style)||parseCuratedIntent(candidate))
      return candidate+" from "+decadeText(match[2]);
  }
  return text;
}

function parseRelationIntent(query) {
  let text = conversationalText(query);
  const refinement=/\s+but\s+more\s+(upbeat|energetic|lively|mellow|relaxing|calm|romantic)\s*$/i.exec(text);
  if(refinement)text=text.slice(0,refinement.index).trim();
  if (text.length > 160) return null;
  const match = /^(?:(?:find(?: me)?|show(?: me)?|recommend(?: me)?)\s+)?(?:(artists|bands|songs|tracks)\s+(?:like|similar\s+to)|similar\s+(artists|bands|songs|tracks)\s+to)(?:\s+(.+))?$/i.exec(text);
  if (!match) return null;
  const kind = /^(artists|bands)$/i.test(match[1] || match[2]) ? "artists" : "tracks";
  if(refinement&&kind!=="tracks")return null;
  const seed=(match[3]||"").trim();
  return {kind,seed,...(refinement?{comparativeMood:refinement[1].toLowerCase()}:{})};
}

function parseEraIntent(query) {
  const text = String(query || "").trim();
  if (text.length > 160) return null;
  const stripped = normalizePeriodText(conversationalText(text));
  const patterns = [
    /^(.+?)\s+albums\s+(?:from|released in|in)\s+(?:the\s+)?((?:18|19|20)\d{2}s?)$/i,
    /^albums\s+by\s+(.+?)\s+(?:from|released in|in)\s+(?:the\s+)?((?:18|19|20)\d{2}s?)$/i,
    /^((?:18|19|20)\d{2}s?)\s+albums\s+by\s+(.+)$/i,
  ];
  for (let i=0;i<patterns.length;i++) {
    const match = patterns[i].exec(stripped);
    if (!match) continue;
    const seed = (i===2 ? match[2] : match[1]).trim();
    const period = i===2 ? match[1] : match[2];
    const from = Number(period.slice(0,4));
    const decade = /s$/i.test(period);
    if (!seed || (decade && from%10!==0)) return null;
    return {kind:"artists",seed,era:{from,to:decade?from+9:from}};
  }
  return null;
}

// This vocabulary recognizes intent only. Native genre IDs and membership
// are resolved at runtime; it does not assign a genre to any music.
const GENRE_INTENT_NAMES = new Set([
  "classic rock","acoustic folk","folk rock","soft rock","hard rock",
  "progressive rock","indie rock","alternative rock","country rock","blues rock",
  "smooth jazz","vocal jazz","cool jazz","latin jazz","bossa nova","hip hop",
  "rhythm and blues","r&b","synth pop","jazz","folk","rock","blues","classical",
  "country","pop","reggae","electronic","disco","funk","metal","soul",
  "gospel","bluegrass","ambient"
]);

function parseGenreIntent(query) {
  let text = String(query || "").trim();
  if (text.length > 160) return null;
  text = normalizePeriodText(conversationalText(text));
  const explicit = /^genre\s*:/i.test(text);
  if (explicit) text = text.replace(/^genre\s*:\s*/i,"");
  let era = null;
  const period = /\s+(?:from|in)\s+(?:the\s+)?((?:18|19|20)\d{2}s?)$/i.exec(text);
  if (period) {
    const from = Number(period[1].slice(0,4));
    const decade = /s$/i.test(period[1]);
    if (decade && from%10!==0) return null;
    era = {from,to:decade?from+9:from};
    text = text.slice(0,period.index).trim();
  }
  const suffix = /\s+(albums|artists|songs|tracks|music)$/i.exec(text);
  const category = suffix?.[1].toLowerCase();
  if (suffix) text = text.slice(0,suffix.index).trim();
  const name = text.toLowerCase().replace(/[-\s]+/g," ");
  if (!explicit && (!GENRE_INTENT_NAMES.has(name) ||
      (!suffix && !era && !name.includes(" ")))) return null;
  if (text.length > 80) return null;
  if (era && category && !["music","albums"].includes(category)) return null;
  const kind = era || category === "albums" ? "albums"
    : category === "artists" ? "artists" : "tracks";
  return {seed:text,kind,era};
}

function parseCuratedIntent(query) {
  const text=conversationalText(query);
  if (text.length>160) return null;
  if (/^(?:genres\s*(?:&|and)\s*moods|browse moods)$/i.test(text))
    return {seed:"",mode:"categories"};
  if (/^(?:recommended stations|personal stations)$/i.test(text))
    return {seed:"",mode:"stations"};
  const explicit=/^(?:discover|mood)\s*:\s*(.*)$/i.exec(text);
  if (explicit) return explicit[1].length<=80?{seed:explicit[1].trim(),mode:"context"}:null;
  // Recognize a narrow contextual request, not arbitrary title phrases.
  // Actual category/station names are returned by the provider, not guessed.
  const mood="(?:relaxing|relaxed|calm|calming|upbeat|energetic|chill|chilled|mellow|soothing|sleepy|dreamy|romantic|peaceful|easy listening|high energy|lively|feel good)";
  const occasion="(?:dinner|(?:a )?dinner party|dinner parties|(?:a )?quiet evening|quiet evenings|a party|party|bedtime|sleep|studying|study|working out|workout|focus|cooking|relaxing|a road trip|road trip|driving|in the car)";
  const context=new RegExp("^(.*?)\\s+(?:appropriate\\s+)?for\\s+"+occasion+"$","i").exec(text);
  const prefix=context?context[1]:text;
  const modifier=new RegExp("^"+mood+"\\s+","i");
  const style=prefix.replace(modifier,"").toLowerCase().replace(/\s+music$/,"").replace(/-+/g," ");
  if (text.length<=80 && (context || modifier.test(prefix)) &&
      (style==="music" || style==="acoustic rock" || GENRE_INTENT_NAMES.has(style)))
    return {seed:text,mode:"context"};
  return null;
}

// Only route compound forms here. The server is authoritative for the complete
// grammar; the client never guesses a missing seed, year or constraint.
function parsePlanIntent(query) {
  const raw=String(query||"").trim();
  if(!raw||raw.length>160)return null;
  let text=normalizePeriodText(conversationalText(raw));
  const explicit=/^discover\s*:/i.test(text);
  if(explicit)text=text.replace(/^discover\s*:\s*/i,"");
  const original=text;
  const periods=[...text.matchAll(/(?:\s*,\s*|\s+)(?:released\s+in|from|in)\s+(?:the\s+)?(?:18|19|20)\d{2}s?\b(?=\s*(?:$|,?\s*(?:similar\s+to|like|for)\s+))/gi)];
  if(periods.length===1){
    const p=periods[0];
    text=(text.slice(0,p.index)+text.slice(p.index+p[0].length)).trim();
  }
  const relation=/^(.*?)(?:\s*,\s*|\s+)(?:similar\s+to|like)(?:\s+.*)?$/i.exec(text);
  let context=(relation?relation[1]:text).trim();
  const explicitAlbums=/^(?:albums|songs|tracks)\s+(?:by|from)\s+(?:artists|bands)$/i.test(context);
  if(!relation)context=context.replace(/\s+albums(?=\s*(?:$|,?\s*for\s+))/i,"");
  // The router only identifies likely compound intents; the server validates
  // exact clause boundaries, vocabulary, exclusions and all seed constraints.
  context=context.replace(/,\s*(?=for\s+)/i," ");
  const curated=parseCuratedIntent(context);
  const genre=GENRE_INTENT_NAMES.has(context.toLowerCase().replace(/[-\s]+/g," "))||
    context.toLowerCase()==="acoustic rock"||!!parseGenreIntent(context);
  if((relation&&(curated||genre||explicitAlbums))||(periods.length&&curated)||
    (explicit&&(/\b(?:similar\s+to|like)\b/i.test(original)||/\b(?:18|19|20)\d{2}s?\b/i.test(original))))
    return {query:raw};
  return null;
}

function activePlanIntent(query = String($("#searchInput").value || "").trim()) {
  return state.searchEngine==="2"&&state.literalSearchQuery!==query?parsePlanIntent(query):null;
}

function activeCuratedIntent(query = String($("#searchInput").value || "").trim()) {
  return state.searchEngine === "2" && state.literalSearchQuery !== query
    ? parseCuratedIntent(query) : null;
}

function activeGenreIntent(query = String($("#searchInput").value || "").trim()) {
  return state.searchEngine === "2" && state.literalSearchQuery !== query
    ? parseGenreIntent(query) : null;
}

function activeRelationIntent(query = String($("#searchInput").value || "").trim()) {
  return state.searchEngine === "2" && state.literalSearchQuery !== query
    ? parseRelationIntent(query) || parseEraIntent(query) : null;
}

function eraLabel(era) {
  return era.from === era.to ? String(era.from) : era.from + "–" + era.to;
}

function searchArtistKey(name) {
  return String(name || "").normalize("NFKD").replace(/\p{M}/gu, "")
    .toLowerCase().replace(/['’]/g, "").replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim().replace(/^the\s+/, "");
}

function openSearchArtist(artist) {
  if (artist) void openSearchDetail(artist,"artists");
}

function searchAvailabilityLabel(item) {
  if (item?.search_availability === "reported_unavailable") return "Marked unavailable";
  if (String(item?.uri || "").startsWith("library://") ||
      item?.search_availability === "unknown") return "Playback unverified";
  return "";
}

function searchSourceLabel(item) {
  const scheme = String(item?.uri || "").split("://")[0];
  const provider = scheme.split("--")[0];
  const label = {apple_music: "Apple Music", spotify: "Spotify", library: "Library"}[provider]
    || "Source";
  const album = item?.album?.name;
  return [label, album, searchAvailabilityLabel(item)].filter(Boolean).join(" · ");
}

function contextEvidenceMarkup(entry) {
  const evidence=entry?.context_evidence;
  if (!evidence || !Array.isArray(evidence.matched) || !Array.isArray(evidence.missing)) return "";
  const parts=evidence.matched.map(m=>String(m.value)+" ("+
    (m.origin==="category"?(m.category_name?"category: "+String(m.category_name):"category name"):
      m.origin==="description"?"provider description":"title")+
    (m.match==="alias"||m.origin==="description"?": "+String(m.phrase):"")+")");
  const missing=evidence.missing.map(m=>String(m.value));
  return '<div class="search-edition context-evidence">'+escapeHtml(
    (parts.length?"Evidence: "+parts.join(" · "):"No matching facet evidence")+
    (missing.length?". Unconfirmed: "+missing.join(", "):""))+'</div>'+
    (Array.isArray(entry.context_conflicts)&&entry.context_conflicts.length
      ?'<div class="search-edition">Context mismatch: '+escapeHtml(entry.context_conflicts.join(" · "))+'</div>':"")+
    (Array.isArray(entry.curated_categories)&&entry.curated_categories.length
      ?'<div class="search-edition">Found in: '+escapeHtml(entry.curated_categories.map(c=>c.name).join(" · "))+'</div>':"")+
    (Array.isArray(entry.catalog_queries)&&entry.catalog_queries.length
      ?'<div class="search-edition">Catalog query: '+escapeHtml(entry.catalog_queries.join(" · "))+'</div>':"");
}

function planEvidenceMarkup(item) {
  const evidence=item?.plan_evidence;
  if(!evidence||!Array.isArray(evidence.matched)||!Array.isArray(evidence.missing))return "";
  const origins={genre_metadata:"provider genre",library_taxonomy:"library genre",
    library_metadata:"library item genre",release_year:"reported release year",
    album_release_year:"reported album edition year",native_relation:"native similar artist"};
  const matched=evidence.matched.map(m=>String(m.value)+" ("+
    (m.match==="subgenre"?"subgenre of requested style; ":"")+
    (origins[m.origin]||"evidence")+": "+String(m.phrase)+")");
  const missing=evidence.missing.map(m=>String(m.value));
  const supporting=Array.isArray(evidence.supporting)?evidence.supporting.filter(m=>m.kind==="genre_family")
    .map(m=>"Broader "+(origins[m.origin]||"genre")+" label: "+String(m.phrase)):[];
  return '<div class="search-edition plan-evidence">'+escapeHtml(
    (matched.length?"Evidence: "+matched.join(" · "):"No matching evidence")+
    (supporting.length?". "+supporting.join(" · "):"")+
    (missing.length?". Unconfirmed: "+missing.join(", "):""))+'</div>'+
    (Array.isArray(item.related_artists)&&item.related_artists.length
      ?'<div class="search-edition">Related artist listing: '+escapeHtml(item.related_artists.map(a=>a.name).join(" · "))+'</div>':"")+
    (item.plan_album?'<div class="search-edition">Album edition: '+escapeHtml(item.plan_album.name)+
      (item.plan_album.year?" · "+escapeHtml(String(item.plan_album.year)):"")+'</div>':"");
}

function searchServiceMarkup(item) {
  // Use the actual result URI and original consolidated source URIs. A
  // shared-library provider mapping alone is not a native catalog result.
  const labels = [
    ["apple_music", "Apple Music", "apple"],
    ["spotify", "Spotify", "spotify"],
    ["library", "Library", "library"],
  ];
  const domains = new Set([item, ...(Array.isArray(item?.search_sources) ? item.search_sources : [])]
    .map(source => String(source?.uri || "").split("://")[0].split("--")[0]));
  const chips = labels.filter(([domain]) => domains.has(domain))
    .map(([, label, style]) => '<span class="search-service search-service-' + style + '">' + label + '</span>');
  if (!chips.length) return "";
  return '<div class="search-services" aria-label="Music sources">' + chips.join("") + '</div>';
}

function searchItemMarkup(item, row = false, showSource = false) {
  const sources = Array.isArray(item.search_sources) ? item.search_sources : [];
  const edition = [item.version,item.year].filter(Boolean).join(" · ");
  const version = edition ? '<div class="search-edition">' +
    escapeHtml(edition) + '</div>' : "";
  const status = searchAvailabilityLabel(item);
  const availability = status ? '<div class="search-edition">' +
    escapeHtml(status) + '</div>' : "";
  const services = searchServiceMarkup(item);
  const sourceLabel = showSource && item.album?.name ? '<div class="search-edition">' +
    escapeHtml(item.album.name) + '</div>' : "";
  const contextEvidence=contextEvidenceMarkup(item)+planEvidenceMarkup(item)+
    (item.recommendation_artist?.name?'<div class="search-edition">From related artist: '+
      escapeHtml(item.recommendation_artist.name)+
      (item.recommendation_genre_overlap===true?" · Shared genre label or family":"")+'</div>':"")+
    (item.seed_library_mapping===true?'<div class="search-edition">Linked in shared library</div>':"");
  if (!sources.length && !version && !availability && !sourceLabel && !contextEvidence)
    return itemMarkup(item, row, services);
  const options = sources.length > 1
    ? '<details class="search-sources"><summary>' + sources.length +
      ' matching sources</summary>' + sources.map((source) =>
        '<button type="button" class="search-source playable" data-uri="' +
        escapeHtml(source.uri) + '">' + escapeHtml(searchSourceLabel(source)) +
        '</button>').join("") + '</details>'
    : "";
  return '<div class="search-result">' + itemMarkup(item, row, services) + version +
    availability + sourceLabel + contextEvidence + options + '</div>';
}

function searchSection(title, kind, items, row = false, total = 0, showSource = false) {
  const more = total ? '<button type="button" class="search-see-all" data-search-all="' +
    kind + '">See all ' + total + '</button>' : "";
  return '<section class="section" data-search-kind="' + kind + '"><div class="search-section-heading"><h3>' +
    title + '</h3>' + more + '</div><div class="' + (row ? "recent-list" : "grid") + '">' +
    items.map((item) => searchItemMarkup(item, row, showSource)).join("") + '</div></section>';
}

function searchCorrectionMarkup(data) {
  if (typeof data?.suggested_query !== "string" || !data.suggested_query.trim()) return "";
  const prefix=data.correction_reason==="artist_alternative"?"Also try: ":"Likely match: ";
  return '<div class="search-correction">'+prefix+'<button type="button" id="searchCorrection">' +
    escapeHtml(data.suggested_query) + '</button><span>Search this spelling</span></div>';
}

function applySearchCorrection(data) {
  if (state.searchResults !== data || !data?.suggested_query) return;
  const intent = activeRelationIntent();
  $("#searchInput").value = intent?.era
    ? data.suggested_query + " albums from " + intent.era.from + (intent.era.from===intent.era.to?"":"s")
    : intent ? (intent.kind === "artists" ? "Artists like " : "Songs like ") + data.suggested_query : data.suggested_query;
  state.literalSearchQuery = null;
  state.artistFilter = null;
  state.searchType = "all";
  syncSearchType();
  void submitSearch();
}

const SEARCH_PREFERENCE_PROFILES = new Set(["david", "kaelah", "alexis"]);
const SEARCH_PREFERENCE_LIMIT = 48;

function preferenceKey(profile) {
  return SEARCH_PREFERENCE_PROFILES.has(profile)
    ? "family-music-search-preferences-v1-" + profile : null;
}

function validPreferenceUri(uri) {
  return typeof uri === "string" && uri.length <= 240 &&
    /^[a-z0-9_][a-z0-9_-]*:\/\/(artist|album|track)\/[^\s]+$/i.test(uri);
}

function readSearchPreferences(profile) {
  const key = preferenceKey(profile);
  if (!key) return {enabled:false, entries:[]};
  try {
    const value = JSON.parse(localStorage.getItem(key) || "null");
    if (value?.enabled !== true) return {enabled:false, entries:[]};
    const entries = Array.isArray(value.entries) ? value.entries : [];
    return {enabled:true, entries:entries.filter(entry =>
      Array.isArray(entry) && entry.length === 2 && validPreferenceUri(entry[0]) &&
      Number.isInteger(entry[1]) && entry[1] > 0 && entry[1] <= 10
    ).slice(-SEARCH_PREFERENCE_LIMIT)};
  } catch (_) { return {enabled:false, entries:[]}; }
}

function writeSearchPreferences(profile, value) {
  const key = preferenceKey(profile);
  if (!key) return false;
  try {
    localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch (_) { return false; }
}

function recordSearchPreference(profile, epoch, item) {
  if (state.searchProfile !== profile || state.searchPreferenceEpoch !== epoch ||
      state.searchEngine !== "2") return;
  const prefs = readSearchPreferences(profile);
  if (!prefs.enabled || !validPreferenceUri(item?.uri)) return;
  const keys = new Set([item.uri, ...(item.artists || []).map(a => a?.uri)]
    .filter(validPreferenceUri));
  const entries = new Map(prefs.entries);
  for (const key of keys) {
    const count = Math.min(10, (entries.get(key) || 0) + 1);
    entries.delete(key);
    entries.set(key, count);
  }
  writeSearchPreferences(profile, {enabled:true,
    entries:[...entries].slice(-SEARCH_PREFERENCE_LIMIT)});
}

function personalizeSearchItems(items, kind, topUri, prefs) {
  if (!prefs.enabled || !["tracks", "albums"].includes(kind)) return items;
  const counts = new Map(prefs.entries);
  const score = item => {
    const sources = [item, ...(item.search_sources || [])];
    const exact = Math.max(0, ...sources.map(source => counts.get(source.uri) || 0));
    const artist = Math.max(0, ...sources.flatMap(source =>
      (source.artists || []).map(a => counts.get(a?.uri) || 0)));
    return exact * 2 + artist;
  };
  // Reorder only contiguous equal-relevance runs; never move the server's
  // Top Result, alter identity, promote weak matches or change provider routing.
  const out = [...items];
  for (let start = 0; start < out.length;) {
    const relevance = out[start].search_relevance;
    if (!Number.isInteger(relevance) || relevance < 75 || out[start].uri === topUri) {
      start++;
      continue;
    }
    let end = start + 1;
    while (end < out.length && out[end].search_relevance === relevance &&
           out[end].uri !== topUri) end++;
    const run = out.slice(start, end).sort((a, b) => score(b) - score(a));
    out.splice(start, end - start, ...run);
    start = end;
  }
  return out;
}

function syncSearchPreferences() {
  const enabledProfile = state.searchEngine === "2" && preferenceKey(state.searchProfile);
  $("#searchPreferenceControls").hidden = !enabledProfile;
  const prefs = readSearchPreferences(state.searchProfile);
  $("#personalizeSearch").checked = !!enabledProfile && prefs.enabled;
  $("#resetSearchPreferences").disabled = !prefs.enabled || !prefs.entries.length;
}

function catalogProgressNotice(meta) {
  if (!meta?.source_states) return "";
  const labels = {library:"Library", apple_music:"Apple Music", spotify:"Spotify"};
  const status = {pending:"searching…", results_returned:"results", no_library_matches:"no matches",
    empty_or_unconfirmed:"no results / unconfirmed", request_failed:"request failed"};
  const sources = Object.entries(labels).map(([key,label]) =>
    '<span class="catalog-source-state">' + label + ' · ' +
    (status[meta.source_states[key]] || "unknown") + '</span>').join("");
  const message = meta.stream_interrupted ? "Search interrupted · showing received results"
    : meta.stage === "stream" ? "Updating results…" : meta.status === "partial"
      ? "Some catalog results may be missing" : "Catalog results";
  const scopeNote = meta.scope_filtered_count
    ? '<p>Results outside the selected account or service were excluded.</p>'
    : meta.account_catalog_may_be_incomplete ? '<p>Selected account catalog coverage may be limited.</p>' : "";
  return '<div class="catalog-progress"><strong>' + message + '</strong><div>' + sources +
    '</div>' + scopeNote + '</div>';
}

function syncClearSearch() {
  $("#clearSearch").hidden = !$("#searchInput").value;
}

function resetSearchText() {
  state.literalSearchQuery = null;
  closeSearchDetail();
  closeSearchOptions();
  scrollSearchToTop();
  cancelSearch();
  state.searchResults = null;
  $("#searchBody").innerHTML = "";
  if (state.artistFilter && searchArtistKey($("#searchInput").value) !==
      searchArtistKey(state.artistFilter)) {
    state.artistFilter = null;
    state.searchType = state.searchEngine === "legacy" ? "albums" : "all";
    syncSearchType();
  }
  syncClearSearch();
}

function clearSearchText() {
  $("#searchInput").value = "";
  state.artistFilter = null;
  state.searchType = state.searchEngine === "legacy" ? "albums" : "all";
  syncSearchType();
  resetSearchText();
  $("#searchInput").focus?.();
}

function closeSearchDetail() {
  const scroll = state.searchDetail?.scrollTop;
  state.searchDetailController?.abort();
  state.searchDetailController = null;
  state.searchDetail = null;
  $("#searchDetail").hidden = true;
  $("#searchView").classList.remove("detail-open");
  $("#searchDetailBody").innerHTML = "";
  if (scroll !== undefined) $("#searchScroll").scrollTop = scroll;
}

function detailSourceHint(item) {
  const domain = String(item?.uri || "").split("://")[0];
  if (!["apple_music", "spotify"].includes(domain)) return "";
  const instances = [...new Set((item.provider_instances || []).filter(
    instance => typeof instance === "string" && instance.startsWith(domain + "--")
  ))];
  return instances.length === 1 ? instances[0] : "";
}

function detailDuration(seconds) {
  const n = Number(seconds);
  return Number.isFinite(n) && n > 0
    ? Math.floor(n / 60) + ":" + String(Math.floor(n % 60)).padStart(2,"0") : "";
}

function renderSearchDetail() {
  const context = state.searchDetail;
  if (!context) return;
  $("#searchDetailTitle").textContent = context.era ? "Albums by release year" : context.kind === "artists" ? "Artist" : "Album details";
  $("#closeSearchDetail").textContent = context.parent ? (context.parent.kind === "artists" ? "‹ Artist" : "‹ Song") : "‹ Search";
  if (context.kind === "artists") {
    renderArtistDetail(context);
    return;
  }
  const {item,kind,data,error} = context;
  const selected = data?.selected || item;
  const album = data?.album || (kind === "albums" ? item : null);
  const art = mediaImage(album || selected);
  const title = album?.name || selected.album?.name || selected.name || "Music";
  const artist = (album?.artists || selected.artists || []).map(a=>a.name).filter(Boolean).join(", ");
  const subtitle = [artist, album?.version, album?.year].filter(Boolean).join(" · ");
  const tracks = Array.isArray(data?.tracks) ? data.tracks : [];
  const destination = selectedPlayer();
  const playables = [];
  const playButton = (media,label,cls="detail-play") => {
    if (!media?.uri) return "";
    const index = playables.push(media) - 1;
    return '<button type="button" class="' + cls + '" data-detail-play="' + index + '">' +
      escapeHtml(label) + '</button>';
  };
  const actions = data
    ? '<div class="detail-actions">' +
      (kind === "tracks" ? playButton(data.selected,"▶ Play song") : "") +
      playButton(data.album,"▶ Play album","detail-play secondary") + '</div>'
    : "";
  let lastDisc = null;
  const multiDisc = new Set(tracks.map(t=>t.disc_number || 1)).size > 1;
  const list = tracks.map((track,i)=>{
    const disc = track.disc_number || 1;
    const header = multiDisc && disc !== lastDisc ? '<h4>Disc ' + disc + '</h4>' : "";
    lastDisc = disc;
    const index = playables.push(track) - 1;
    const highlighted = track.uri === selected.uri && kind === "tracks";
    const status = searchAvailabilityLabel(track);
    return header + '<button type="button" class="detail-track' + (highlighted?" selected":"") +
      '" data-detail-play="' + index + '" aria-label="Play ' + escapeHtml(track.name || "track") +
      '"><span class="detail-number">' + (track.track_number || i+1) +
      '</span><span class="detail-track-copy"><strong>' + escapeHtml(track.name || "Track") +
      '</strong>' + (status ? '<small>' + escapeHtml(status) + '</small>' : '') +
      '</span><span class="detail-duration">' + escapeHtml(detailDuration(track.duration)) +
      '</span><span aria-hidden="true" class="detail-track-play">▶</span></button>';
  }).join("");
  const body = $("#searchDetailBody");
  body.innerHTML = '<div class="detail-hero"><div class="detail-art">' +
    (art ? '<img src="' + escapeHtml(art) + '" alt="">' : '♪') +
    '</div><div class="detail-heading"><h2>' + escapeHtml(title) + '</h2><p>' +
    escapeHtml(subtitle) + '</p>' +
    (kind === "tracks" ? '<p class="detail-selected-song">Selected song: ' + escapeHtml(selected.name || "") + '</p>' : '') +
    '<p>' + escapeHtml(searchSourceLabel(data?.album || selected)) + '</p></div></div>' +
    '<p class="detail-destination">Play on ' + escapeHtml(destination ? playerName(destination) : "selected speaker") + '</p>' +
    actions +
    (kind === "tracks" && data && state.searchEngine === "2"
      ? renderDiscoveryMarkup(context) : "") +
    (error ? '<div class="empty">' + escapeHtml(error) + '<button type="button" id="retrySearchDetail">Retry</button></div>'
      : !data ? '<div class="empty">Loading album and songs…</div>'
      : (data.notice ? '<p class="detail-notice">' + escapeHtml(data.notice) + '</p>' : '') +
        (tracks.length ? '<h3>Songs (' + tracks.length + ')</h3><div class="detail-tracks">' + list + '</div>' : '') +
        (data.truncated ? '<p class="detail-notice">Showing up to 200 tracks.</p>' : ''));
  wireDiscovery(body,context);
  body.querySelector("#retrySearchDetail")?.addEventListener("click",()=>void openSearchDetail(item,kind,{replace:true,discover:context.autoDiscover}));
  body.querySelectorAll("[data-detail-play]").forEach(button=>button.addEventListener("click",async()=>{
    if (state.searchDetail !== context || state.pendingUri || searchScopeKey() !== context.key) return;
    const media = playables[Number(button.dataset.detailPlay)];
    if (!media) return;
    await playItem(media,button,accepted=>recordSearchPreference(context.profile,context.epoch,accepted));
  }));
}

function renderDiscoveryMarkup(context) {
  const discovery = context.discovery;
  const isArtist = context.kind === "artists";
  const label = isArtist ? "Similar artists" : "Similar songs";
  const noun = isArtist ? "artist" : "song";
  const key = isArtist ? "artists" : "tracks";
  if (!discovery) return '<div class="artist-listing"><button type="button" class="artist-source" id="discoverSongs">' + label + '</button></div>';
  const data = discovery.data;
  const choices = data?.catalog_choices || discovery.choices || [];
  const selected = data?.catalog?.uri || discovery.catalog;
  const sources = choices.map((choice,i) => '<button type="button" class="artist-source' +
    (choice.uri === selected ? ' active' : '') + '" data-discovery-source="' + i +
    '" aria-pressed="' + String(choice.uri === selected) + '">' + escapeHtml(choice.label) + '</button>').join("");
  const notes = {choose_source:"Choose a linked music source.",no_verified_source:"No verified source for this " + noun + ".",
    empty_or_unconfirmed:"No " + label.toLowerCase() + " returned; availability is unconfirmed.",
    limited:"Some entries could not be verified or the limit was reached.",
    request_failed:label + " unavailable. Try again later.",
    unsupported:"This music service does not provide " + label.toLowerCase() + " through Music Assistant."};
  const note = discovery.loading ? "Finding " + label.toLowerCase() + "…" : discovery.error || notes[data?.status] || "";
  const broader = !isArtist && Array.isArray(data?.related_tracks)?data.related_tracks:[];
  const broaderNote = {limited:"Some related artist listings could not be retrieved.",
    request_failed:"Related artist songs are temporarily unavailable.",
    unverified_artist:"No single verified artist link for broader discovery.",
    empty_or_unconfirmed:"No additional related artist songs returned."}[data?.related_status]||"";
  return '<section class="artist-listing" data-discovery-list aria-label="' + label + '"><h3>' + label + '</h3>' +
    (sources ? '<div class="artist-sources">' + sources + '</div>' : '') +
    (note ? '<p class="detail-notice">' + escapeHtml(note) + '</p>' : '') +
    (context.comparativeMood?'<p class="detail-notice">Requested more '+escapeHtml(context.comparativeMood)+
      ' music. Comparative mood is not available from the provider; these recommendations are not filtered for that constraint.</p>':"")+
    (data?.[key]?.length ? '<p class="detail-notice">Recommendations returned for this ' + noun + '.</p>' +
      '<div data-direct-discovery>'+searchSection(label + " (" + data[key].length + ")",key,data[key],true)+'</div>' : '') +
    (!isArtist&&broaderNote?'<p class="detail-notice">'+escapeHtml(broaderNote)+'</p>':"")+
    (broader.length?'<div data-related-discovery><p class="detail-notice">Explore top songs from artists related to '+
      escapeHtml(data.related_anchor?.name||"the credited artist")+
      '. Artist relationships and genre overlap are not verified song-level similarity.</p>'+
      searchSection("Songs by related artists ("+broader.length+")","tracks",broader,true)+'</div>':"")+
    (!discovery.loading && (discovery.error || data?.status === "request_failed")
      ? '<button type="button" class="artist-source" id="discoverSongs">Retry ' + label.toLowerCase() + '</button>' : '') + '</section>';
}

function wireDiscovery(body,context) {
  const discovery = context.discovery;
  body.querySelector("#discoverSongs")?.addEventListener("click",()=>
    void loadDiscovery(context,discovery?.catalog || ""));
  const choices = discovery?.data?.catalog_choices || discovery?.choices || [];
  body.querySelectorAll("[data-discovery-source]").forEach(button=>button.addEventListener("click",()=>{
    const choice = choices[Number(button.dataset.discoverySource)];
    if (!choice || discovery?.loading || choice.uri === discovery?.data?.catalog?.uri) return;
    void loadDiscovery(context,choice.uri);
  }));
  const key = context.kind === "artists" ? "artists" : "tracks";
  const items = discovery?.data?.[key] || [];
  const section = body.querySelector('[data-direct-discovery] [data-search-kind]');
  if (section && items.length) wirePlayable(section,[items],null,media=>{
    if (state.searchDetail !== context || searchScopeKey() !== context.key) return;
    return openSearchDetail(media,key,{parent:context});
  });
  const broader = body.querySelector('[data-related-discovery] [data-search-kind]');
  const related = key==="tracks" && discovery?.data?.related_tracks || [];
  if (broader && related.length) wirePlayable(broader,[related],null,media=>{
    if (state.searchDetail !== context || searchScopeKey() !== context.key) return;
    return openSearchDetail(media,"tracks",{parent:context});
  });
}

async function loadDiscovery(context,catalog) {
  if (state.searchDetail !== context || context.discovery?.loading ||
      searchScopeKey() !== context.key || !["artists","tracks"].includes(context.kind) || !context.data?.selected?.uri) return;
  state.searchDetailController?.abort();
  const controller = new AbortController();
  state.searchDetailController = controller;
  const choices = context.discovery?.data?.catalog_choices || context.discovery?.choices || [];
  context.discovery = {loading:true,catalog,choices};
  const rerender = () => {
    const scroll = $("#searchDetail").scrollTop;
    renderSearchDetail();
    $("#searchDetail").scrollTop = scroll;
  };
  rerender();
  try {
    // Artist browsing may select a linked native source. Discovery follows
    // that visible selection, not the original shared-library anchor.
    const uri = context.discoverySeedUri || (context.kind === "artists"
      ? context.data.catalog?.uri || context.data.selected.uri : context.data.selected.uri);
    const params = new URLSearchParams({uri,profile:context.profile,
      provider:context.provider,source:detailSourceHint(context.data.selected),catalog});
    const data = await api("/api/search-discovery?" + params,{signal:controller.signal});
    if (state.searchDetail !== context || controller.signal.aborted || searchScopeKey() !== context.key) return;
    context.discovery = {data,catalog,choices};
    rerender();
  } catch (error) {
    if (state.searchDetail === context && !controller.signal.aborted && searchScopeKey() === context.key) {
      context.discovery = {error:error.message,catalog,choices};
      rerender();
    }
  } finally {
    if (state.searchDetailController === controller) state.searchDetailController = null;
  }
}

function backSearchDetail() {
  const context = state.searchDetail;
  if (!context?.parent) {
    closeSearchDetail();
    return;
  }
  state.searchDetailController?.abort();
  state.searchDetailController = null;
  state.searchDetail = context.parent;
  renderSearchDetail();
  $("#searchDetail").scrollTop = context.parentScroll;
}

function eraDetailMarkup(context) {
  const era = context.data?.era;
  const label = eraLabel(context.era);
  let summary = "Reported album release years may refer to the original album, not this edition or song recording dates.";
  if (era?.choose_source) summary = "Choose a catalog above to see albums released in this period.";
  else if (era && context.data?.section_states?.albums !== "request_failed") {
    summary = era.matched + " matching albums from " + era.scanned + " verified catalog entries. " +
      (era.unknown_year ? era.unknown_year + " without a valid year excluded. " : "") +
      (era.outside_era ? era.outside_era + " outside the period excluded. " : "") +
      (era.other_release ? era.other_release + " singles, EPs or other releases excluded. " : "") +
      summary + " Provider dates and release classifications may vary.";
  }
  return '<div class="relation-intent era-summary"><strong>' + escapeHtml(label) +
    '</strong><p>' + escapeHtml(summary) + '</p></div>';
}

function renderArtistDetail(context) {
  const {item,data,error} = context;
  const artist = data?.selected || item;
  const art = mediaImage(artist);
  const choices = data?.catalog_choices || context.choices || [];
  const chosen = data?.catalog?.uri || context.catalog;
  const sources = choices.map((choice,i) =>
    '<button type="button" class="artist-source' + (choice.uri === chosen ? " active" : "") +
    '" data-artist-source="' + i + '" aria-pressed="' + String(choice.uri === chosen) +
    '">' + escapeHtml(choice.label) + '</button>').join("");
  const tracks = data?.top_tracks || [];
  const albums = data?.albums || [];
  const status = key => {
    const value = data?.section_states?.[key];
    return value === "request_failed" ? "Listing unavailable. Retry to load again."
      : value === "limited" ? "Some entries were omitted or the display limit was reached."
      : value === "empty_or_unconfirmed" ? "No entries returned; availability is unconfirmed." : "";
  };
  const sections = [];
  const groups = [];
  const add = (title,kind,items,key,row=false) => {
    const note = status(key);
    if (!items.length && !note) return;
    sections.push('<div class="artist-listing">' +
      (items.length ? searchSection(title + " (" + items.length + ")",kind,items,row)
        : '<h3>' + escapeHtml(title) + '</h3>') +
      (note ? '<p class="detail-notice">' + escapeHtml(note) + '</p>' : '') + '</div>');
    if (items.length) groups.push({kind,items});
  };
  if (!context.era) add(data?.tracks_label || "Top songs","tracks",tracks,"top_tracks",true);
  const albumGroups = [
    ["Albums","album"], ["Singles and EPs","single"], ["Compilations","compilation"],
    ["Live albums","live"], ["Soundtracks","soundtrack"], ["Other releases","other"]
  ];
  for (const [title,type] of albumGroups) {
    const group = albums.filter(album => type === "other"
      ? !["album","single","ep","compilation","live","soundtrack"].includes(album.album_type)
      : type === "single" ? ["single","ep"].includes(album.album_type) : album.album_type === type);
    if (group.length) add(title,"albums",group,"");
  }
  if (context.era && data && !data.era?.choose_source && !albums.length && data.section_states?.albums !== "request_failed") {
    sections.push('<p class="detail-notice">No verified albums in this release-year range were returned by this source.</p>');
  }
  if (data && status("albums")) sections.push('<p class="detail-notice">' + escapeHtml(status("albums")) + '</p>');
  const retry = error || Object.values(data?.section_states || {}).some(s=>s==="request_failed");
  const body = $("#searchDetailBody");
  body.innerHTML = '<div class="detail-hero"><div class="detail-art artist-art">' +
    (art ? '<img src="' + escapeHtml(art) + '" alt="">' : '♪') +
    '</div><div class="detail-heading"><h2>' + escapeHtml(artist.name || "Artist") +
    '</h2><p>' + escapeHtml(data?.catalog?.label || searchSourceLabel(artist)) +
    '</p></div></div>' +
    (sources ? '<div class="artist-sources" aria-label="Artist catalog source">' + sources + '</div>' : '') +
    (data ? '<p class="detail-notice">Catalog entries returned by this source; completeness is not guaranteed. Different editions remain separate.</p>' : '') +
    (context.era ? eraDetailMarkup(context) : "") +
    (data && state.searchEngine === "2" && !context.era ? renderDiscoveryMarkup(context) : "") +
    (error ? '<p class="detail-notice">' + escapeHtml(error) + '</p>'
      : !data ? '<div class="empty">Loading artist catalog…</div>' : sections.join("")) +
    (retry ? '<button type="button" id="retrySearchDetail">Retry catalog</button>' : '');
  wireDiscovery(body,context);
  body.querySelector("#retrySearchDetail")?.addEventListener("click",()=>
    void openSearchDetail(item,"artists",{catalog:chosen,replace:true,choices,era:context.era,discover:context.autoDiscover && !data}));
  body.querySelectorAll("[data-artist-source]").forEach(button=>button.addEventListener("click",()=>{
    const choice = choices[Number(button.dataset.artistSource)];
    if (state.searchDetail !== context || !choice || choice.uri === chosen) return;
    void openSearchDetail(item,"artists",{catalog:choice.uri,replace:true,choices,era:context.era});
  }));
  [...body.querySelectorAll("[data-search-kind]")].filter(section=>!section.closest("[data-discovery-list]")).forEach((section,index)=>{
    const {kind,items} = groups[index];
    wirePlayable(section,[items],null,media=>{
      if (state.searchDetail !== context || searchScopeKey() !== context.key) return;
      return openSearchDetail(media,kind,{parent:context});
    });
  });
}

async function openSearchDetail(item, kind, options = {}) {
  if (!item?.uri || !["artists","albums","tracks"].includes(kind) || state.view !== "search") return;
  state.searchDetailController?.abort();
  const controller = new AbortController();
  const previous = state.searchDetail;
  // A child navigation aborts the parent's pending discovery. On Back
  // the parent must offer the action again instead of loading forever.
  if (previous?.discovery?.loading) previous.discovery = null;
  const context = {item,kind,profile:state.searchProfile,epoch:state.searchPreferenceEpoch,
    provider:state.provider,key:searchScopeKey(),data:null,error:null,
    parent:options.parent || (options.replace ? previous?.parent : null),
    parentScroll:options.parent ? $("#searchDetail").scrollTop : previous?.parentScroll,
    catalog:options.catalog || "",choices:options.choices || [],autoDiscover:options.discover === true,
    era:kind === "artists" ? options.era || null : null,
    comparativeMood:options.comparativeMood||(options.replace?previous?.comparativeMood:"")||"",
    scrollTop:previous?.scrollTop ?? $("#searchScroll").scrollTop};
  state.searchDetail = context;
  state.searchDetailController = controller;
  closeSearchOptions();
  $("#searchInput").blur?.();
  $("#searchDetail").hidden = false;
  $("#searchView").classList.add("detail-open");
  $("#searchDetail").scrollTop = 0;
  renderSearchDetail();
  try {
    const params = new URLSearchParams({uri:item.uri,profile:context.profile,
      provider:context.provider,source:detailSourceHint(item)});
    if (context.catalog) params.set("catalog",context.catalog);
    if (context.era) params.set("era",context.era.from+"-"+context.era.to);
    const data = await retryCatalogAdmission(
      () => api("/api/search-detail?" + params, {signal:controller.signal}), controller.signal, true);
    if (state.searchDetail !== context || controller.signal.aborted ||
        state.view !== "search" || searchScopeKey() !== context.key) return;
    if (!data?.selected?.uri) throw new Error("Music details unavailable");
    if (context.era && (data.era?.from !== context.era.from || data.era?.to !== context.era.to)) {
      throw new Error("Release-year results unavailable. Retry catalog.");
    }
    context.data = data;
    // Explicit seed selection authorizes a bounded read, never playback.
    // Keep a shared seed as the anchor so a native source is explicitly chosen.
    if (context.autoDiscover) context.discoverySeedUri = data.selected.uri;
    renderSearchDetail();
    if (context.autoDiscover) await loadDiscovery(context,"");
  } catch (error) {
    if (state.searchDetail === context && !controller.signal.aborted) {
      context.error = error.message;
      renderSearchDetail();
    }
  } finally {
    if (state.searchDetailController === controller) state.searchDetailController = null;
  }
}

function relationNotice(data,intent) {
  const preview = data.search_meta?.stage === "library";
  const partial = data.search_meta?.status === "partial" || data.search_meta?.full_failed;
  const streaming = data.search_meta?.stage === "stream";
  if (partial) return "Some catalog matches may be missing. Search again to retry.";
  if (preview && data.search_meta?.full_pending) return "Library matches; expanding to the full catalog…";
  if (streaming) return "Catalog matches are still arriving.";
  if (preview) return "Library matches only.";
  if (data.search_meta?.account_catalog_may_be_incomplete) return "Account catalog results may be limited.";
  return "";
}

function showRelationSeeds(data,intent) {
  const body = $("#searchBody");
  const key = searchScopeKey();
  const query = $("#searchInput").value.trim();
  const noun = intent.kind === "artists" ? "artist" : "song";
  const label = intent.era ? "Albums released in " + eraLabel(intent.era) : intent.kind === "artists" ? "Find similar artists" : "Find similar songs";
  const items = Array.isArray(data[intent.kind]) ? data[intent.kind].slice(0,40) : [];
  const note = relationNotice(data,intent);
  body.innerHTML = '<div class="relation-intent"><strong>' + label + '</strong>' +
    (intent.seed ? '<p>Choose the matching ' + noun + ' for <b>' + escapeHtml(intent.seed) +
      '</b>. Profile and service filters still apply; shared items ask you to choose a source.</p>'
      : '<p>Enter a ' + noun + ' name to find related music.</p>') +
    (intent.comparativeMood?'<p>Requested more '+escapeHtml(intent.comparativeMood)+
      ' music. Native recommendations are available, but comparative mood cannot be verified.</p>':"")+
    '<button type="button" class="artist-source" id="literalSearch">Search original text instead</button></div>' +
    catalogProgressNotice(data.search_meta) +
    (note ? '<p class="detail-notice">' + escapeHtml(note) + '</p>' : '') +
    searchCorrectionMarkup(data) +
    (items.length ? searchSection("Choose a " + noun,intent.kind,items,true,0,true)
      : intent.seed ? '<div class="empty">No matching ' + noun + ' returned yet.</div>' : '');
  body.querySelector("#literalSearch")?.addEventListener("click",()=>{
    if (searchScopeKey() !== key) return;
    state.literalSearchQuery = query;
    void submitSearch();
  });
  body.querySelector("#searchCorrection")?.addEventListener("click",()=>applySearchCorrection(data));
  const section = body.querySelector("[data-search-kind]");
  if (section) wirePlayable(section,[items.flatMap(item=>[item,...(item.search_sources || [])])],null,item=>{
    if (state.searchResults !== data || searchScopeKey() !== key || state.view !== "search") return;
    return openSearchDetail(item,intent.kind,{discover:!intent.era,era:intent.era,
      comparativeMood:intent.comparativeMood});
  });
}

function genreScopeSupported() {
  return state.searchProfile === "all" && state.provider === "all";
}

function showGenreResults(data,intent) {
  const body = $("#searchBody");
  const key = searchScopeKey();
  const raw = $("#searchInput").value.trim();
  const era = intent.era;
  const kinds = {artists:"Artists",albums:"Albums",tracks:"Songs"};
  const librarySupported = genreScopeSupported();
  const status = data?.status;
  const sources = Array.isArray(data?.sources) ? data.sources : [];
  const source = data?.source;
  const choices = librarySupported && Array.isArray(data?.choices) ? data.choices : [];
  const selected = librarySupported ? data?.selected : null;
  const kind = Object.hasOwn(kinds,data?.kind) ? data.kind : intent.kind;
  const items = Array.isArray(data?.items) ? data.items : [];
  const active = () => state.searchResults === data && searchScopeKey() === key && state.view === "search";
  const notes = {
    loading:"Searching music genres…",
    choose_source:"Choose a streaming account. The shared library is available only with Everyone and All services.",
    scope_unsupported:"No supported catalog in this scope; choose another account yourself.",
    choose_genre:"Choose a streaming account or matching library genre.",
    empty_or_unconfirmed:source ? "No matching native candidates returned; catalog coverage may be incomplete."
      : selected ? "No matching library entries returned for this selection." : "No matching populated music genres returned.",
    request_failed:"Genre lookup unavailable. Try again or choose another source.",
    unverified_taxonomy:"The library returned genre entries, but their music taxonomy or identity could not be verified.",
    limited:"Showing a bounded subset; some entries or matches may be missing."
  };
  const note = !intent.seed ? "Enter a genre name." : notes[status] || "";
  const sourceButtons = sources.map((s,i)=>'<button type="button" class="artist-source'+
    (s.id===source?.id?' active':'')+'" data-genre-source="'+i+'" aria-pressed="'+
    String(s.id===source?.id)+'">'+escapeHtml(s.label)+'</button>').join("");
  const genreButtons = choices.map((choice,i)=>'<button type="button" class="artist-source' +
    (choice.id===selected?.id?' active':'') + '" data-genre-choice="' + i +
    '" aria-pressed="' + String(choice.id===selected?.id) + '">' +
    escapeHtml(choice.name) + '</button>').join("");
  const typeButtons = (selected || source) && !era ? Object.entries(kinds).map(([k,label])=>
    '<button type="button" class="artist-source' + (k===kind?' active':'') +
    '" data-genre-kind="' + k + '" aria-pressed="' + String(k===kind) + '">' +
    label + '</button>').join("") : "";
  const stats = data?.era_stats;
  const evidence = stats ? '<p class="detail-notice">' + escapeHtml(
    stats.matched + " matching albums among " + stats.scanned + " verified entries. " +
    stats.unknown_year + " missing/invalid year, " + stats.outside_era + " outside period, " +
    stats.other_release + " other release types excluded. Provider year may refer to the original album, not the edition or recording date."
  ) + '</p>' : "";
  const summary=data?.evidence_summary;
  const metadata=summary&&items.length?'<p class="detail-notice genre-metadata">'+escapeHtml(
    summary.exact+" exact genre labels · "+(summary.subgenre||0)+" matching subgenres · "+
    summary.broader+" broader labels · "+
    summary.unconfirmed+" unconfirmed. Item metadata is not audio classification.")+'</p>':"";
  const catalog=source&&data?.catalog?'<p class="detail-notice genre-catalog">'+escapeHtml(
    data.catalog.sections.map(s=>s.query+": "+s.count+" of "+s.scanned+" scanned ("+s.status.replaceAll("_"," ")+")").join(" · ")+
    ". Search phrases retrieve candidates; genre evidence comes from item metadata. Catalog may be incomplete.")+'</p>':"";
  body.innerHTML = '<div class="relation-intent genre-intent"><strong>Discover music by genre' +
    (era ? " · " + escapeHtml(eraLabel(era)) : "") + '</strong><p>' +
    escapeHtml(intent.seed || "Music genres") + ' · '+
    (source?escapeHtml(source.label)+" native catalog":selected?"Shared library associations, not verified individual track genres.":"Choose a streaming catalog or browse library associations.")+
    '</p><button type="button" class="artist-source" id="literalSearch">Search original text instead</button></div>' +
    (note ? '<p class="detail-notice">' + escapeHtml(note) + '</p>' : '') +
    (sourceButtons?'<div class="artist-sources" aria-label="Streaming genre sources">'+sourceButtons+'</div>':"")+
    (source&&librarySupported?'<button type="button" class="artist-source" id="genreLibrary">Browse shared library</button>':"")+
    (data?.limited && !selected && !source && choices.length ? '<p class="detail-notice">Some genre entries were omitted or the listing limit was reached.</p>' : '') +
    (genreButtons ? '<div class="artist-sources" aria-label="Music genres">' + genreButtons + '</div>' : '') +
    (typeButtons ? '<div class="artist-sources" aria-label="Genre result types">' + typeButtons + '</div>' : '') +
    evidence + metadata + catalog +
    (items.length ? searchSection(kinds[kind]+" ("+items.length+")",kind,items,true,0,true) : '') +
    (status==="request_failed" ? '<button type="button" class="artist-source" id="genreRetry">Retry genre</button>' : '');
  body.querySelector("#literalSearch")?.addEventListener("click",()=>{
    if (searchScopeKey() !== key) return;
    state.literalSearchQuery = raw;
    void submitSearch();
  });
  body.querySelector("#genreRetry")?.addEventListener("click",()=>{
    if (active()) void runGenreSearch(intent,selected?.id || "",kind,false,source?.id||"");
  });
  body.querySelector("#genreLibrary")?.addEventListener("click",()=>{
    if(active()&&status!=="loading")void runGenreSearch(intent,"",kind);
  });
  body.querySelectorAll("[data-genre-source]").forEach(button=>button.addEventListener("click",()=>{
    const choice=sources[Number(button.dataset.genreSource)];
    if(active()&&choice&&status!=="loading"&&(choice.id!==source?.id||status==="request_failed"))
      void runGenreSearch(intent,"",kind,false,choice.id);
  }));
  body.querySelectorAll("[data-genre-choice]").forEach(button=>button.addEventListener("click",()=>{
    const choice=choices[Number(button.dataset.genreChoice)];
    if (!active() || !choice || status==="loading" || choice.id===selected?.id && status!=="request_failed") return;
    void runGenreSearch(intent,choice.id,kind);
  }));
  body.querySelectorAll("[data-genre-kind]").forEach(button=>button.addEventListener("click",()=>{
    const next=button.dataset.genreKind;
    if (active() && status!=="loading" && (selected||source) && next!==kind && Object.hasOwn(kinds,next))
      void runGenreSearch(intent,selected?.id||"",next,false,source?.id||"");
  }));
  const section=body.querySelector("[data-search-kind]");
  if (section) wirePlayable(section,[items],null,item=>{
    if (!active()) return;
    return openSearchDetail(item,kind);
  });
}

async function runGenreSearch(intent,genreId="",kind=intent.kind,automatic=false,source="") {
  const profile=state.searchProfile,provider=state.provider;
  const prior=state.searchResults?.genre_mode && state.searchResults.query===intent.seed &&
    state.searchResults.profile===profile && state.searchResults.provider===provider
    ? state.searchResults : null;
  cancelSearch();
  syncClearSearch();
  const era=intent.era ? intent.era.from+"-"+intent.era.to : "";
  const loading={genre_mode:true,query:intent.seed,kind,era_range:era,status:"loading",
    profile,provider,sources:prior?.sources||[],source:prior?.sources?.find(s=>s.id===source)||null,
    choices:genreId?prior?.choices || []:[],selected:genreId?prior?.choices?.find(g=>g.id===genreId) || null:null,items:[]};
  const show=data=>{state.searchResults=data;showGenreResults(data,intent);};
  if (!intent.seed) {show({...loading,status:"choose_genre"});return;}
  if(genreId&&!genreScopeSupported()||source&&genreId){show({...loading,status:"scope_unsupported"});return;}
  const controller=new AbortController();
  const id=state.searchRequestId;
  const key=searchScopeKey();
  state.searchController=controller;
  state.searchFullKey=key;
  const current=()=>id===state.searchRequestId && !controller.signal.aborted &&
    searchScopeKey()===key && state.view==="search";
  show(loading);
  try {
    const params = new URLSearchParams({q:intent.seed,profile,provider,kind,genre:genreId,era,source});
    const data=await retryCatalogAdmission(()=>api("/api/search-genre?"+params,{signal:controller.signal}),
      controller.signal,automatic);
    if (!current()) return;
    if (data?.scope!==(source?"native_catalog":"shared_library") || data.query!==intent.seed ||
        data.profile!==profile || data.provider!==provider || data.kind!==kind ||
        data.era_range!==era || !Array.isArray(data.choices) || !Array.isArray(data.items) ||
        !Array.isArray(data.sources) || (!!data.source!==!!source) ||
        (genreId && data.status!=="request_failed" && data.selected?.id!==genreId) ||
        (!genreId && !source && (data.selected || data.items.length)) ||
        (!genreScopeSupported() && (data.selected || data.choices.length)) ||
        (source && (data.source?.id!==source || !data.sources.some(s=>s.id===source) ||
          data.selected || data.choices.length || !Array.isArray(data.catalog?.sections) ||
          data.catalog.unique_count!==data.items.length || data.catalog.returned_count!==data.items.length ||
          data.items.length>(era?60:40) || data.items.some(item=>
            !String(item.uri||"").startsWith(source+"://"+kind.slice(0,-1)+"/") ||
            !Array.isArray(item.catalog_queries)||!item.catalog_queries.length||
            item.catalog_queries.some(q=>!data.catalog.sections.some(s=>s.query===q&&
              ["returned","limited"].includes(s.status))) ||
            (era&&(!Number.isInteger(item.year)||item.year<intent.era.from||item.year>intent.era.to))))))
      throw new Error("Genre results unavailable");
    show({...data,genre_mode:true,
      choices:data.status==="request_failed" && !data.choices.length ? loading.choices : data.choices,
      selected:data.selected || (data.status==="request_failed"?loading.selected:null)});
  } catch (error) {
    if (current()) show({...loading,status:"request_failed"});
  } finally {
    if (state.searchController===controller) {state.searchController=null;state.searchFullKey=null;}
  }
}

function showCuratedResults(data,intent) {
  const body=$("#searchBody");
  const key=searchScopeKey();
  const raw=$("#searchInput").value.trim();
  const sources=Array.isArray(data.sources)?data.sources:[];
  const categories=Array.isArray(data.categories)?data.categories:[];
  const items=Array.isArray(data.items)?data.items:[];
  const source=data.source;
  const selected=data.selected;
  const review=items.find(item=>item.uri===data.review_uri);
  const active=()=>state.searchResults===data && searchScopeKey()===key && state.view==="search";
  const catalogMode=!!data.catalog_requested;
  const label=!catalogMode&&source?.kind==="stations"?"station":"playlist";
  const semantic=data.semantic;
  const structured=semantic?.state==="structured" && Array.isArray(semantic.facets) && semantic.facets.length>0;
  const unsupported=semantic?.state==="unsupported";
  const combined=data.combined;
  const catalog=data.catalog;
  const canCatalog=source&&intent.mode==="context"&&structured&&!catalogMode;
  const canCombine=!catalogMode&&source?.kind==="categories"&&intent.mode==="context"&&structured&&categories.some(c=>c.context_evidence?.matched?.length);
  const notes={
    loading:catalogMode?"Searching the selected playlist catalog…":data.combine_requested?"Combining relevant provider categories…":"Loading provider discovery…",
    choose_source:"Choose a music service and account. No other account will be queried.",
    scope_unsupported:"No source supports this discovery mode within the selected profile and service. Change the filters yourself or use literal search.",
    choose_category:"Choose a native Spotify category.",
    empty_or_unconfirmed:"No entries returned by this provider. The provider may not expose this discovery catalog.",
    request_failed:"Provider discovery unavailable. Retry or choose another source.",
    limited:"Some entries could not be verified or the result limit was reached."
  };
  const sourceButtons=sources.map((entry,i)=>'<button type="button" class="artist-source'+
    (entry.id===source?.id?' active':'')+'" data-curated-source="'+i+
    '" aria-pressed="'+String(entry.id===source?.id)+'">'+escapeHtml(entry.label)+'</button>').join("");
  const categoryGroup=(title,group)=>group.length?'<section class="artist-listing"><h3>'+
    title+'</h3><div class="artist-sources">'+group.map(entry=>'<button type="button" class="artist-source'+
    (entry.id===selected?.id?' active':'')+'" data-curated-category="'+categories.indexOf(entry)+
    '" aria-pressed="'+String(entry.id===selected?.id)+'">'+escapeHtml(entry.name)+
    (structured&&entry.context_evidence?.matched?.length?contextEvidenceMarkup(entry):"")+'</button>').join("")+
    '</div></section>':"";
  const matches=entry=>!unsupported && !entry.context_conflicts?.length && (structured
    ? (entry.context_evidence?.matched?.length||0)>0
    : Array.isArray(entry.matched_terms)&&entry.matched_terms.length>0);
  const complete=entry=>structured && matches(entry) && entry.context_evidence?.missing?.length===0;
  const matchedCategories=categories.filter(matches);
  const matchedItems=items.filter(matches);
  const fullItems=matchedItems.filter(complete);
  const partialItems=matchedItems.filter(item=>!complete(item));
  const browseCategories=categories.filter(entry=>!matches(entry));
  const browseItems=items.filter(entry=>!matches(entry));
  const noNameMatch=intent.seed && (categories.length||items.length) &&
    !matchedCategories.length && !matchedItems.length;
  const categoryMarkup=categoryGroup(structured?"Categories with facet evidence":"Categories matching request words",matchedCategories)+
    categoryGroup(intent.seed?"Other native categories":"Native categories",browseCategories);
  body.innerHTML='<div class="relation-intent curated-intent"><strong>Explore curated music</strong><p>'+
    escapeHtml(intent.seed|| (intent.mode==="stations"?"Recommended stations":"Genres & moods"))+
    ' · Provider categories, playlists and personal stations. Title, category and provider description evidence is not verified mood, audio or genre classification.</p>'+
    (structured?'<p class="context-facets">Request: '+escapeHtml(semantic.facets.map(f=>f.kind+": "+f.value).join(" · "))+
      '</p><p>Ranked by distinct request facets, then title evidence. Provider description matches are labeled separately. Unconfirmed facets remain visible.</p>':"")+
    (unsupported?'<p>Exclusions or strict constraints are not supported. Results below are browse choices only; use literal search to search the original text.</p>':"")+
    (semantic?.state==="name_only"?'<p>Full request not interpreted; only literal name-word matches are shown.</p>':"")+
    '<button type="button" class="artist-source" id="literalSearch">Search original text instead</button></div>'+
    (sourceButtons?'<div class="artist-sources" aria-label="Discovery sources">'+sourceButtons+'</div>':"")+
    (!catalogMode&&source?.kind==="stations"?'<p class="detail-notice">Personal stations returned for '+escapeHtml(source.label)+
      '; not a general mood catalog.</p>':"")+
    (notes[data.status]?'<p class="detail-notice">'+escapeHtml(notes[data.status])+'</p>':"")+
    (canCatalog&&data.status!=="loading"?'<button type="button" class="artist-source" id="widerCatalog">Search wider playlist catalog</button>':"")+
    (catalogMode?'<div class="relation-intent catalog-discovery"><strong>Playlist catalog search</strong><p>Only the selected account is requested. Music Assistant can omit a streaming account, mapped library results or timed-out results. Empty is not proof that no playlists exist.</p>'+
      (catalog?'<p>'+escapeHtml(catalog.returned_count+" unique playlists · "+
        catalog.sections.map(c=>c.query+": "+c.count+" ("+({returned:"returned",limited:"limited",empty_or_unconfirmed:"empty or unconfirmed",request_failed:"failed",skipped_budget:"not requested",skipped_sufficient:"not needed"}[c.status]||c.status)+")").join(" · "))+'</p>':"")+
      (data.browse_snapshot?'<button type="button" class="artist-source" id="backCurated">Back to curated results</button>':"")+
      '</div>':"")+
    (combined?'<div class="relation-intent combined-discovery"><strong>Combined discovery</strong><p>'+escapeHtml(
      combined.returned_count+" unique results from "+combined.sections.length+" selected native categories. "+
      combined.sections.map(c=>c.name+": "+c.count+" ("+({returned:"returned",limited:"limited",empty_or_unconfirmed:"empty",request_failed:"failed",skipped_budget:"not requested"}[c.status]||c.status)+")").join(" · ")
    )+'</p></div>':"")+
    (canCombine&&data.status!=="loading"?'<button type="button" class="artist-source" id="combineCurated">'+
      (combined?"Refresh combined results":"Combine relevant categories")+'</button>':"")+

    (data.limited&&data.status!=="limited"?'<p class="detail-notice">Some entries were omitted or the limit was reached.</p>':"")+
    (noNameMatch&&!unsupported?'<p class="detail-notice">No matching name evidence for this request. Other provider choices are shown for browsing, not as mood recommendations.</p>':"")+
    (review?'<div class="relation-intent curated-review"><strong>'+escapeHtml(review.name)+
      '</strong><p>'+escapeHtml(source?.label||"")+' · Selected '+label+
      '. Playback is a separate action.</p>'+contextEvidenceMarkup(review)+'<button type="button" class="artist-source" id="playCurated">Play '+label+'</button></div>':"")+
    (!combined?categoryMarkup:"")+
    (fullItems.length?searchSection(fullItems.some(item=>item.context_evidence?.matched?.some(m=>m.origin==="description"))?
      "Text evidence for every facet":"Name evidence for every facet","playlists",fullItems,true,0,true):"")+
    (partialItems.length?searchSection(structured?"Partial facet evidence":"Names matching request words","playlists",partialItems,true,0,true):"")+
    (browseItems.length?searchSection(intent.seed?"Other provider "+label+"s":"Provider "+label+"s","playlists",browseItems,true,0,true):"")+
    (combined&&categoryMarkup?'<details class="combined-category-options"><summary>Browse individual categories</summary>'+categoryMarkup+'</details>':"")+
    (data.status==="request_failed"?'<button type="button" class="artist-source" id="curatedRetry">Retry discovery</button>':"");
  body.querySelector("#literalSearch")?.addEventListener("click",()=>{
    if (searchScopeKey()!==key) return;
    state.literalSearchQuery=raw;
    void submitSearch();
  });
  body.querySelectorAll("[data-curated-source]").forEach(button=>button.addEventListener("click",()=>{
    const next=sources[Number(button.dataset.curatedSource)];
    if (active()&&next&&data.status!=="loading"&&next.id!==source?.id)
      void runCuratedSearch(intent,next.id,"",false,next.kind==="categories"&&intent.mode==="context"&&structured);
  }));
  body.querySelectorAll("[data-curated-category]").forEach(button=>button.addEventListener("click",()=>{
    const next=categories[Number(button.dataset.curatedCategory)];
    if (active()&&next&&source&&data.status!=="loading"&&next.id!==selected?.id)
      void runCuratedSearch(intent,source.id,next.id);
  }));
  body.querySelector("#widerCatalog")?.addEventListener("click",()=>{
    if(active()&&canCatalog)void runCuratedSearch(intent,source.id,"",false,false,true);
  });
  body.querySelector("#backCurated")?.addEventListener("click",()=>{
    const snapshot=data.browse_snapshot;
    if(active()&&snapshot?.curated_scope_key===key&&snapshot.source?.id===source?.id){
      cancelSearch();
      state.searchResults=snapshot;
      showCuratedResults(snapshot,intent);
      scrollSearchToTop();
    }
  });
  body.querySelector("#combineCurated")?.addEventListener("click",()=>{
    if(active()&&canCombine)void runCuratedSearch(intent,source.id,"",false,true);
  });
  body.querySelector("#curatedRetry")?.addEventListener("click",()=>{
    if(active())void runCuratedSearch(intent,source?.id||"",selected?.id||"",false,!!data.combine_requested,catalogMode);
  });
  body.querySelectorAll('[data-search-kind="playlists"]').forEach(section=>
    wirePlayable(section,[items],null,item=>{
      if(!active())return;
      state.searchResults={...data,review_uri:item.uri};
      showCuratedResults(state.searchResults,intent);
      scrollSearchToTop();
    }));
  const play=body.querySelector("#playCurated");
  play?.addEventListener("click",()=>{
    if(active()&&review&&source&&String(review.uri).startsWith(source.id+"://playlist/"))
      void playItem(review,play);
  });
}

async function runCuratedSearch(intent,sourceId="",categoryId="",automatic=false,combine=false,catalog=false) {
  const key=searchScopeKey();
  const prior=state.searchResults?.curated_mode&&state.searchResults.query===intent.seed&&
    state.searchResults.mode===intent.mode&&state.searchResults.curated_scope_key===key
    ?state.searchResults:null;
  cancelSearch();
  syncClearSearch();
  const browseSnapshot=catalog&&prior?.source?.id===sourceId
    ?(prior.catalog_requested?prior.browse_snapshot:{...prior,review_uri:null}):null;
  const loading={curated_mode:true,curated_scope_key:key,query:intent.seed,mode:intent.mode,status:"loading",
    sources:prior?.sources||[],source:prior?.sources?.find(s=>s.id===sourceId)||null,
    categories:!catalog&&sourceId===prior?.source?.id?prior.categories||[]:[],
    selected:prior?.categories?.find(c=>c.id===categoryId)||null,items:[],combine_requested:combine,semantic:prior?.semantic,
    catalog_requested:catalog,browse_snapshot:browseSnapshot};
  const controller=new AbortController();
  const id=state.searchRequestId;
  state.searchController=controller;
  state.searchFullKey=key;
  const current=()=>id===state.searchRequestId&&!controller.signal.aborted&&
    searchScopeKey()===key&&state.view==="search";
  const show=data=>{state.searchResults=data;showCuratedResults(data,intent);};
  show(loading);
  try {
    const params=new URLSearchParams({q:intent.seed,mode:intent.mode,profile:state.searchProfile,
      provider:state.provider,source:sourceId,category:categoryId,combine:combine?"1":"0",catalog:catalog?"1":"0"});
    const data=await retryCatalogAdmission(()=>api("/api/search-curated?"+params,{signal:controller.signal}),
      controller.signal,automatic);
    if(!current())return;
    if(data?.scope!=="provider_curated"||data.query!==intent.seed||data.mode!==intent.mode||
      !Array.isArray(data.sources)||!Array.isArray(data.categories)||!Array.isArray(data.items)||
      (sourceId?data.source?.id!==sourceId:!!data.source||data.categories.length>0||data.items.length>0)||
      (categoryId&&data.status!=="request_failed"&&data.selected?.id!==categoryId)||
      (combine&&data.combine_requested!==true)||(!combine&&data.combined)||
      (catalog&&data.catalog_requested!==true)||(!catalog&&data.catalog)||
      (catalog&&(data.combined||data.selected||data.categories.length))||
      (data.combined&&(!Array.isArray(data.combined.sections)||data.selected||data.source?.kind!=="categories"))||
      data.items.some(item=>!sourceId||!String(item.uri).startsWith(sourceId+"://playlist/")))
      throw new Error("Provider discovery response unavailable");
    if(data.combined){
      const sections=data.combined.sections;
      const known=new Map(data.categories.map(c=>[c.id,c.name]));
      const successful=new Map(sections.filter(c=>["returned","limited","empty_or_unconfirmed"].includes(c.status)).map(c=>[c.id,c.name]));
      if(!sections.length||sections.length>3||new Set(sections.map(c=>c.id)).size!==sections.length||
        sections.some(c=>!known.has(c.id)||known.get(c.id)!==c.name)||
        data.combined.returned_count!==data.items.length||data.items.length>100||
        new Set(data.items.map(item=>item.uri)).size!==data.items.length||
        data.items.some(item=>!Array.isArray(item.curated_categories)||!item.curated_categories.length||
          item.curated_categories.some(c=>!successful.has(c.id)||successful.get(c.id)!==c.name)))
        throw new Error("Combined category evidence unavailable");
    }
    if(data.catalog){
      const sections=data.catalog.sections;
      if(!Array.isArray(sections)||!sections.length||sections.length>2||
        sections[0].query!==intent.seed||new Set(sections.map(c=>c.query)).size!==sections.length||
        data.catalog.returned_count!==data.items.length||data.items.length>40||
        new Set(data.items.map(item=>item.uri)).size!==data.items.length)
        throw new Error("Playlist catalog evidence unavailable");
      const successful=new Set(sections.filter(c=>["returned","limited"].includes(c.status)).map(c=>c.query));
      if(data.items.some(item=>String(item.uri).split("/playlist/")[1]?.startsWith("ra.")||
        !Array.isArray(item.catalog_queries)||!item.catalog_queries.length||
        item.catalog_queries.some(term=>!successful.has(term))))
        throw new Error("Playlist catalog provenance unavailable");
    }else if(catalog&&data.items.length)throw new Error("Playlist catalog evidence unavailable");
    show({...data,curated_mode:true,curated_scope_key:key,browse_snapshot:browseSnapshot});
  }catch(error){
    if(current())show({...loading,status:"request_failed"});
  }finally{
    if(state.searchController===controller){state.searchController=null;state.searchFullKey=null;}
  }
}

function showPlanResults(data,intent) {
  const body=$("#searchBody");
  const key=searchScopeKey();
  const plan=data.plan;
  const sources=Array.isArray(data.sources)?data.sources:[];
  const seeds=Array.isArray(data.seeds)?data.seeds:[];
  const artists=Array.isArray(data.artists)?data.artists:[];
  const sections=Array.isArray(data.sections)?data.sections:[];
  const items=Array.isArray(data.items)?data.items:[];
  const genre=data.genre;
  const nativeCatalog=data.catalog;
  const catalogRoute=plan?.route==="library_genre_era";
  const trackRoute=plan?.route==="related_tracks";
  const playlistMode=!!data.request?.playlists;
  const review=playlistMode?items.find(item=>item.uri===data.review_uri):null;
  const active=()=>state.searchResults===data&&state.view==="search"&&searchScopeKey()===key;
  const status=data.status;
  const notes={
    loading:"Preparing compound discovery…",
    unsupported:"This complete request cannot be interpreted safely. Try a supported genre with a release period and listening context, or albums by artists similar to one artist; or search the original text.",
    choose_source:catalogRoute?"Choose an account and album or contextual playlist discovery.":"Choose a source before searching for the artist. Spotify does not supply similar artists through Music Assistant.",
    choose_seed:"Select the intended artist. Catalog album and song credits help rank matching names, but do not establish identity. Some catalog results may be missing.",
    choose_library:"Choose a music account for catalog discovery, or browse the shared library by genre.",
    choose_genre:"Choose a verified library genre. Broader genre names do not establish a narrower style.",
    scope_unsupported:"This discovery route is unavailable within your selected filters. Change profile or service yourself, or search the original text.",
    relation_unsupported:"This selected source does not expose native similar artists. No account was substituted.",
    empty_or_unconfirmed:"No matching entries returned. The catalog or metadata may be incomplete.",
    unverified_taxonomy:"Music genre identity could not be verified.",
    no_verified_source:"No verified native artist source.",
    request_failed:"Discovery request failed. Retry or choose another source.",
    limited:"Bounded or incomplete results; some artists, albums or metadata may be missing."
  };
  const facets=Array.isArray(plan?.facets)?plan.facets.map(f=>f.kind+": "+f.value):[];
  if(plan?.era)facets.push("release era: "+eraLabel(plan.era));
  if(plan?.artist)facets.push("similar to: "+plan.artist);
  const sourceButtons=sources.map((src,i)=>'<button type="button" class="artist-source'+
    (data.source?.id===src.id&&!playlistMode?' active':'')+'" data-plan-source="'+i+'" aria-pressed="'+
    String(data.source?.id===src.id&&!playlistMode)+'">'+escapeHtml(src.label+
    (catalogRoute?" · Albums":src.supported?"":" · Similar artists unavailable"))+'</button>'+
    (catalogRoute?'<button type="button" class="artist-source'+
      (data.source?.id===src.id&&playlistMode?' active':'')+'" data-plan-playlist="'+i+'" aria-pressed="'+
      String(data.source?.id===src.id&&playlistMode)+'">'+escapeHtml(src.label+" · Playlists")+'</button>':"")).join("");
  const genreChoices=Array.isArray(genre?.choices)?genre.choices:[];
  const genreButtons=genreChoices.map((g,i)=>'<button type="button" class="artist-source'+
    (genre.selected?.id===g.id?' active':'')+'" data-plan-genre="'+i+'">'+escapeHtml(g.name)+'</button>').join("");
  const sectionStatus={returned:"returned",limited:"limited",empty_or_unconfirmed:"empty or unconfirmed",
    request_failed:"failed",skipped_budget:"not requested"};
  const stats=genre?.era_stats;
  body.innerHTML='<div class="relation-intent plan-intent"><strong>Combined music discovery</strong><p>'+
    escapeHtml(intent.query)+'</p>'+
    (facets.length?'<p class="plan-facets">Request: '+escapeHtml(facets.join(" · "))+'</p>':"")+
    '<p>Native related-artist links, reported album years and genre labels are distinct evidence. Mood and occasion are not verified by album metadata. Results are not guaranteed musical matches.</p>'+
    (trackRoute?'<p>Song results are from verified album editions. The reported album release year is not necessarily the original recording year.</p>':"")+
    (playlistMode?'<p>Playlist titles and provider descriptions can indicate a decade, style, mood or occasion. The actual contents and recording years are unverified. Context mismatches are ranked below other candidates.</p>':"")+
    '<button type="button" class="artist-source" id="literalSearch">Search original text instead</button></div>'+
    (sourceButtons?'<div class="artist-sources" aria-label="Compound discovery sources">'+sourceButtons+'</div>':"")+
    (notes[status]?'<p class="detail-notice">'+escapeHtml(notes[status])+'</p>':"")+
    (data.selected?'<p class="detail-notice">Selected artist: '+escapeHtml(data.selected.name)+'</p>'+
      '<button type="button" class="artist-source" id="planChangeSeed">Choose another artist</button>':"")+
    (catalogRoute&&data.library_supported&&!data.request?.library&&status!=="loading"?'<button type="button" class="artist-source" id="planLibrary">Browse shared library</button>':"")+
    (genreButtons?'<div class="artist-sources" aria-label="Compound library genres">'+genreButtons+'</div>':"")+
    (stats?'<p class="detail-notice">'+escapeHtml(stats.matched+" matching albums among "+stats.scanned+" verified entries; "+
      stats.unknown_year+" unknown year, "+stats.outside_era+" outside era, "+stats.other_release+" other releases excluded.")+'</p>':"")+
    (seeds.length?searchSection("Choose the intended artist","artists",seeds,true,0,true):"")+
    (sections.length?'<div class="relation-intent plan-sections"><strong>Related-artist '+(trackRoute?"song":"album")+' coverage</strong><p>'+
      escapeHtml(sections.map(s=>s.name+": "+(trackRoute?s.count+" songs from "+(s.album_lists_read||0)+" album lists; "+s.scanned+" album candidates":s.count+" of "+s.scanned+" scanned")+" ("+
        (sectionStatus[s.status]||s.status)+")"+(plan?.era?", "+s.unknown_year+" unknown year, "+s.outside_era+" outside era, "+s.other_release+" other releases":"")).join(" · "))+
      '</p><p>Up to three native related artists scanned; additional artists remain available below.</p></div>':"")+
    (nativeCatalog&&playlistMode?'<div class="relation-intent plan-catalog"><strong>Contextual playlist catalog</strong><p>'+
      escapeHtml(nativeCatalog.sections.map(s=>s.query+": "+s.count+" ("+(sectionStatus[s.status]||s.status)+")").join(" · "))+
      '</p><p>Only the selected account was searched; empty results may reflect incomplete provider coverage.</p></div>':"")+
    (nativeCatalog&&!playlistMode?'<div class="relation-intent plan-catalog"><strong>Streaming album catalog</strong><p>'+
      escapeHtml(nativeCatalog.sections.map(s=>s.query+": "+s.count+" of "+s.scanned+" scanned ("+
        (sectionStatus[s.status]||s.status)+"), "+s.unknown_year+" unknown year, "+
        s.outside_era+" outside era, "+s.other_release+" other releases").join(" · "))+
      '</p><p>Search phrases retrieve candidates, not genre or mood evidence. This account catalog may be incomplete.</p></div>':"")+
    (review?'<div class="relation-intent curated-review"><strong>'+escapeHtml(review.name)+
      '</strong><p>'+escapeHtml(data.source?.label||"")+' · Selected playlist. Playback is a separate action.</p>'+
      contextEvidenceMarkup(review)+'<button type="button" class="artist-source" id="playPlanPlaylist">Play playlist</button></div>':"")+
    (items.length?searchSection("Ranked "+(playlistMode?"playlist":trackRoute?"song":"album")+" candidates ("+items.length+")",
      playlistMode?"playlists":trackRoute?"tracks":"albums",items,true,0,true):"")+
    (artists.length?searchSection("Native related artists (not genre or mood filtered)","artists",artists,true,0,true):"")+
    (status==="request_failed"?'<button type="button" class="artist-source" id="planRetry">Retry discovery</button>':"");
  body.querySelector("#literalSearch")?.addEventListener("click",()=>{
    if(searchScopeKey()!==key)return;
    state.literalSearchQuery=intent.query;
    void submitSearch();
  });
  body.querySelectorAll("[data-plan-source]").forEach(button=>button.addEventListener("click",()=>{
    const next=sources[Number(button.dataset.planSource)];
    if(active()&&next&&status!=="loading"&&(playlistMode||next.id!==data.source?.id))
      void runPlanSearch(intent,{source:next.id});
  }));
  body.querySelectorAll("[data-plan-playlist]").forEach(button=>button.addEventListener("click",()=>{
    const next=sources[Number(button.dataset.planPlaylist)];
    if(active()&&next&&status!=="loading"&&(!playlistMode||next.id!==data.source?.id))
      void runPlanSearch(intent,{source:next.id,playlists:true});
  }));
  const play=body.querySelector("#playPlanPlaylist");
  play?.addEventListener("click",()=>{
    if(active()&&review&&data.source&&String(review.uri).startsWith(data.source.id+"://playlist/"))
      void playItem(review,play);
  });
  body.querySelector("#planChangeSeed")?.addEventListener("click",()=>{
    if(active()&&data.source)void runPlanSearch(intent,{source:data.source.id});
  });
  body.querySelector("#planLibrary")?.addEventListener("click",()=>{
    if(active())void runPlanSearch(intent,{library:true});
  });
  body.querySelectorAll("[data-plan-genre]").forEach(button=>button.addEventListener("click",()=>{
    const choice=genreChoices[Number(button.dataset.planGenre)];
    if(active()&&choice&&status!=="loading"&&choice.id!==genre.selected?.id)
      void runPlanSearch(intent,{library:true,genre:choice.id});
  }));
  body.querySelector("#planRetry")?.addEventListener("click",()=>{
    if(active())void runPlanSearch(intent,data.request||{});
  });
  body.querySelectorAll("[data-search-kind]").forEach(section=>{
    const kind=section.dataset.searchKind;
    const group=kind==="albums"||kind==="tracks"||kind==="playlists"?items:seeds.length?seeds:artists;
    wirePlayable(section,[group],null,item=>{
      if(!active())return;
      if(kind==="playlists"){
        state.searchResults={...data,review_uri:item.uri};
        showPlanResults(state.searchResults,intent);
        scrollSearchToTop();
        return;
      }
      if(kind==="artists"&&seeds.length)
        return runPlanSearch(intent,{source:data.source.id,seed:item.uri});
      return openSearchDetail(item,kind,kind==="artists"&&plan?.era?{era:plan.era}:{});
    });
  });
}

async function runPlanSearch(intent,options={},automatic=false) {
  const key=searchScopeKey();
  const prior=state.searchResults?.plan_mode&&state.searchResults.query===intent.query&&
    state.searchResults.plan_scope_key===key?state.searchResults:null;
  cancelSearch();
  syncClearSearch();
  const request={source:options.source||"",seed:options.seed||"",library:!!options.library,genre:options.genre||"",
    playlists:!!options.playlists};
  const loading={plan_mode:true,plan_scope_key:key,query:intent.query,status:"loading",request,
    plan:prior?.plan,sources:prior?.sources||[],source:prior?.sources?.find(s=>s.id===request.source)||null,
    library_supported:prior?.library_supported||false,
    seeds:[],artists:[],items:[],sections:[]};
  const controller=new AbortController();
  const id=state.searchRequestId;
  state.searchController=controller;
  state.searchFullKey=key;
  const current=()=>id===state.searchRequestId&&!controller.signal.aborted&&searchScopeKey()===key&&state.view==="search";
  const show=data=>{state.searchResults=data;showPlanResults(data,intent);};
  show(loading);
  try {
    const params=new URLSearchParams({q:intent.query,profile:state.searchProfile,provider:state.provider,
      source:request.source,seed:request.seed,library:request.library?"1":"0",genre:request.genre,
      playlists:request.playlists?"1":"0"});
    const data=await retryCatalogAdmission(()=>api("/api/search-plan?"+params,{signal:controller.signal}),
      controller.signal,automatic);
    if(!current())return;
    const catalogRoute=data?.plan?.route==="library_genre_era"&&!!request.source&&!request.library&&!request.seed;
    const trackRoute=data?.plan?.route==="related_tracks";
    if(data?.query!==intent.query||data.profile!==state.searchProfile||data.provider!==state.provider||
      !!data.playlist_mode!==request.playlists||(request.playlists&&!catalogRoute)||
      !data.plan||!Array.isArray(data.plan.facets)||!Array.isArray(data.sources)||
      !Array.isArray(data.seeds)||!Array.isArray(data.artists)||!Array.isArray(data.sections)||!Array.isArray(data.items)||
      (request.source?data.source?.id!==request.source:!!data.source)||
      (request.seed&&data.selected?.uri!==request.seed)||
      (!request.seed&&(data.selected||data.artists.length||data.sections.length))||
      (!request.library&&!request.seed&&!catalogRoute&&data.items.length)||
      (request.library&&data.source)||
      (!catalogRoute&&!!data.catalog)||
      (catalogRoute&&(!data.plan.era||data.seeds.length||data.genre||!data.catalog))||
      (request.genre&&data.status!=="request_failed"&&data.genre?.selected?.id!==request.genre)||
      data.seeds.length>20||data.artists.length>25||data.sections.length>3||data.items.length>(request.library?200:60))
      throw new Error("Compound search response unavailable");
    const nativeUri=(item,kind)=>!!request.source&&String(item.uri).startsWith(request.source+"://"+kind+"/");
    if(data.seeds.some(item=>!nativeUri(item,"artist"))||data.artists.some(item=>!nativeUri(item,"artist"))||
      data.items.some(item=>request.library?!/^library:\/\/album\/[0-9]+$/.test(item.uri):
        !nativeUri(item,request.playlists?"playlist":trackRoute?"track":"album")||
        (request.playlists&&String(item.uri).split("/playlist/")[1]?.startsWith("ra."))||
        (trackRoute&&!nativeUri(item.plan_album||{},"album")))||
      new Set(data.items.map(x=>x.uri)).size!==data.items.length)
      throw new Error("Compound search source unavailable");
    const nativeArtists=new Set(data.artists.map(a=>a.uri));
    const successfulSections=new Set(data.sections.filter(s=>["returned","limited"].includes(s.status)).map(s=>s.uri));
    if(data.sections.some(s=>!nativeArtists.has(s.uri))||
      (!request.library&&!catalogRoute&&data.items.some(item=>!Array.isArray(item.related_artists)||!item.related_artists.length||
        item.related_artists.some(a=>!successfulSections.has(a.uri))))||
      (!request.playlists&&data.plan.era&&data.items.some(item=>{
        const year=trackRoute?item.plan_album?.year:item.year;
        return !Number.isInteger(year)||year<data.plan.era.from||year>data.plan.era.to;
      })))
      throw new Error("Compound search evidence unavailable");
    if(catalogRoute){
      const sections=data.catalog.sections;
      const genre=data.plan.facets.find(f=>f.kind==="genre")?.concept||
        data.plan.facets.map(f=>f.concept).join(" ");
      const era=data.plan.era;
      if(typeof genre!=="string"||!genre||!Number.isInteger(era.from)||!Number.isInteger(era.to))
        throw new Error("Compound catalog plan unavailable");
      const period=String(era.from)+(era.from===era.to?"":"s");
      const year=era.from===era.to?String(era.from):era.from+"-"+era.to;
      const first=request.source.startsWith("spotify--")?genre+" year:"+year:genre+" albums "+period;
      const short=era.from>=1950&&era.from<=1990&&period.endsWith("s")?period.slice(2):period;
      const concepts=data.plan.facets.map(f=>f.concept);
      const expected=request.playlists?[...new Set([intent.query,[short,...concepts].join(" "),period+" "+genre])]:
        [first,genre+" "+period,genre];
      if(!Array.isArray(sections)||sections.length!==expected.length||
        sections.some((s,i)=>s.query!==expected[i])||
        sections.some(s=>typeof s.query!=="string"||!s.query||
          !["returned","limited","empty_or_unconfirmed","request_failed","skipped_budget",...(request.playlists?["skipped_sufficient"]:[])].includes(s.status))||
        data.catalog.returned_count!==data.items.length||data.catalog.unique_count!==data.items.length||
        data.items.length>60||data.items.some(item=>!Array.isArray(item.catalog_queries)||
          !item.catalog_queries.length||item.catalog_queries.some(q=>!sections.some(s=>s.query===q&&
            ["returned","limited"].includes(s.status)))))
        throw new Error("Compound catalog evidence unavailable");
    }
    show({...data,plan_mode:true,plan_scope_key:key,request});
  }catch(error){
    if(current())show({...loading,status:"request_failed"});
  }finally{
    if(state.searchController===controller){state.searchController=null;state.searchFullKey=null;}
  }
}

function searchCategoryTabs(data) {
  const tabs = [
    ["all", "All", null],
    ["songs", "Songs", "tracks"],
    ["artists", "Artists", "artists"],
    ["albums", "Albums", "albums"],
    ["playlists", "Playlists", "playlists"],
    ["radio", "Stations", "radio"],
  ];
  const counts = Object.fromEntries(tabs.filter(([, , key]) => key)
    .map(([type, , key]) => [type, Array.isArray(data[key]) ? data[key].length : 0]));
  return '<nav class="search-category-tabs" aria-label="Search result categories">' +
    tabs.map(([type, label]) => {
      const count = counts[type];
      const active = state.searchType === type;
      const suffix = count === undefined ? "" : ' <span class="search-tab-count">' + count + '</span>';
      return '<button type="button" class="search-category-tab' + (active ? ' active' : '') +
        '" data-search-tab="' + type + '" aria-pressed="' + String(active) + '">' +
        label + suffix + '</button>';
    }).join("") + '</nav>';
}

function showSearchResults() {
  const body = $("#searchBody");
  const data = state.searchResults || {};
  const planned=activePlanIntent();
  if(planned){showPlanResults(data.plan_mode?data:{},planned);return;}
  const curated=activeCuratedIntent();
  if(curated){showCuratedResults(data.curated_mode?data:{},curated);return;}
  const genre = activeGenreIntent();
  if (genre) {showGenreResults(data.genre_mode?data:{},genre);return;}
  const intent = activeRelationIntent();
  if (intent) {showRelationSeeds(data,intent);return;}
  const preview = data.search_meta?.stage === "library";
  const profile = state.searchProfile;
  const epoch = state.searchPreferenceEpoch;
  const prefs = state.searchEngine === "2" ? readSearchPreferences(profile) : {enabled:false, entries:[]};
  const ranked = (kind, items) => personalizeSearchItems(items, kind, data.top_result?.item?.uri, prefs);
  const titles = {artists: "Artists", albums: "Albums", tracks: "Songs",
    playlists: "Playlists", radio: "Stations"};
  const sections = [];
  const groups = [];
  const add = (title, kind, items, row = false, total = 0) => {
    if (!items.length) return;
    sections.push(searchSection(title, kind, items, row, total));
    groups.push({kind, items});
  };
  if (state.searchType === "all") {
    const top = data.top_result;
    if (top?.item && Object.hasOwn(titles, top.kind)) {
      add("Top result", top.kind, [top.item], true);
    }
    for (const kind of ["tracks", "artists", "albums", "playlists", "radio"]) {
      const items = ranked(kind, data[kind] || []).filter(item =>
        !(top?.kind === kind && item.uri === top.item?.uri));
      add(titles[kind], kind, items.slice(0, 6), preview || kind === "tracks",
        items.length > 6 ? (data[kind] || []).length : 0);
    }
  } else {
    const key = SEARCH_TYPES[state.searchType] || "albums";
    let items = ranked(key, data[key] || []);
    if (key === "albums" && state.artistFilter) {
      items = items.filter(item => (item.artists || []).some(artist =>
        searchArtistKey(artist.name) === searchArtistKey(state.artistFilter)));
    }
    add(titles[key] + " (" + items.length + ")", key, items, preview || key === "tracks");
  }
  const notice = preview
    ? '<div class="favorites-profile-note">' + (data.search_meta.full_failed
      ? "Library matches only · catalog unavailable. Tap Search to retry."
      : data.search_meta.full_pending
        ? "Library matches · expanding to the full catalog…"
        : "Library matches · Search for full catalog.") + '</div>'
    : data.search_meta?.reference_outside_scope
    ? '<div class="favorites-profile-note">This music link belongs to a different service or account. Change the filters to search it.</div>'
    : data.search_meta?.scope_filtered_count
    ? '<div class="favorites-profile-note">Some returned results were outside the selected account or service and were excluded. Account catalog results may be limited.</div>'
    : data.search_meta?.status === "partial"
    ? '<div class="empty">Some results may be missing. Try again in a moment.</div>'
    : data.search_meta?.account_catalog_may_be_incomplete
      ? '<div class="favorites-profile-note">Account catalog results may be limited. Everyone searches the shared catalog.</div>'
      : "";
  const tabs = searchCategoryTabs(data);
  body.innerHTML = tabs + catalogProgressNotice(data.search_meta) +
    (data.search_meta?.source_states ? "" : notice) + searchCorrectionMarkup(data) + (sections.join("") ||
    (data.search_meta?.stage === "stream" ? '<div class="empty">Searching catalog…</div>'
      : preview ? '<div class="empty">No library matches.</div>'
      : '<div class="empty">No matching music found. Try another search or provider.</div>'));
  body.querySelector("#searchCorrection")?.addEventListener("click", () => applySearchCorrection(data));
  body.querySelectorAll("[data-search-tab]").forEach(button => button.addEventListener("click", () => {
    const type = button.dataset.searchTab;
    if (state.searchResults !== data || (type !== "all" && !Object.hasOwn(SEARCH_TYPES, type))) return;
    state.artistFilter = null;
    state.searchType = type;
    syncSearchType();
    showSearchResults();
  }));
  body.querySelectorAll("[data-search-all]").forEach(button => button.addEventListener("click", () => {
    const type = Object.keys(SEARCH_TYPES).find(key => SEARCH_TYPES[key] === button.dataset.searchAll);
    if (!type || state.searchResults !== data) return;
    state.artistFilter = null;
    state.searchType = type;
    syncSearchType();
    showSearchResults();
    scrollSearchToTop();
  }));
  body.querySelectorAll("[data-search-kind]").forEach((section, index) => {
    const {kind, items} = groups[index];
    if (kind === "artists") {
      section.querySelectorAll(".playable").forEach(button =>
        button.addEventListener("click", () =>
          openSearchArtist(findItem(button.dataset.uri, [items]))));
    } else {
      wirePlayable(section, [items.flatMap(item => [item, ...(item.search_sources || [])])],
        item => recordSearchPreference(profile, epoch, item),
        ["albums","tracks"].includes(kind) ? item => openSearchDetail(item,kind) : null);
    }
  });
}

function syncSearchScope() {
  const profiles = {all:"Everyone", david:"David", kaelah:"Kaelah", alexis:"Alexis"};
  const providers = {all:"All services", apple:"Apple Music", spotify:"Spotify"};
  const types = {all:"All types", artists:"Artists", albums:"Albums", songs:"Songs",
    playlists:"Playlists", radio:"Stations"};
  $("#searchScope").textContent = [
    profiles[state.searchProfile] || "Unknown profile",
    providers[state.provider] || "Unknown service",
    types[state.searchType] || "Unknown type",
  ].join(" · ");
}

function closeSearchOptions() {
  $("#searchOptions").open = false;
}

function scrollSearchToTop() {
  $("#searchScroll").scrollTop = 0;
}

function syncSearchViewport() {
  const root = document.documentElement;
  const active = state.view === "search";
  root.classList?.toggle("search-view-active", active);
  const viewport = window.visualViewport;
  // Do not force a pinch-zoomed viewport into the unzoomed layout.
  const usable = active && viewport && Math.abs(viewport.scale - 1) < 0.02 &&
    Number.isFinite(viewport.height) && viewport.height > 0;
  if (usable) {
    root.style?.setProperty("--search-viewport-height", Math.round(viewport.height) + "px");
    root.style?.setProperty("--search-viewport-top", Math.max(0, Math.round(viewport.offsetTop || 0)) + "px");
  } else {
    root.style?.removeProperty("--search-viewport-height");
    root.style?.removeProperty("--search-viewport-top");
  }
  root.classList?.toggle("search-keyboard-open", !!usable &&
    root.clientHeight - viewport.height > 100);
}

function dismissSearchKeyboard() {
  if (state.view !== "search") return;
  // Dismiss only the keyboard. Never clear text, cancel the catalog stream,
  // reset scrolling, close a result detail, or dispatch another search.
  $("#searchInput").blur?.();
  syncSearchViewport();
}

function wireSearchKeyboardDismiss() {
  const view = $("#searchView");
  let start = null;
  const reset = () => { start = null; };
  view.addEventListener("touchstart", event => {
    reset();
    if (state.view !== "search" || document.activeElement !== $("#searchInput") ||
        event.touches.length !== 1 ||
        !event.target.closest?.("#searchScroll") ||
        event.target.closest?.("input, textarea, select, [contenteditable], #searchOptions")) return;
    const touch = event.touches[0];
    start = {id:touch.identifier, x:touch.clientX, y:touch.clientY};
  }, {passive:true});
  const move = event => {
    if (!start) return;
    if (event.touches.length > 1) { reset(); return; }
    const touch = Array.from(event.changedTouches || []).find(t => t.identifier === start.id);
    if (!touch) return;
    const dx = Math.abs(touch.clientX - start.x);
    const dy = touch.clientY - start.y;
    if (dy >= 48 && dy > dx * 1.4) {
      reset();
      dismissSearchKeyboard();
    } else if (dy < -20 || dx > 30 && dx > Math.abs(dy)) {
      reset();
    }
  };
  // Keep native scrolling enabled. Recognize the downward gesture during
  // scrolling as well as at its end, in case WebKit cancels the touch later.
  view.addEventListener("touchmove", move, {passive:true});
  view.addEventListener("touchend", event => { move(event); reset(); }, {passive:true});
  view.addEventListener("touchcancel", reset, {passive:true});
}

function searchScopeKey(query = $("#searchInput").value.trim()) {
  return JSON.stringify([query,state.provider,state.searchProfile,state.searchEngine,state.singleResponseCatalog,
    state.literalSearchQuery === query]);
}

function submitSearch() {
  closeSearchOptions();
  scrollSearchToTop();
  $("#searchInput").blur?.();
  // The keyboard Search key must not dispatch a duplicate of an automatic
  // catalog search already admitted for the same query and account scope.
  if (state.searchController && state.searchFullKey === searchScopeKey()) {
    if (state.searchResults) showSearchResults();
    return;
  }
  return runSearch();
}

function syncSearchType() {
  document.querySelectorAll(".search-type").forEach((button) => {
    const active = button.dataset.type === state.searchType;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  syncSearchScope();
}

function cancelSearch() {
  ++state.searchRequestId;
  state.searchController?.abort();
  state.searchController = null;
  state.searchFullKey = null;
  if (state.searchPreviewTimer !== null) window.clearTimeout(state.searchPreviewTimer);
  state.searchPreviewTimer = null;
}

function scheduleSearchPreview() {
  const query = $("#searchInput").value.trim();
  const planned=activePlanIntent(query);
  if(planned){
    const key=searchScopeKey(query);
    state.searchPreviewTimer=window.setTimeout(()=>{
      state.searchPreviewTimer=null;
      if(state.view==="search"&&searchScopeKey()===key)void runPlanSearch(planned,{},true);
    },550);
    return;
  }
  const curated=activeCuratedIntent(query);
  if(curated){
    const key=searchScopeKey(query);
    state.searchPreviewTimer=window.setTimeout(()=>{
      state.searchPreviewTimer=null;
      if(state.view==="search"&&searchScopeKey()===key)void runCuratedSearch(curated,"","",true);
    },550);
    return;
  }
  const genre = activeGenreIntent(query);
  if (genre) {
    const key=searchScopeKey(query);
    if (!genre.seed) {void runGenreSearch(genre);return;}
    // One debounced genre/source-choice lookup; native reads require selection.
    state.searchPreviewTimer=window.setTimeout(()=>{
      state.searchPreviewTimer=null;
      if (state.view==="search" && searchScopeKey()===key) void runGenreSearch(genre,"",genre.kind,true);
    },550);
    return;
  }
  const intent = activeRelationIntent(query);
  if (intent && !intent.seed) {showRelationSeeds({},intent);return;}
  const seed = intent?.seed || query;
  if (state.searchEngine !== "2" || seed.length < 3 || query.length > 160 ||
      /^[a-z][a-z0-9+.-]*:/i.test(seed)) return;
  const key = searchScopeKey(query);
  state.searchPreviewTimer = window.setTimeout(async () => {
    state.searchPreviewTimer = null;
    if (state.view !== "search" || searchScopeKey() !== key) return;
    const preview = runSearch({previewOnly:true, autoExpand:true});
    const previewId = state.searchRequestId;
    await preview;
    if (state.view !== "search" || state.searchRequestId !== previewId || searchScopeKey() !== key) return;
    // At least 900ms of typing inactivity, and the bounded local request
    // has completed. Only the newest query may expand automatically.
    state.searchPreviewTimer = window.setTimeout(() => {
      state.searchPreviewTimer = null;
      if (state.view === "search" && state.searchRequestId === previewId && searchScopeKey() === key)
        void runSearch({automatic:true});
    }, 550);
  }, 350);
}

function waitCatalogAdmission(ms, signal) {
  return new Promise((resolve,reject) => {
    if (signal.aborted) { reject(new Error("Search canceled")); return; }
    const canceled = () => {window.clearTimeout(timer);reject(new Error("Search canceled"));};
    const timer = window.setTimeout(() => {
      signal.removeEventListener("abort", canceled);
      resolve();
    },ms);
    signal.addEventListener("abort", canceled, {once:true});
  });
}

async function retryCatalogAdmission(load, signal, automatic) {
  // Only 503 admission refusals, not upstream/stream failures. The origin
  // bounds active work; canceled requests may still be completing upstream.
  for (const delay of automatic ? [0,2000,4000] : [0]) {
    if (delay) await waitCatalogAdmission(delay, signal);
    if (signal.aborted) throw new Error("Search canceled");
    try {return await load();}
    catch (error) {if (error.status !== 503 || !automatic || delay === 4000) throw error;}
  }
}

function progressiveCatalogEligible(query, previewOnly) {
  // David is the configured dual-service profile; other named profiles use one service.
  return !previewOnly && state.searchEngine === "2" && state.provider === "all"
    && ["all","david"].includes(state.searchProfile) && !state.singleResponseCatalog
    && query.length >= 3 && query.length <= 160 && !/^[a-z][a-z0-9+._-]*:/i.test(query)
    && typeof window.ReadableStream === "function" && typeof window.TextDecoder === "function";
}

async function readCatalogStream(path, options, onSnapshot) {
  const response = await fetch(path, {...options, cache:"no-store"});
  if (!response.ok) {
    const error = new Error(response.status === 503
      ? "Catalog search is busy; try again shortly" : "Catalog search could not start");
    error.status = response.status;
    error.unsupported = response.status === 404 || response.status === 405;
    throw error;
  }
  if (!response.headers.get("Content-Type")?.includes("application/x-ndjson")
      || !response.body?.getReader) throw new Error("Streaming response unavailable");
  const reader = response.body.getReader();
  const decoder = new window.TextDecoder();
  let buffer = "", total = 0, final = null;
  const frame = line => {
    if (!line.trim()) return;
    const msg = JSON.parse(line);
    if (final) throw new Error("Unexpected catalog frame after completion");
    if (msg.event === "error") throw new Error("Catalog search interrupted; try again");
    if (!msg.data || typeof msg.data !== "object" || !msg.data.search_meta) {
      throw new Error("Invalid catalog response");
    }
    if (msg.event === "snapshot") onSnapshot(msg.data);
    else if (msg.event === "complete") final = msg.data;
    else throw new Error("Unknown catalog response");
  };
  try {
    for (;;) {
      const {done,value} = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > 32 * 1024 * 1024) throw new Error("Catalog response too large");
      buffer += decoder.decode(value,{stream:true});
      let newline;
      while ((newline = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0,newline);
        buffer = buffer.slice(newline+1);
        frame(line);
      }
      if (buffer.length > 8 * 1024 * 1024) throw new Error("Catalog frame too large");
      if (final) return final;
    }
    buffer += decoder.decode();
    if (buffer.trim()) frame(buffer);
    if (!final) throw new Error("Catalog search ended before completion");
    return final;
  } finally {
    try {await reader.cancel();} catch (_) {}
    reader.releaseLock();
  }
}

async function runSearch({previewOnly = false, autoExpand = false, automatic = false} = {}) {
  const planned=activePlanIntent();
  if(planned)return runPlanSearch(planned,{},automatic);
  const curated=activeCuratedIntent();
  if(curated)return runCuratedSearch(curated,"","",automatic);
  const genre=activeGenreIntent();
  if (genre) return runGenreSearch(genre,"",genre.kind,automatic);
  // Automatic expansion is called only by the scope- and generation-checked
  // timer above. Preserve its already displayed library result during loading.
  const retainedPreview = automatic && state.searchResults?.search_meta?.stage === "library"
    ? state.searchResults : null;
  cancelSearch();
  state.searchResults = retainedPreview;
  const rawQuery = $("#searchInput").value.trim();
  const intent = activeRelationIntent(rawQuery);
  const query = intent?.seed ?? rawQuery;
  syncClearSearch();
  if (intent && !query) {showRelationSeeds({},intent);return;}
  if (!query || (previewOnly && (state.searchEngine !== "2" ||
      query.length < 3 || /^[a-z][a-z0-9+.-]*:/i.test(query)))) {
    $("#searchBody").innerHTML = "";
    return;
  }
  if (state.artistFilter && searchArtistKey(query) !== searchArtistKey(state.artistFilter)) state.artistFilter = null;
  const body = $("#searchBody");
  const requestId = state.searchRequestId;
  const controller = new AbortController();
  state.searchController = controller;
  const requestKey = searchScopeKey(rawQuery);
  if (!previewOnly) state.searchFullKey = requestKey;
  const base = `/api/search?q=${encodeURIComponent(query)}&provider=${encodeURIComponent(state.provider)}&profile=${encodeURIComponent(state.searchProfile)}&engine=${state.searchEngine}`;
  const current = () => requestId === state.searchRequestId && !controller.signal.aborted && searchScopeKey() === requestKey;
  const options = {signal: controller.signal};
  const show = (data) => {
    if (!current()) return;
    state.searchResults = data;
    showSearchResults();
  };
  if (progressiveCatalogEligible(query, previewOnly)) {
    if (!retainedPreview) {
      if (intent) showRelationSeeds({search_meta:{stage:"stream"}},intent);
      else body.innerHTML = '<div class="empty">Searching catalog…</div>';
    }
    let lastSnapshot = null;
    try {
      const streamPath = base.replace("/api/search?", "/api/search-stream?");
      const final = await retryCatalogAdmission(() => readCatalogStream(streamPath, options, data => {
        if (!current()) return;
        lastSnapshot = data;
        show(data);
      }), controller.signal, automatic);
      show(final);
    } catch (error) {
      if (!current()) return;
      if (error.unsupported && !lastSnapshot) {
        // An older origin has not dispatched a stream; retain its existing path.
        try { show(await api(base, options)); }
        catch (fallback) {
          if (current()) body.innerHTML = '<div class="empty">' + escapeHtml(fallback.message) + '</div>';
        }
      } else if (lastSnapshot) {
        show({...lastSnapshot, search_meta:{...lastSnapshot.search_meta,
          status:"partial", stream_interrupted:true}});
      } else if (retainedPreview) {
        show({...retainedPreview, search_meta:{...retainedPreview.search_meta, full_failed:true, full_pending:false}});
      } else {
        if (intent) showRelationSeeds({search_meta:{status:"partial"}},intent);
        else body.innerHTML = '<div class="empty">' + escapeHtml(error.message) + '</div>';
      }
    } finally {
      if (state.searchController === controller) {state.searchController = null;state.searchFullKey = null;}
    }
    return;
  }
  const usePreview = state.searchEngine === "2" && query.length >= 3
    && !/^[a-z][a-z0-9+.-]*:/i.test(query);
  if (!retainedPreview) {
    if (intent) showRelationSeeds({search_meta:{stage:previewOnly?"library":"stream",full_pending:true}},intent);
    else body.innerHTML = '<div class="empty">' + (previewOnly ? "Searching library…" : "Searching…") + '</div>';
  }
  let fullFinished = false;
  let previewData = retainedPreview;
  const previewTask = usePreview && !retainedPreview ? api(base + "&stage=library", options).then(data => {
    previewData = data;
    if (!fullFinished && current()) {
      show({...data, search_meta: {...data.search_meta, stage:"library",
        full_pending:!previewOnly || autoExpand}});
    }
  }).catch(() => {
    if (previewOnly && current()) {
      body.innerHTML = '<div class="empty">Library preview unavailable. Searching the catalog shortly.</div>';
    }
  }) : Promise.resolve();
  try {
    if (previewOnly) {
      await previewTask;
      return;
    }
    const data = await retryCatalogAdmission(() => api(base, options), controller.signal, automatic);
    fullFinished = true;
    show(data);
    // A slow preview must never replace the finished full result.
    controller.abort();
  } catch (error) {
    fullFinished = true;
    if (!current()) return;
    await previewTask;
    if (!current()) return;
    if (previewData) {
      show({...previewData, search_meta:{...previewData.search_meta,
        stage:"library", full_failed:true}});
    } else {
      if (intent) showRelationSeeds({search_meta:{status:"partial"}},intent);
      else body.innerHTML = `<div class="empty">${escapeHtml(error.message)}</div>`;
    }
  } finally {
    if (state.searchController === controller) {state.searchController = null;state.searchFullKey = null;}
  }
}

function traceAction(phase, detail = {}) {
  const entry = {time: new Date().toISOString(), version: APP_VERSION, phase, ...detail};
  state.actionTrace = [...state.actionTrace, entry].slice(-30);
  console.info("[Family Music standalone]", entry);
  try { sessionStorage.setItem("family-music-action-trace", JSON.stringify(state.actionTrace)); }
  catch (_) { console.warn("Family Music diagnostic storage unavailable; console trace retained"); }
  const panel = $("#actionDiagnostics");
  if (panel) panel.textContent = JSON.stringify(state.actionTrace, null, 2);
}

async function transport(action, button) {
  const qid = queueId();
  if (!qid || state.transportPending || !state.stateAvailable) return;
  const playerId = state.selectedPlayerId;
  const requestId = crypto.randomUUID();
  state.transportPending = true;
  button.setAttribute("aria-busy", "true");
  traceAction("transport_start", {requestId, selected: state.selectedPlayerId, queue: qid, action});
  try {
    await within(api("/api/transport", {
      method: "POST",
      body: JSON.stringify({queue_id: qid, action, request_id: requestId}),
    }), 15000);
    traceAction("transport_accepted", {requestId});
    button.classList.add("accepted");
    window.setTimeout(() => button.classList.remove("accepted"), 450);
    if (action === "play" || action === "pause") {
      await reconcileState("transport", playerId,
        () => action === "play" ? observedPlayback() === "playing" : observedPlayback() === "paused", requestId);
    } else {
      await refreshState({afterCurrent: true});
    }
  } catch (error) {
    traceAction("transport_error", {requestId, status: error.status || "network",
      originReference: error.requestId || "none"});
    showToast(`${error.message} (action ${requestId})`, 6000);
  } finally {
    state.transportPending = false;
    button.removeAttribute("aria-busy");
  }
}

function queueVolumeWrite(playerId, level, flush = false) {
  state.reconciliations.delete("volume");
  const bounded = Math.max(0, Math.min(100, Math.round(Number(level))));
  let writer = state.volumeWrites.get(playerId);
  if (!writer) {
    writer = {timer: null, inFlight: false, pendingLevel: null};
    state.volumeWrites.set(playerId, writer);
  }
  writer.pendingLevel = bounded;
  const drain = async () => {
    if (writer.inFlight || writer.pendingLevel === null) return;
    if (writer.timer) {
      clearTimeout(writer.timer);
      writer.timer = null;
    }
    const nextLevel = writer.pendingLevel;
    writer.pendingLevel = null;
    writer.inFlight = true;
    let accepted = false;
    try {
      await api("/api/volume", {
        method: "POST",
        body: JSON.stringify({player_id: playerId, level: nextLevel}),
      });
      accepted = true;
    } catch (error) {
      if (state.pendingVolume?.playerId === playerId) state.pendingVolume = null;
      showToast(error.message, 3000);
    } finally {
      writer.inFlight = false;
      if (writer.pendingLevel !== null) {
        writer.timer = window.setTimeout(drain, 0);
      } else {
        // Keep the optimistic value until observed or the bounded timeout.
        if (!accepted && state.pendingVolume?.playerId === playerId) {
          state.pendingVolume = null;
        }
        renderNow();
        if (accepted) void reconcileState("volume", playerId, () => {
          const p = state.players.find(item => item.player_id === playerId);
          const actual = p?.type === "group" ? p?.group_volume : p?.volume_level;
          return p?.available !== false && actual != null && Number(actual) === nextLevel;
        });
      }
    }
  };
  if (flush) {
    if (writer.timer) clearTimeout(writer.timer);
    writer.timer = null;
    void drain();
  } else if (!writer.timer) {
    writer.timer = window.setTimeout(drain, 45);
  }
}

function setVolume(level, flush = false) {
  const player = selectedPlayer();
  if (!player) return;
  const bounded = Math.max(0, Math.min(100, Math.round(Number(level))));
  state.pendingVolume = {
    playerId: player.player_id,
    level: bounded,
    expiresAt: Date.now() + 5000,
  };
  $("#volume").value = bounded;
  $("#volumeValue").textContent = bounded;
  queueVolumeWrite(player.player_id, bounded, flush);
}

async function toggleMute() {
  const player = selectedPlayer();
  if (!player) return;
  const currentMuted =
    state.pendingMute?.playerId === player.player_id
      ? state.pendingMute.muted
      : Boolean(player.volume_muted);
  const muted = !currentMuted;
  state.pendingMute = {playerId: player.player_id, muted, expiresAt: Date.now() + 5000};
  renderNow();
  try {
    await api("/api/mute", {
      method: "POST",
      body: JSON.stringify({player_id: player.player_id, muted}),
    });
  } catch (error) {
    state.pendingMute = null;
    renderNow();
    showToast(error.message, 3000);
  }
}

async function refreshNativeModes() {
  const player = selectedPlayer();
  if (!player || !isPhysicalSonos(player)) {
    state.nativeModes = null;
    state.nativeModesPlayerId = null;
    state.nativeModesFetchedAt = 0;
    return;
  }
  const playerId = player.player_id;
  if (state.nativeModesPlayerId === playerId &&
      Date.now() - state.nativeModesFetchedAt < 5000) return;
  // Reserve the refresh window before awaiting to coalesce polling calls.
  state.nativeModesPlayerId = playerId;
  state.nativeModesFetchedAt = Date.now();
  try {
    const modes = await api("/api/native-modes?queue_id=" + encodeURIComponent(playerId),
      {cache: "no-store"});
    // Ignore stale observations after destination changes.
    if (selectedPlayer()?.player_id !== playerId) return;
    state.nativeModes = modes;
    state.nativeModesPlayerId = playerId;
    state.nativeModesFetchedAt = Date.now();
    renderNow();
  } catch (error) {
    // Native modes are optional. A failed observation must not produce
    // recurring toast errors or incorrectly mark shuffle as enabled.
    if (selectedPlayer()?.player_id !== playerId) return;
    state.nativeModes = {available: false};
    state.nativeModesPlayerId = playerId;
    state.nativeModesFetchedAt = Date.now();
    renderNow();
  }
}

async function queueControl(action, value) {
  const player = selectedPlayer();
  const queue = selectedQueue();
  const maActive = maQueueActive(queue, player);
  const nativeAvailable = isPhysicalSonos(player) &&
    state.nativeModesPlayerId === player.player_id && state.nativeModes?.available;
  const modeAction = action === "shuffle" || action === "repeat";
  if (modeAction && !maActive && !nativeAvailable) {
    showToast("Shuffle and repeat unavailable for this source", 3000);
    return;
  }
  const qid = maActive ? queue?.queue_id : player?.player_id;
  if (!qid) return;
  const endpoint = modeAction && !maActive ? "/api/native-mode-control" : "/api/queue-control";
  try {
    await api(endpoint, {method:"POST", body:JSON.stringify({queue_id:qid, action, value})});
  } catch (error) {
    // MA may report a stale queue as active but reject its shuffle/repeat
    // command. A Sonos-native fallback is safe only when we have a fresh
    // physical mode observation; never retry unknown/timeout outcomes.
    if (!(modeAction && maActive && nativeAvailable && error.status === 502)) {
      showToast(error.message, 3000);
      return;
    }
    try {
      await api("/api/native-mode-control", {method:"POST",
        body:JSON.stringify({queue_id:player.player_id, action, value})});
    } catch (fallbackError) {
      showToast(fallbackError.message, 3000);
      return;
    }
  }
  state.nativeModesFetchedAt = 0;
  await refreshState();
  await refreshNativeModes();
}

function toggleShuffle() {
  const player = selectedPlayer();
  const queue = selectedQueue();
  const native = state.nativeModesPlayerId === player?.player_id ? state.nativeModes : null;
  const current = isPhysicalSonos(player) && native?.available
    ? Boolean(native.shuffle)
    : maQueueActive(queue, player) ? Boolean(queue.shuffle_enabled) : false;
  void queueControl("shuffle", !current);
}

function toggleRepeat() {
  const player = selectedPlayer();
  const queue = selectedQueue();
  const native = state.nativeModesPlayerId === player?.player_id ? state.nativeModes : null;
  const current = isPhysicalSonos(player) && native?.available
    ? native.repeat || "off"
    : maQueueActive(queue, player) ? queue.repeat_mode || "off" : "off";
  const next = current === "off" ? "one" : current === "one" ? "all" : "off";
  void queueControl("repeat", next);
}

function seekTo(percent) {
  const queue = selectedQueue();
  const item = queue?.current_item;
  const duration = Number(item?.duration || item?.media_item?.duration || 0);
  if (!duration) return;
  queueControl("seek", Math.round(duration * Number(percent) / 100));
}

function nudgeVolume(delta) {
  setVolume(effectiveVolume(selectedPlayer()) + delta, true);
}

function closeOverlay() {
  state.destinationOpen = false;
  state.balanceOpen = false;
  state.groupOpen = false;
  $("#overlay").classList.remove("open");
  $("#overlay").innerHTML = "";
  $(".tabbar")?.classList.remove("overlay-hidden");
}

function renderDestinationOverlay() {
  state.destinationOpen = true; state.balanceOpen = false;
  const options = state.players.map((p) => {
    const selected = p.player_id === state.selectedPlayerId;
    return `<button class="destination-option ${selected?"selected":""}" data-player="${escapeHtml(p.player_id)}"><span>${p.type==="group"?"▣":"◉"}</span><span>${escapeHtml(playerName(p))}</span><span class="destination-status">${destinationActivityMarkup(p, selected)}</span></button>`;
  }).join("");
  $("#overlay").classList.add("open");
  $(".tabbar")?.classList.add("overlay-hidden");
  $("#overlay").innerHTML = `<button class="scrim" aria-label="Close"></button><div class="popover"><h3>Play in</h3>${options}</div>`;
  $(".scrim").addEventListener("click", closeOverlay);
  document.querySelectorAll("[data-player]").forEach((button) => button.addEventListener("click", () => {
    closeTrackList();
    state.selectedPlayerId = button.dataset.player;
    localStorage.setItem("family-music-player-id", state.selectedPlayerId);
    closeOverlay(); renderNow();
  }));
}

function groupButtonState(memberId) {
  const context = sonosGroupContext();
  const pending = state.pendingGroup?.memberId === memberId ? state.pendingGroup : null;
  const member = context?.memberIds.has(memberId) || false;
  if (pending && Date.now() < pending.expiresAt) {
    return {
      checked: pending.action === "join",
      pending: true,
      label: pending.action === "join" ? "Joining…" : "Leaving…",
    };
  }
  return {checked: member, pending: false, label: member ? "Joined" : "Add"};
}

function updateGroupOverlay() {
  if (!state.groupOpen) return;
  const context = sonosGroupContext();
  if (!context) {
    closeOverlay();
    return;
  }
  document.querySelectorAll(".group-speaker-option[data-member]").forEach((button) => {
    const memberId = button.dataset.member;
    const current = groupButtonState(memberId);
    button.classList.toggle("joined", current.checked);
    button.classList.toggle("pending", current.pending);
    button.setAttribute("aria-pressed", String(current.checked));
    button.setAttribute("aria-busy", String(current.pending));
    const mark = button.querySelector(".group-speaker-mark");
    const status = button.querySelector(".group-speaker-status");
    if (mark) mark.textContent = current.pending ? "◌" : current.checked ? "✓" : "○";
    if (status) status.textContent = current.label;
  });
}

function groupBalanceMarkup(memberIds) {
  const members = Array.from(memberIds)
    .map((id) => state.players.find((player) => player.player_id === id))
    .filter(Boolean);
  if (members.length < 2) return "";
  const avg = Math.round(
    members.reduce((sum, player) => sum + effectiveVolume(player), 0) / members.length
  );
  return `
    <div class="group-balance-section">
      <h4>Speaker Balance</h4>
      <div class="balance-help">Shape where the sound comes from without switching speakers.</div>
      ${members.map((player) => {
        const trim = Math.max(
          -12,
          Math.min(12, Math.round((effectiveVolume(player) - avg) / 2))
        );
        return `<div class="balance-row">
          <div class="balance-name">${escapeHtml(playerName(player))}</div>
          <input class="member-trim" data-member="${escapeHtml(player.player_id)}"
            data-base="${avg}" type="range" min="-12" max="12" step="1" value="${trim}"
            aria-label="${escapeHtml(playerName(player))} balance">
        </div>`;
      }).join("")}
      <div class="balance-scale"><span>Less</span><span>Neutral</span><span>More</span></div>
      <button class="reset-balance" data-reset-balance>Reset Balance</button>
    </div>
  `;
}

function wireMemberTrimControls() {
  document.querySelectorAll(".member-trim").forEach((slider) => {
    const apply = () => {
      const target = Math.max(
        0,
        Math.min(100, Number(slider.dataset.base) + Number(slider.value) * 2)
      );
      const player = state.players.find(
        (item) => item.player_id === slider.dataset.member
      );
      if (!player) return;
      state.pendingVolume = {
        playerId: player.player_id,
        level: target,
        expiresAt: Date.now() + 5000,
      };
      queueVolumeWrite(player.player_id, target, false);
    };
    slider.addEventListener("input", () => apply(false));
    slider.addEventListener("change", () => {
      const target = Math.max(
        0,
        Math.min(100, Number(slider.dataset.base) + Number(slider.value) * 2)
      );
      queueVolumeWrite(slider.dataset.member, target, true);
    });
  });
  document.querySelectorAll("[data-reset-balance]").forEach((button) => {
    button.addEventListener("click", () => {
      button.closest(".group-balance-section, .popover")
        ?.querySelectorAll(".member-trim")
        .forEach((slider) => {
          slider.value = 0;
          slider.dispatchEvent(new Event("change"));
        });
    });
  });
}

function sleep(ms) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function observeGroupChange(operation) {
  const anchor = state.players.find((p) => p.player_id === operation.anchorId);
  const member = state.players.find((p) => p.player_id === operation.memberId);
  const context = sonosGroupContext(anchor);
  if (!anchor || !member || !context) return null;
  const leader = state.players.find((p) => p.player_id === context.leaderId);
  if (!leader || leader.available === false) return null;
  const listed = context.memberIds.has(operation.memberId);
  // Require reciprocal topology, not just an old coordinator's member list.
  const memberLeader = member.synced_to || member.player_id;
  if (operation.action === "join") {
    return listed && memberLeader === context.leaderId ? context : null;
  }
  return !listed && memberLeader !== context.leaderId ? context : null;
}

function reconcileGroupChange(operation) {
  const context = observeGroupChange(operation);
  if (!context) return false;
  operation.outcome = "confirmed";
  if (operation.followSuccessor && state.selectedPlayerId === operation.playerId) {
    state.selectedPlayerId = context.leaderId;
    localStorage.setItem("family-music-player-id", state.selectedPlayerId);
  }
  traceAction("group_confirmed", {requestId: operation.requestId, leader: context.leaderId});
  return true;
}

async function waitForGroupMembership(memberId, action, operation = state.pendingGroup) {
  if (!operation) return false;
  while (Date.now() < operation.expiresAt) {
    let fresh = false;
    try { fresh = await within(refreshState(), Math.max(1, operation.expiresAt - Date.now())); }
    catch (_) { break; }
    if (fresh && reconcileGroupChange(operation)) {
      state.pendingGroup = null;
      if (state.groupOpen) renderGroupOverlay();
      return true;
    }
    await sleep(1500);
  }
  return false;
}

async function toggleGroupMember(memberId) {
  const player = selectedPlayer();
  const context = sonosGroupContext(player);
  if (!player || !context || state.pendingGroup) return;
  const action = context.memberIds.has(memberId) ? "leave" : "join";
  if (action === "leave" && context.memberIds.size <= 1) return;
  const survivors = [...context.memberIds].filter((id) => id !== memberId).sort();
  const operation = {memberId, action, playerId: player.player_id,
    anchorId: action === "leave" && memberId === context.leaderId ? survivors[0] : player.player_id,
    followSuccessor: action === "leave" && memberId === context.leaderId,
    requestId: crypto.randomUUID(), outcome: "sending", expiresAt: Infinity};
  state.pendingGroup = operation;
  state.lastGroupChange = operation;
  updateGroupOverlay();
  traceAction("group_start", {requestId: operation.requestId, selected: player.player_id, memberId, action});
  try {
    const result = await within(api("/api/group-member", {
      method: "POST",
      body: JSON.stringify({player_id: player.player_id, member_id: memberId, action,
        request_id: operation.requestId}),
    }), 30000);
    operation.outcome = "accepted";
    // Start the observation budget after command acceptance, not before it.
    operation.expiresAt = Date.now() + Math.min(result.confirmation_timeout_ms || GROUP_CONFIRM_MS, GROUP_CONFIRM_MS);
    traceAction("group_accepted", {requestId: operation.requestId});
  } catch (error) {
    if (error.outcome === "rejected") {
      operation.outcome = "rejected";
      state.pendingGroup = null;
      showToast(error.message, 5000);
      traceAction("group_rejected", {requestId: operation.requestId});
      updateGroupOverlay();
      return;
    }
    // A lost response cannot tell us whether the command executed. Observe;
    // never issue a second join/leave automatically.
    operation.outcome = "unknown";
    operation.expiresAt = Date.now() + GROUP_CONFIRM_MS;
    traceAction("group_response_unknown", {requestId: operation.requestId});
  }
  const confirmed = await waitForGroupMembership(memberId, action, operation);
  state.pendingGroup = null;
  if (!confirmed) {
    operation.outcome = "unknown";
    showToast("Group command outcome unknown; refresh topology before retrying", 6000);
    traceAction("group_confirmation_unavailable", {requestId: operation.requestId});
  }
  updateGroupOverlay();
}

function renderGroupOverlay() {
  const player = selectedPlayer();
  const context = sonosGroupContext(player);
  if (!context) {
    renderBalanceOverlay();
    return;
  }
  state.groupOpen = true; state.destinationOpen = false; state.balanceOpen = false;
  const speakers = state.players.filter((item) => isPhysicalSonos(item));
  const rows = speakers.map((member) => {
    const current = groupButtonState(member.player_id);
    const coordinator = member.player_id === context.leaderId;
    const onlyMember = coordinator && context.memberIds.size <= 1;
    const detail = coordinator
      ? (onlyMember ? "Current playback" : "Current playback · tap to remove")
      : "Tap to " + (current.checked ? "remove" : "add");
    return `<button class="group-speaker-option ${current.checked?"joined":""}" data-member="${escapeHtml(member.player_id)}" aria-pressed="${current.checked}" ${onlyMember?"disabled":""}>
      <span class="group-speaker-mark">${current.checked?"✓":"○"}</span>
      <span class="group-speaker-copy"><strong>${escapeHtml(playerName(member))}</strong><small>${detail}</small></span>
      <span class="group-speaker-status">${coordinator?"Playing":current.label}</span>
    </button>`;
  }).join("");
  const balance = groupBalanceMarkup(context.memberIds);
  $("#overlay").classList.add("open");
  $(".tabbar")?.classList.add("overlay-hidden");
  $("#overlay").innerHTML = `<button class="scrim" aria-label="Close"></button><div class="popover"><h3>Group Speakers</h3><div class="group-help">Add or remove speakers from this synchronized Sonos session.</div><div class="group-speaker-list">${rows}</div>${balance}</div>`;
  $(".scrim").addEventListener("click", closeOverlay);
  document.querySelectorAll(".group-speaker-option[data-member]").forEach((button) => {
    if (!button.disabled) button.addEventListener("click", () => toggleGroupMember(button.dataset.member));
  });
  wireMemberTrimControls();
}

function renderBalanceOverlay() {
  const player = selectedPlayer();
  state.balanceOpen = true; state.destinationOpen = false;
  const ids = Array.isArray(player?.group_childs) ? player.group_childs : [];
  const members = ids.map((id) => state.players.find((p) => p.player_id === id)).filter(Boolean);
  let body = '<div class="balance-help">This destination is a single speaker.</div>';
  if (members.length) {
    const avg = Math.round(members.reduce((s,p)=>s+effectiveVolume(p),0)/members.length);
    body = '<div class="balance-help">Shape where the sound comes from. No percentages to manage.</div>' +
      members.map((p) => {
        const trim = Math.max(-12, Math.min(12, Math.round((effectiveVolume(p)-avg)/2)));
        return `<div class="balance-row"><div class="balance-name">${escapeHtml(playerName(p))}</div><input class="member-trim" data-member="${escapeHtml(p.player_id)}" data-base="${avg}" type="range" min="-12" max="12" step="1" value="${trim}"></div>`;
      }).join("") +
      '<div class="balance-scale"><span>Less</span><span>Neutral</span><span>More</span></div><button class="reset-balance" data-reset-balance>Reset Balance</button>';
  }
  $("#overlay").classList.add("open");
  $(".tabbar")?.classList.add("overlay-hidden");
  $("#overlay").innerHTML = `<button class="scrim" aria-label="Close"></button><div class="popover"><h3>Speaker Balance</h3>${body}</div>`;
  $(".scrim").addEventListener("click", closeOverlay);
  wireMemberTrimControls();
}

let voiceRecognition = null;

function startVoiceSearch() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const input = $("#searchInput");
  const button = $("#voiceSearch");
  const status = $("#voiceStatus");
  if (!SpeechRecognition || !window.isSecureContext) {
    // iOS home-screen apps served over plain HTTP cannot request microphone
    // permission for Web Speech. Keep keyboard dictation accessible instead.
    input.focus();
    status.textContent = "Use the microphone on your iPhone keyboard to dictate a search.";
    showToast("Use the microphone on your iPhone keyboard to dictate", 4000);
    return;
  }
  if (voiceRecognition) {
    voiceRecognition.stop();
    return;
  }
  const recognition = new SpeechRecognition();
  voiceRecognition = recognition;
  recognition.lang = navigator.language || "en-US";
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;
  button.setAttribute("aria-pressed", "true");
  button.setAttribute("aria-label", "Stop voice search");
  button.classList.add("listening");
  status.textContent = "Listening for your search";
  recognition.onresult = (event) => {
    const transcript = event.results?.[0]?.[0]?.transcript?.trim();
    if (transcript) {
      input.value = transcript;
      status.textContent = "Recognized " + transcript + ". Searching.";
      void submitSearch();
    }
  };
  recognition.onerror = (event) => {
    status.textContent = "Voice search unavailable: " + (event.error || "unknown error");
    showToast("Voice search unavailable. Use keyboard dictation.", 4000);
  };
  recognition.onend = () => {
    voiceRecognition = null;
    button.classList.remove("listening");
    button.setAttribute("aria-pressed", "false");
    button.setAttribute("aria-label", "Search by voice");
  };
  try {
    recognition.start();
  } catch (error) {
    recognition.onend();
    input.focus();
    showToast("Use keyboard dictation for voice search", 3500);
  }
}

function wire() {
  syncSearchType();
  syncSearchPreferences();
  syncClearSearch();
  $("#clearSearch").addEventListener("pointerdown", event=>event.preventDefault());
  $("#clearSearch").addEventListener("click", clearSearchText);
  $("#closeSearchDetail").addEventListener("click", backSearchDetail);
  window.visualViewport?.addEventListener("resize", syncSearchViewport);
  window.visualViewport?.addEventListener("scroll", syncSearchViewport);
  window.addEventListener?.("resize", syncSearchViewport);
  wireSearchKeyboardDismiss();
  $("#searchInput").addEventListener("blur", syncSearchViewport);
  $("#searchInput").addEventListener("focus", () => {
    closeSearchOptions();
    scrollSearchToTop();
    syncSearchViewport();
  });
  $("#searchOptions").addEventListener("toggle", () => {
    if ($("#searchOptions").open) $("#searchInput").blur?.();
  });
  $("#personalizeSearch").addEventListener("change", () => {
    ++state.searchPreferenceEpoch;
    const enabled = $("#personalizeSearch").checked;
    writeSearchPreferences(state.searchProfile, {enabled, entries:[]});
    syncSearchPreferences();
    if (state.searchResults) showSearchResults();
  });
  $("#resetSearchPreferences").addEventListener("click", () => {
    ++state.searchPreferenceEpoch;
    writeSearchPreferences(state.searchProfile, {enabled:readSearchPreferences(state.searchProfile).enabled, entries:[]});
    syncSearchPreferences();
    if (state.searchResults) showSearchResults();
  });
  const catalogToggle = $("#singleResponseCatalog");
  catalogToggle.checked = state.singleResponseCatalog;
  catalogToggle.addEventListener("change", () => {
    state.singleResponseCatalog = catalogToggle.checked;
    localStorage.setItem("family-music-single-response", String(state.singleResponseCatalog));
    if ($("#searchInput").value.trim()) void submitSearch();
  });
  const engineToggle = $("#classicSearch");
  engineToggle.checked = state.searchEngine === "legacy";
  engineToggle.addEventListener("change", () => {
    ++state.searchPreferenceEpoch;
    state.searchEngine = engineToggle.checked ? "legacy" : "2";
    syncSearchPreferences();
    localStorage.setItem("family-music-search-engine", state.searchEngine);
    state.searchType = engineToggle.checked ? "albums" : "all";
    state.artistFilter = null;
    syncSearchType();
    runSearch();
  });
  $("#stopAllMusic").addEventListener("click", stopWholeHouse);
  document.querySelectorAll(".tabbar button[data-view]").forEach((button)=>button.addEventListener("click",()=>setView(button.dataset.view)));
  document.querySelectorAll(".back-now").forEach((b)=>b.addEventListener("click",()=>setView("now")));
  document.querySelectorAll(".search-profile").forEach((button)=>{
    const active = button.dataset.searchProfile === state.searchProfile;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
    button.addEventListener("click",()=>{
      ++state.searchPreferenceEpoch;
      state.searchProfile = button.dataset.searchProfile;
      syncSearchPreferences();
      syncSearchScope();
      localStorage.setItem("family-music-search-profile", state.searchProfile);
      document.querySelectorAll(".search-profile").forEach((node)=>{
        node.classList.toggle("active", node === button);
        node.setAttribute("aria-pressed", String(node === button));
      });
      state.searchResults = null;
      if ($("#searchInput").value.trim()) runSearch();
    });
  });
  document.querySelectorAll(".provider[data-provider]").forEach((button)=>button.addEventListener("click",()=>{
    state.provider=button.dataset.provider;
    document.querySelectorAll(".provider[data-provider]").forEach((n)=>{
      n.classList.toggle("active",n===button);
      n.setAttribute("aria-pressed",String(n===button));
    });
    syncSearchScope();
    if($("#searchInput").value.trim())runSearch();
  }));
  document.querySelectorAll(".search-type").forEach((button)=>button.addEventListener("click",()=>{state.searchType=button.dataset.type;if(state.searchType!=="albums")state.artistFilter=null;syncSearchType();if(state.searchResults)showSearchResults();}));
  document.querySelectorAll(".favorite-profile").forEach((button)=>{
    const active = button.dataset.favoriteProfile === state.favoritesProfile;
    button.classList.toggle("active",active);
    button.setAttribute("aria-pressed",String(active));
    button.addEventListener("click",()=>{
      state.favoritesProfile = button.dataset.favoriteProfile;
      localStorage.setItem("family-music-favorites-profile",state.favoritesProfile);
      document.querySelectorAll(".favorite-profile").forEach((n)=>{
        const selected = n === button;
        n.classList.toggle("active",selected);
        n.setAttribute("aria-pressed",String(selected));
      });
      state.favoritesResults = null;
      state.favoritesResultsProfile = null;
      $("#favoritesBody").innerHTML = '<div class="empty">Loading favorites…</div>';
      loadFavorites();
    });
  });
  document.querySelectorAll(".favorite-provider").forEach((button)=>button.addEventListener("click",()=>{state.favoritesProvider=button.dataset.favoriteProvider;document.querySelectorAll(".favorite-provider").forEach((n)=>{n.classList.toggle("active",n===button);n.setAttribute("aria-pressed",String(n===button));});showFavorites();}));
  $("#searchInput").addEventListener("input", () => {
    resetSearchText();
    scheduleSearchPreview();
  });
  $("#searchButton").addEventListener("click", submitSearch);
  $("#voiceSearch").addEventListener("click", startVoiceSearch);
  $("#searchInput").addEventListener("keydown",(event)=>{
    if(event.key==="Enter" && !event.isComposing){event.preventDefault();void submitSearch();}
  });
  $("#openSearch").addEventListener("click",()=>setView("search"));
  $("#destination").addEventListener("click",renderDestinationOverlay);
  $("#more").addEventListener("click",()=>isPhysicalSonos(selectedPlayer())?renderGroupOverlay():renderBalanceOverlay);
  $("#previous").addEventListener("click",(event)=>transport("previous",event.currentTarget));
  $("#next").addEventListener("click",(event)=>transport("next",event.currentTarget));
  $("#playPause").addEventListener("click",(event)=>transport(observedPlayback()==="playing"?"pause":"play",event.currentTarget));
  const artwork = $("#artwork");
  const cancelArtworkHold = () => {
    if (state.artworkHoldTimer) clearTimeout(state.artworkHoldTimer);
    state.artworkHoldTimer = null;
  };
  artwork.addEventListener("pointerdown", event => {
    if (event.button !== 0) return;
    cancelArtworkHold();
    state.artworkHoldTimer = window.setTimeout(() => {
      state.artworkHoldTimer = null;
      void openTrackList();
    }, 1000);
  });
  for (const event of ["pointerup", "pointercancel", "pointerleave"]) {
    artwork.addEventListener(event, cancelArtworkHold);
  }
  // iOS Safari can open the native image Share menu before the hold timer.
  // A non-passive touchstart cancellation suppresses that native gesture while
  // pointer events continue to drive our own one-second hold.
  artwork.addEventListener("touchstart", event => {
    if (event.touches.length === 1) event.preventDefault();
  }, {passive:false});
  artwork.addEventListener("contextmenu", event => event.preventDefault());
  $("#shuffle").addEventListener("click",toggleShuffle);
  $("#repeat").addEventListener("click",toggleRepeat);
  $("#mute").addEventListener("click",toggleMute);
  $("#volumeDown").addEventListener("click",()=>nudgeVolume(-1));
  $("#volumeUp").addEventListener("click",()=>nudgeVolume(1));
  $("#volume").addEventListener("pointerdown",()=>{state.volumeDragging=true;});
  for (const event of ["pointerup", "pointercancel", "blur"]) {
    // Do not rewrite the range value on pointerup: change still needs its final
    // input value. The next observation will render it, even if focus remains.
    $("#volume").addEventListener(event,()=>{state.volumeDragging=false;});
  }
  $("#volume").addEventListener("input",(event)=>setVolume(event.target.value,false));
  $("#volume").addEventListener("change",(event)=>{state.volumeDragging=false;setVolume(event.target.value,true);});
  $("#progress").addEventListener("pointerdown",()=>{state.seeking=true;});
  $("#progress").addEventListener("input",(event)=>{
    state.seeking=true;
    const duration=Number(selectedQueue()?.current_item?.duration||0);
    $("#elapsed").textContent=formatTime(duration*Number(event.target.value)/100);
  });
  $("#progress").addEventListener("change",(event)=>{seekTo(event.target.value);state.seeking=false;});
}

function schedulePoll(delay = 1500) {
  if (state.pollTimer) clearTimeout(state.pollTimer);
  state.pollTimer = window.setTimeout(async () => {
    const ok = await refreshState();
    const nextDelay = ok
      ? 1500
      : Math.min(12000, 1500 * (2 ** state.pollFailures));
    schedulePoll(nextDelay);
  }, delay);
}

async function boot() {
  wire();
  document.documentElement.dataset.familyMusicVersion = APP_VERSION;
  const info = $("#buildInfo");
  if (info) info.textContent = `Standalone frontend ${APP_VERSION}; checking backend…`;
  try {
    const backend = await api("/api/info");
    if (backend.frontend !== "standalone" || typeof backend.version !== "string") {
      throw new Error("Backend version probe returned an unexpected response");
    }
    if (info) info.textContent = `Standalone frontend ${APP_VERSION}; backend ${backend.version}`;
    traceAction("client_loaded", {backendVersion: backend.version});
  } catch (_) {
    if (info) info.textContent = `Standalone frontend ${APP_VERSION}; backend version unavailable`;
    console.warn("Family Music backend version probe failed");
  }
  await refreshState();
  schedulePoll(1500);
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/service-worker.js");
}

boot();
