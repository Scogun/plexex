"""Tests for the diagnostics of a PlexEx config entry."""
import json

from homeassistant.components.diagnostics import REDACTED
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers.json import ExtendedJSONEncoder
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)

from custom_components.plexex.const import DOMAIN
from custom_components.plexex.diagnostics import async_get_config_entry_diagnostics
from custom_components.plexex.plex_client import CannotConnect

from tests.common import (
    add_plex_player,
    async_set_playback,
    async_setup_plexex,
    media_markers,
)

# What the fixtures put into Plex that must not leave Home Assistant.
SECRETS = (
    "test-token",
    "localhost",
    "test_plex_unique_id",
    "Test Plex Server",
    "alice",
    "Pilot",
    "Example Show",
    "/media/tv",
)


def _as_downloaded(diagnostics: dict) -> str:
    """Return the diagnostics as the text of the file a user downloads."""
    return json.dumps(diagnostics, cls=ExtendedJSONEncoder)


async def test_diagnostics_describe_the_server_and_what_is_playing(
    hass, plex_entry, fake_plex
):
    fake_plex.markers[123] = media_markers(123)
    player = add_plex_player(hass, plex_entry, "living_room")
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    await async_set_playback(hass, player.entity_id, 20)
    # Music has no markers, and is cached as such.
    await async_set_playback(hass, player.entity_id, 5, rating_key=999)

    diagnostics = await async_get_config_entry_diagnostics(hass, plexex_entry)

    assert diagnostics["state"] == "loaded"
    assert diagnostics["entry"]["domain"] == DOMAIN
    assert diagnostics["plex_entry"] == {
        "state": "loaded",
        "source": "user",
        "url": REDACTED,
        "https": False,
        "token": REDACTED,
        "verify_ssl": True,
    }
    assert diagnostics["plex_pass"] == {
        "last_update_success": True,
        "username": REDACTED,
        "plex_pass_active": True,
        "subscription_plan": "lifetime",
        "subscription_features": ("pass", "sync"),
    }

    playback = diagnostics["playback"]
    assert playback["plex_available"] is True
    assert playback["players"][player.entity_id]["rating_key"] == 999
    assert playback["players"][player.entity_id]["user"] == REDACTED
    episode = playback["cached_items"]["123"]
    assert episode["media_type"] == "episode"
    assert episode["title"] == REDACTED
    assert episode["show_title"] == REDACTED
    assert episode["details"]["file"] == REDACTED
    assert episode["markers"][0]["type"] == "intro"
    assert playback["cached_items"]["999"] is None
    assert playback["retry_at"] == {}

    downloaded = _as_downloaded(diagnostics)
    for secret in SECRETS:
        assert secret not in downloaded


async def test_diagnostics_show_the_items_plex_could_not_be_asked_for(
    hass, plex_entry, fake_plex
):
    player = add_plex_player(hass, plex_entry, "living_room")
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    fake_plex.error = CannotConnect("Plex is down")
    await async_set_playback(hass, player.entity_id, 20)

    playback = (await async_get_config_entry_diagnostics(hass, plexex_entry))[
        "playback"
    ]

    assert playback["plex_available"] is False
    assert list(playback["retry_at"]) == ["123"]
    assert playback["cached_items"] == {}
    _as_downloaded(playback)


async def test_diagnostics_work_while_the_setup_is_retried(
    hass, plex_entry, fake_plex
):
    """This is when they are needed most, and nothing is running yet."""
    fake_plex.error = CannotConnect("Plex is down")
    plexex_entry = MockConfigEntry(domain=DOMAIN, unique_id=plex_entry.unique_id)
    plexex_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(plexex_entry.entry_id)
    assert plexex_entry.state is ConfigEntryState.SETUP_RETRY

    diagnostics = await async_get_config_entry_diagnostics(hass, plexex_entry)

    assert diagnostics["state"] == "setup_retry"
    assert diagnostics["plex_entry"]["state"] == "loaded"
    assert "plex_pass" not in diagnostics
    assert "playback" not in diagnostics
    downloaded = _as_downloaded(diagnostics)
    for secret in SECRETS:
        assert secret not in downloaded


async def test_diagnostics_show_a_server_missing_from_the_plex_integration(hass):
    plexex_entry = MockConfigEntry(domain=DOMAIN, unique_id="removed-plex-server")
    plexex_entry.add_to_hass(hass)

    diagnostics = await async_get_config_entry_diagnostics(hass, plexex_entry)

    assert diagnostics["plex_entry"] is None


async def test_diagnostics_can_be_downloaded_from_home_assistant(
    hass, hass_client, plex_entry, fake_plex
):
    """Home Assistant finds the diagnostics and can write them to a file."""
    fake_plex.markers[123] = media_markers(123)
    player = add_plex_player(hass, plex_entry, "living_room")
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    await async_set_playback(hass, player.entity_id, 20)

    diagnostics = await get_diagnostics_for_config_entry(
        hass, hass_client, plexex_entry
    )

    assert diagnostics["plex_entry"]["token"] == REDACTED
    assert diagnostics["playback"]["cached_items"]["123"]["title"] == REDACTED
    assert diagnostics["playback"]["players"][player.entity_id]["playing"] is True
