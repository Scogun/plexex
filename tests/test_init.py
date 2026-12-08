from datetime import timedelta
import threading
from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_IGNORE, SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.plexex.const import DOMAIN, PLEX_DOMAIN
from custom_components.plexex.coordinator import PlexCapabilitiesCoordinator
from custom_components.plexex.playback import PlexPlaybackMonitor
from custom_components.plexex.plex_client import CannotConnect

from tests.common import (
    add_plex_player,
    async_play_for,
    async_set_playback,
    async_setup_plexex,
    media_markers,
)

async def test_init_hass(hass: HomeAssistant):
    assert hass.states.async_all() == []


async def test_setup_and_unload_entry(hass, plex_entry, fake_plex):
    plexex_entry = await async_setup_plexex(hass, plex_entry)

    assert plexex_entry.state is ConfigEntryState.LOADED
    assert isinstance(plexex_entry.runtime_data.monitor, PlexPlaybackMonitor)
    assert isinstance(
        plexex_entry.runtime_data.coordinator, PlexCapabilitiesCoordinator
    )
    assert hass.services.has_service(DOMAIN, "search")
    assert hass.services.has_service(DOMAIN, "skip_marker")

    assert await hass.config_entries.async_unload(plexex_entry.entry_id)
    await hass.async_block_till_done()

    assert plexex_entry.state is ConfigEntryState.NOT_LOADED


async def test_setup_is_retried_while_the_plex_entry_is_missing(hass, fake_plex):
    """The server may be added back to the official Plex integration later."""
    plexex_entry = MockConfigEntry(domain=DOMAIN, unique_id="removed-plex-server")
    plexex_entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(plexex_entry.entry_id)
    await hass.async_block_till_done()

    assert plexex_entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_is_retried_while_the_plex_entry_has_no_address(
    hass, plex_entry, fake_plex
):
    hass.config_entries.async_update_entry(
        plex_entry, data={"server": "Test Plex Server", "server_config": {}}
    )
    plexex_entry = MockConfigEntry(domain=DOMAIN, unique_id=plex_entry.unique_id)
    plexex_entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(plexex_entry.entry_id)
    await hass.async_block_till_done()

    assert plexex_entry.state is ConfigEntryState.SETUP_RETRY
    assert plexex_entry.reason == (
        "The official Plex integration has no address stored for this Plex server"
    )


async def test_setup_is_retried_until_plex_can_be_reached(
    hass, freezer, plex_entry, fake_plex
):
    """PlexEx is not set up against a Plex server it cannot talk to."""
    fake_plex.error = CannotConnect("Plex is down")
    plexex_entry = MockConfigEntry(domain=DOMAIN, unique_id=plex_entry.unique_id)
    plexex_entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(plexex_entry.entry_id)
    await hass.async_block_till_done()

    assert plexex_entry.state is ConfigEntryState.SETUP_RETRY
    assert plexex_entry.reason == (
        "The Plex server could not be reached or answered with an error"
    )
    assert not hass.states.async_entity_ids("binary_sensor")
    assert not hass.states.async_entity_ids("event")

    fake_plex.error = None
    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass)
    # The retry runs in the background.
    await hass.async_block_till_done(wait_background_tasks=True)

    assert plexex_entry.state is ConfigEntryState.LOADED
    assert isinstance(plexex_entry.runtime_data.monitor, PlexPlaybackMonitor)
    assert len(hass.states.async_entity_ids("binary_sensor")) == 1


async def test_playback_is_monitored_until_the_entry_is_unloaded(
    hass, freezer, plex_entry, fake_plex
):
    fake_plex.markers[123] = media_markers(123)
    player = add_plex_player(hass, plex_entry)
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    started = async_capture_events(hass, "plexex_intro_started")

    # The intro runs from 0:10 to 0:40.
    await async_set_playback(hass, player.entity_id, 8)
    await async_play_for(hass, freezer, 3)

    assert len(started) == 1
    assert started[0].data["server"] == plexex_entry.entry_id
    assert started[0].data["player_id"] == player.entity_id
    assert started[0].data["view_offset"] == 11000

    assert await hass.config_entries.async_unload(plexex_entry.entry_id)
    await async_set_playback(hass, player.entity_id, 8, rating_key=456)
    fake_plex.markers[456] = media_markers(456)
    await async_play_for(hass, freezer, 3)

    assert len(started) == 1


