"""Helpers for tests that run PlexEx inside Home Assistant.

They stand in for what the official Plex integration leaves behind: its config
entry (the ``plex_entry`` fixture), its media players and their states.
"""
from __future__ import annotations

import json
from pathlib import Path
from string import Formatter

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.plexex.const import DOMAIN, PLEX_DOMAIN
from custom_components.plexex.models import (
    AudioChannels,
    Marker,
    MediaDetails,
    MediaMarkers,
    PlexCapabilities,
)

EXCEPTIONS = json.loads(
    (
        Path(__file__).parent.parent
        / "custom_components"
        / DOMAIN
        / "translations"
        / "en.json"
    ).read_text()
)["exceptions"]


def assert_error(error: Exception, key: str, **placeholders: str) -> None:
    """Check which message of the translations an error shows, and with what."""
    assert error.translation_domain == DOMAIN
    assert error.translation_key == key
    assert (error.translation_placeholders or {}) == placeholders
    # The message needs exactly the values the error brings.
    fields = {field for _, field, _, _ in Formatter().parse(EXCEPTIONS[key]["message"])}
    assert fields - {None} == set(placeholders)


INTRO = Marker("intro", False, 10_000, 40_000)
DETAILS = MediaDetails(
    duration=2_700_000,
    edition=None,
    file="/media/tv/Example Show/S01E01.mkv",
    aspect_ratio=1.78,
    audio_channels=AudioChannels.SURROUND_5_1,
)


class FakePlex:
    """What the faked Plex server answers; see the ``fake_plex`` fixture."""

    def __init__(self) -> None:
        self.capabilities = PlexCapabilities(
            username="alice",
            plex_pass_active=True,
            subscription_plan="lifetime",
            subscription_features=("pass", "sync"),
        )
        # Markers by rating key. An unknown key has none, like a music track.
        self.markers: dict[int, MediaMarkers | None] = {}
        # The webhook addresses of the Plex account.
        self.webhooks: list[str] = []
        # Raised when the webhooks are changed, as if only plex.tv failed.
        self.webhook_error: Exception | None = None
        # Raised by every call while set, as if Plex could not be reached.
        self.error: Exception | None = None


def media_markers(
    rating_key: int = 123,
    markers: tuple[Marker, ...] = (INTRO,),
    details: MediaDetails = DETAILS,
):
    """Return an episode with the given markers."""
    return MediaMarkers(
        rating_key=rating_key,
        media_type="episode",
        title="Pilot",
        show_title="Example Show",
        season=1,
        episode=1,
        markers=markers,
        details=details,
    )


async def async_setup_plexex(
    hass: HomeAssistant, plex_entry: MockConfigEntry
) -> MockConfigEntry:
    """Add a PlexEx entry linked to the Plex entry and set it up for real."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=plex_entry.unique_id,
        title=f"PlexEx ({plex_entry.title})",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def add_plex_player(
    hass: HomeAssistant,
    plex_entry: MockConfigEntry,
    object_id: str = "living_room",
    *,
    service_device: bool = False,
) -> er.RegistryEntry:
    """Register a media player the way the official Plex integration does.

    Call this before setting the state of the player: a state without a
    registry entry would make the registry pick a different entity ID.

    Plex Web and other transient players share one service device.
    """
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=plex_entry.entry_id,
        identifiers={
            (PLEX_DOMAIN, "plex.tv-clients" if service_device else object_id)
        },
        name="Plex Client Service" if service_device else object_id.title(),
        entry_type=dr.DeviceEntryType.SERVICE if service_device else None,
    )
    return er.async_get(hass).async_get_or_create(
        "media_player",
        PLEX_DOMAIN,
        f"{plex_entry.unique_id}:{object_id}",
        config_entry=plex_entry,
        device_id=device.id,
        suggested_object_id=object_id,
        original_name=object_id.title(),
    )


async def async_set_playback(
    hass: HomeAssistant,
    entity_id: str,
    position: float,
    *,
    state: str = "playing",
    rating_key: int = 123,
) -> None:
    """Report a playback position on a Plex media player, as of now."""
    hass.states.async_set(
        entity_id,
        state,
        {
            "media_content_id": rating_key,
            "media_position": position,
            "media_position_updated_at": dt_util.utcnow(),
            "username": "alice",
            "friendly_name": "Living Room",
        },
    )
    await hass.async_block_till_done()


async def async_play_for(hass: HomeAssistant, freezer, seconds: float) -> None:
    """Let the frozen clock run, so PlexEx checks the positions again."""
    freezer.tick(seconds)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
