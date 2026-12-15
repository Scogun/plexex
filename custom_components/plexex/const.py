"""PlexEx constants."""
DOMAIN = "plexex"
PLEX_DOMAIN = "plex"
CONF_PLEX_ENTRY_ID = "plex_entry_id"
CONF_SERVER = "server"
SERVICE_SEARCH = "search"
SERVICE_MARK = "mark"
SERVICE_SKIP_MARKER = "skip_marker"

# Library item types plexex.search can look for.
SEARCH_TYPES = ("movie", "show", "season", "episode")
MARK_STATUSES = ("watched", "unwatched")

# Marker types reported by Plex. A credits marker Plex flags as final is
# reported as its own kind, so the last credits can be told from earlier ones.
MARKER_TYPE_CREDITS = "credits"
MARKER_TYPES = ("intro", MARKER_TYPE_CREDITS, "commercial")
MARKER_KIND_FINAL_CREDITS = "final_credits"
MARKER_KINDS = (*MARKER_TYPES, MARKER_KIND_FINAL_CREDITS)
MARKER_STARTED = "started"
MARKER_ENDED = "ended"

# Event types of the playback event entity, e.g. "intro_started". Each one is
# also fired on the Home Assistant bus with the domain prefix, e.g.
# "plexex_intro_started".
MARKER_EVENT_TYPES = tuple(
    f"{kind}_{phase}"
    for kind in MARKER_KINDS
    for phase in (MARKER_STARTED, MARKER_ENDED)
)

# A player starting or stopping a movie or an episode is reported the same
# way, as "playback_started" and "playback_stopped".
PLAYBACK_KIND = "playback"
PLAYBACK_STARTED = "started"
PLAYBACK_STOPPED = "stopped"
PLAYBACK_EVENT_TYPES = (
    *MARKER_EVENT_TYPES,
    f"{PLAYBACK_KIND}_{PLAYBACK_STARTED}",
    f"{PLAYBACK_KIND}_{PLAYBACK_STOPPED}",
)
EVENT_PREFIX = f"{DOMAIN}_"

WEBHOOK_EVENTS = {
    "library.new": "library_item_added",
    "library.on.deck": "library_item_on_deck",
    "media.scrobble": "media_watched",
    "media.rate": "media_rated",
    "admin.database.backup": "database_backup_completed",
    "admin.database.corrupted": "database_corrupted",
    "device.new": "device_added",
}
WEBHOOK_EVENT_TYPES = tuple(WEBHOOK_EVENTS.values())