async def test_unloading_stops_reading_the_players_active_at_startup(
    hass, plex_entry, fake_plex
):
    """Nothing PlexEx started is still at work once its entry is unloaded."""
    plex_answers = threading.Event()

    def get_markers(connection, rating_key):
        plex_answers.wait(timeout=5)
        return media_markers(rating_key)

    player = add_plex_player(hass, plex_entry)
    await async_set_playback(hass, player.entity_id, 20)
    plexex_entry = MockConfigEntry(domain=DOMAIN, unique_id=plex_entry.unique_id)
    plexex_entry.add_to_hass(hass)

    with patch("custom_components.plexex.playback.get_markers", get_markers):
        assert await hass.config_entries.async_setup(plexex_entry.entry_id)
        monitor = plexex_entry.runtime_data.monitor
        # Unloaded while Plex is still being asked for the markers.
        assert await hass.config_entries.async_unload(plexex_entry.entry_id)
        plex_answers.set()
        await hass.async_block_till_done(wait_background_tasks=True)

    assert plexex_entry.state is ConfigEntryState.NOT_LOADED
    assert not monitor._markers


async def test_playback_running_at_startup_is_not_reported(
    hass, freezer, plex_entry, fake_plex
):
    """PlexEx starts from where a player already is, even inside a marker."""
    fake_plex.markers[123] = media_markers(123)
    player = add_plex_player(hass, plex_entry)
    await async_set_playback(hass, player.entity_id, 20)
    started = async_capture_events(hass, "plexex_intro_started")
    ended = async_capture_events(hass, "plexex_intro_ended")

    await async_setup_plexex(hass, plex_entry)
    await async_play_for(hass, freezer, 5)
    assert not started
    assert not ended

    # Leaving the intro it started inside is still an end.
    await async_play_for(hass, freezer, 20)
    assert not started
    assert len(ended) == 1


def _plex_entry_like(plex_entry, **changes):
    """Return a new entry of the official Plex integration for the same server."""
    return MockConfigEntry(
        **{
            "domain": PLEX_DOMAIN,
            "unique_id": plex_entry.unique_id,
            "title": plex_entry.title,
            "data": dict(plex_entry.data),
            **changes,
        }
    )


async def test_server_added_to_the_plex_integration_again_is_followed(
    hass, freezer, plex_entry, fake_plex
):
    """The server returns as a new entry, with new media players."""
    fake_plex.markers[123] = media_markers(123)
    old_player = add_plex_player(hass, plex_entry)
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    old_monitor = plexex_entry.runtime_data.monitor
    issue_id = f"plex_server_missing_{plexex_entry.entry_id}"

    assert await hass.config_entries.async_remove(plex_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    # Reported at once, not at the next hourly poll.
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None
    assert er.async_get(hass).async_get(old_player.entity_id) is None

    new_plex_entry = _plex_entry_like(plex_entry)
    await hass.config_entries.async_add(new_plex_entry)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert plexex_entry.state is ConfigEntryState.LOADED
    assert plexex_entry.runtime_data.monitor is not old_monitor
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None

    player = add_plex_player(hass, new_plex_entry)
    await hass.async_block_till_done()
    started = async_capture_events(hass, "plexex_intro_started")
    # The intro runs from 0:10 to 0:40.
    await async_set_playback(hass, player.entity_id, 8)
    await async_play_for(hass, freezer, 3)

    assert len(started) == 1
    assert started[0].data["player_id"] == player.entity_id
    # The new player has its event entity, and it shows the event.
    event_entity_id = er.async_get(hass).async_get_entity_id(
        "event", DOMAIN, f"{plexex_entry.entry_id}_{player.unique_id}_playback_event"
    )
    assert hass.states.get(event_entity_id).attributes["event_type"] == (
        "intro_started"
    )


@pytest.mark.parametrize(
    "changes",
    [
        # Another server.
        {"unique_id": "second-plex-id", "source": SOURCE_USER},
        # The same server, but ignored in the official Plex integration.
        {"source": SOURCE_IGNORE},
    ],
)
async def test_other_plex_entries_being_added_do_not_restart_plexex(
    hass, plex_entry, fake_plex, changes
):
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    monitor = plexex_entry.runtime_data.monitor
    if changes["source"] == SOURCE_IGNORE:
        # A server can only be ignored once it is gone.
        assert await hass.config_entries.async_remove(plex_entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)

    await hass.config_entries.async_add(_plex_entry_like(plex_entry, **changes))
    await hass.async_block_till_done(wait_background_tasks=True)

    assert plexex_entry.state is ConfigEntryState.LOADED
    assert plexex_entry.runtime_data.monitor is monitor
