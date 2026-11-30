"""Monitor Plex integration media-player updates for playback markers."""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers import entity_registry
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .common import get_plex_entry, resolve_plex_connection
from .const import DOMAIN, EVENT_PREFIX, MARKER_ENDED, MARKER_STARTED
from .models import Marker, MediaMarkers
from .plex_client import get_markers

_LOGGER = logging.getLogger(__name__)
MARKER_CACHE_SIZE = 256
# How long to wait before reading markers again after Plex could not be read.
MARKERS_RETRY_INTERVAL = timedelta(minutes=1)
POSITION_CHECK_INTERVAL = timedelta(seconds=1)
# Checked position of a playback that just began: before any marker, so a
# marker at the very beginning of the media is still entered.
BEFORE_MEDIA_START = -1.0


@dataclass(eq=False)
class MarkerListener:
    """A subscriber to one kind of marker event, shifted by its own offset.

    The offset is in seconds: negative is before the marker boundary, positive
    after it. The listener is notified with the data of the event.
    """

    kind: str
    phase: str
    offset: float
    notify: Callable[[dict[str, Any]], None]


# Listeners live outside the monitors: automations attach before a server is
# set up and stay attached while its config entry reloads.
DATA_MARKER_LISTENERS: HassKey[list[MarkerListener]] = HassKey(
    f"{DOMAIN}_marker_listeners"
)


@callback
def async_listen_marker(hass: HomeAssistant, listener: MarkerListener) -> CALLBACK_TYPE:
    """Notify a listener of marker events on every server, until removed."""
    listeners = hass.data.setdefault(DATA_MARKER_LISTENERS, [])
    listeners.append(listener)

    @callback
    def remove() -> None:
        listeners.remove(listener)

    return remove


def _crossed(
    marker: Marker, phase: str, offset: float, checked: float, position: float
) -> bool:
    """Return whether playback moved over the start or the end of a marker.

    The offset moves that boundary. A seek over the whole marker, or backward
    into it, is not a crossing.
    """
    start, end = marker.start / 1000, marker.end / 1000
    if phase == MARKER_STARTED:
        # A new playback is checked from just before the media start, so an
        # early start has to stay inside the media to be noticed at all.
        start = max(start + offset, 0.0)
        return checked < start <= position < end
    end += offset
    return start <= checked < end <= position


@dataclass
class Playback:
    """Latest playback position reported for one Plex media player."""

    rating_key: int
    playing: bool
    position: float
    updated_at: datetime
    user: str | None
    player_name: str | None
    checked_position: float = BEFORE_MEDIA_START

    def position_at(self, now: datetime) -> float:
        """Estimate the position from the latest Plex position update."""
        if not self.playing:
            return self.position
        return self.position + max(0.0, (now - self.updated_at).total_seconds())


class PlexPlaybackMonitor:
    """Use Plex media-player state updates, without polling Plex sessions."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the monitor for one linked Plex server."""
        self.hass = hass
        self._entry = entry
        self._plex_entry_id: str | None = None
        self._playbacks: dict[str, Playback] = {}
        self._markers: OrderedDict[int, MediaMarkers | None] = OrderedDict()
        self._loading: set[int] = set()
        self._retry_at: dict[int, datetime] = {}

    def start(self) -> None:
        """Listen for state updates pushed by Plex media players."""
        plex_entry = get_plex_entry(self.hass, self._entry)
        if plex_entry is None:
            _LOGGER.warning(
                "Cannot monitor Plex media players: linked Plex entry is missing"
            )
            return
        self._plex_entry_id = plex_entry.entry_id

        self._entry.async_on_unload(
            self.hass.bus.async_listen(
                EVENT_STATE_CHANGED, self._async_state_changed
            )
        )
        self._entry.async_on_unload(
            async_track_time_interval(
                self.hass,
                self._async_check_positions,
                POSITION_CHECK_INTERVAL,
            )
        )
        self.hass.async_create_task(
            self._async_seed_active_players(plex_entry.entry_id)
        )

    async def _async_seed_active_players(self, plex_entry_id: str) -> None:
        """Establish a baseline for Plex players already active at startup."""
        registry = entity_registry.async_get(self.hass)
        for entity in entity_registry.async_entries_for_config_entry(
            registry, plex_entry_id
        ):
            if entity.domain == "media_player":
                await self._async_update_player(
                    entity.entity_id,
                    self.hass.states.get(entity.entity_id),
                    seed=True,
                )

    async def _async_state_changed(
        self, event: Event[EventStateChangedData]
    ) -> None:
        """Handle playback updates pushed by the official Plex integration."""
        entity_id = event.data["entity_id"]
        if not entity_id.startswith("media_player."):
            return

        registry_entry = entity_registry.async_get(self.hass).async_get(entity_id)
        if (
            registry_entry is None
            or registry_entry.config_entry_id != self._plex_entry_id
        ):
            return

        await self._async_update_player(entity_id, event.data["new_state"])

    async def _async_update_player(
        self, entity_id: str, state: State | None, *, seed: bool = False
    ) -> None:
        """Record the playback position of one Plex media player."""
        if state is None or state.state not in {"playing", "paused"}:
            self._playbacks.pop(entity_id, None)
            return

        attributes = state.attributes
        rating_key = attributes.get("media_content_id")
        position = attributes.get("media_position")
        if rating_key is None or not isinstance(position, (int, float)):
            return

        updated_at = attributes.get("media_position_updated_at")
        if not isinstance(updated_at, datetime):
            updated_at = dt_util.utcnow()
        playback = Playback(
            rating_key=rating_key,
            playing=state.state == "playing",
            position=float(position),
            updated_at=updated_at,
            user=attributes.get("username"),
            player_name=attributes.get("friendly_name") or attributes.get("app_name"),
        )

        previous = self._playbacks.get(entity_id)
        if previous is not None and previous.rating_key == rating_key:
            if previous.playing or playback.playing:
                playback.checked_position = previous.checked_position
            else:
                # Scrubbing while paused only moves the baseline.
                playback.checked_position = playback.position
        elif seed:
            # Already running when PlexEx started: report nothing it passed.
            playback.checked_position = playback.position_at(dt_util.utcnow())
        self._playbacks[entity_id] = playback

        if previous is None or previous.rating_key != rating_key:
            # Played again: Plex may have analyzed an item it had no markers for.
            media = self._markers.get(rating_key)
            if media is not None and not media.markers:
                del self._markers[rating_key]
        await self._async_load_markers(rating_key)
        self._async_check_positions(dt_util.utcnow())

    async def _async_load_markers(self, rating_key: int) -> None:
        """Fetch and cache the markers of a media item once per rating key."""
        if rating_key in self._markers:
            self._markers.move_to_end(rating_key)
            return
        now = dt_util.utcnow()
        if rating_key in self._loading or now < self._retry_at.get(rating_key, now):
            return

        self._loading.add(rating_key)
        try:
            connection = resolve_plex_connection(self.hass, self._entry.entry_id)
            markers = await self.hass.async_add_executor_job(
                get_markers,
                connection,
                rating_key,
            )
        except Exception as err:
            _LOGGER.debug(
                "Could not read markers for %s (%s)",
                rating_key,
                type(err).__name__,
            )
            # Forget the retry times that have passed, so they do not pile up.
            self._retry_at = {
                key: retry_at
                for key, retry_at in self._retry_at.items()
                if retry_at > now
            }
            self._retry_at[rating_key] = dt_util.utcnow() + MARKERS_RETRY_INTERVAL
            return
        finally:
            self._loading.discard(rating_key)

        self._markers[rating_key] = markers
        if len(self._markers) > MARKER_CACHE_SIZE:
            self._markers.popitem(last=False)

    @callback
    def async_get_current_marker(
        self, entity_id: str, kinds: Collection[str] = ()
    ) -> Marker | None:
        """Return the marker a Plex media player is inside right now.

        Only markers of the given kinds are considered; none means any kind.
        """
        playback = self._playbacks.get(entity_id)
        if playback is None:
            return None
        media = self._markers.get(playback.rating_key)
        if media is None:
            return None
        position = playback.position_at(dt_util.utcnow()) * 1000
        for marker in media.markers:
            if marker.start <= position < marker.end and (
                not kinds or marker.kind in kinds
            ):
                return marker
        return None

    @callback
    def _async_check_positions(self, now: datetime) -> None:
        listeners = self.hass.data.get(DATA_MARKER_LISTENERS, ())
        for entity_id, playback in tuple(self._playbacks.items()):
            if playback.rating_key not in self._markers:
                continue
            checked = playback.checked_position
            position = playback.checked_position = playback.position_at(now)
            media = self._markers[playback.rating_key]
            if media is None:
                continue
            for marker in media.markers:
                event = (entity_id, playback, media, marker, position)
                for phase in (MARKER_STARTED, MARKER_ENDED):
                    if _crossed(marker, phase, 0, checked, position):
                        self.hass.bus.async_fire(
                            f"{EVENT_PREFIX}{marker.kind}_{phase}",
                            self._event_data(*event),
                        )
                # Automation triggers: the same crossing, moved by their offset.
                for listener in tuple(listeners):
                    if listener.kind == marker.kind and _crossed(
                        marker, listener.phase, listener.offset, checked, position
                    ):
                        listener.notify(self._event_data(*event))

    def _event_data(
        self,
        entity_id: str,
        playback: Playback,
        media: MediaMarkers,
        marker: Marker,
        position: float,
    ) -> dict[str, Any]:
        """Describe a marker of the media a player is playing."""
        return {
            "server": self._entry.entry_id,
            "rating_key": playback.rating_key,
            "media_type": media.media_type,
            "title": media.title,
            "show_title": media.show_title,
            "season": media.season,
            "episode": media.episode,
            "marker_type": marker.type,
            "final": marker.final,
            "view_offset": round(position * 1000),
            "marker_start": marker.start,
            "marker_end": marker.end,
            "user": playback.user,
            "player_name": playback.player_name,
            "player_id": entity_id,
        }
