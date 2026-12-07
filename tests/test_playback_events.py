"""Tests for the events of a player starting or stopping a movie or an episode."""
from dataclasses import asdict
from datetime import timedelta
import logging

import pytest
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.plexex.plex_client import CannotConnect

from tests.common import (
    DETAILS,
    add_plex_player,
    async_set_playback,
    async_setup_plexex,
    media_markers,
)

STARTED = "plexex_playback_started"
STOPPED = "plexex_playback_stopped"


@pytest.fixture
def player(hass, plex_entry, fake_plex):
    """Add one Plex player and two episodes the faked Plex server knows."""
    fake_plex.markers[123] = media_markers(123)
    fake_plex.markers[456] = media_markers(456, markers=())
    return add_plex_player(hass, plex_entry, "living_room")


async def test_start_reports_the_media_and_its_details(
    hass, freezer, plex_entry, player
):
    entry = await async_setup_plexex(hass, plex_entry)
    started = async_capture_events(hass, STARTED)

    await async_set_playback(hass, player.entity_id, 2)

    assert [event.data for event in started] == [
        {
            "server": entry.entry_id,
            "rating_key": 123,
            "media_type": "episode",
            "title": "Pilot",
            "show_title": "Example Show",
            "season": 1,
            "episode": 1,
            "view_offset": 2000,
            "user": "alice",
            "player_name": "Living Room",
            "player_id": player.entity_id,
            **asdict(DETAILS),
        }
    ]

    # Position updates, pausing and resuming are the same playback.
    await async_set_playback(hass, player.entity_id, 30)
    await async_set_playback(hass, player.entity_id, 31, state="paused")
    await async_set_playback(hass, player.entity_id, 31)
    assert len(started) == 1


@pytest.mark.parametrize("state", ["idle", "unavailable", "off"])
async def test_stop_is_reported_however_the_player_leaves_playback(
    hass, freezer, plex_entry, player, state
):
    await async_setup_plexex(hass, plex_entry)
    stopped = async_capture_events(hass, STOPPED)
    await async_set_playback(hass, player.entity_id, 100)
    assert not stopped

    hass.states.async_set(player.entity_id, state)
    await hass.async_block_till_done()

    assert len(stopped) == 1
    assert stopped[0].data["title"] == "Pilot"
    assert stopped[0].data["view_offset"] == 100_000
    assert stopped[0].data["duration"] == DETAILS.duration

    # Staying idle is not another stop.
    hass.states.async_set(player.entity_id, state, {"again": True})
    await hass.async_block_till_done()
    assert len(stopped) == 1


async def test_next_item_stops_the_previous_one_first(hass, plex_entry, player):
    await async_setup_plexex(hass, plex_entry)
    events = []
    for event_type in (STARTED, STOPPED):
        hass.bus.async_listen(
            event_type,
            lambda event: events.append((event.event_type, event.data["rating_key"])),
        )

    await async_set_playback(hass, player.entity_id, 0)
    await async_set_playback(hass, player.entity_id, 0, rating_key=456)

    assert events == [(STARTED, 123), (STOPPED, 123), (STARTED, 456)]


async def test_playback_running_at_startup_reports_only_its_stop(
    hass, plex_entry, player
):
    await async_set_playback(hass, player.entity_id, 500)
    started = async_capture_events(hass, STARTED)
    stopped = async_capture_events(hass, STOPPED)

    await async_setup_plexex(hass, plex_entry)
    await async_set_playback(hass, player.entity_id, 510)
    assert not started

    hass.states.async_set(player.entity_id, "idle")
    await hass.async_block_till_done()

    assert [event.data["title"] for event in stopped] == ["Pilot"]


async def test_other_media_reports_nothing(hass, plex_entry, player):
    """A music track has no metadata here, like any item that is not a video."""
    await async_setup_plexex(hass, plex_entry)
    started = async_capture_events(hass, STARTED)
    stopped = async_capture_events(hass, STOPPED)

    await async_set_playback(hass, player.entity_id, 0, rating_key=999)
    hass.states.async_set(player.entity_id, "idle")
    await hass.async_block_till_done()

    assert not started
    assert not stopped


async def test_start_waits_until_plex_can_be_read(
    hass, freezer, plex_entry, fake_plex, player
):
    await async_setup_plexex(hass, plex_entry)
    started = async_capture_events(hass, STARTED)
    fake_plex.error = CannotConnect("Plex is down")

    await async_set_playback(hass, player.entity_id, 0)
    assert not started

    fake_plex.error = None
    freezer.tick(timedelta(seconds=61))
    await async_set_playback(hass, player.entity_id, 61)

    assert len(started) == 1
    assert started[0].data["view_offset"] == 61_000


async def test_plex_not_answering_is_logged_once_and_so_is_its_return(
    hass, freezer, plex_entry, fake_plex, player, caplog
):
    caplog.set_level(logging.INFO, logger="custom_components.plexex")
    await async_setup_plexex(hass, plex_entry)

    fake_plex.error = CannotConnect("secret-token in the message")
    for position in (0, 61, 122):
        await async_set_playback(hass, player.entity_id, position)
        freezer.tick(timedelta(seconds=61))

    assert caplog.text.count("Markers cannot be read from") == 1
    # The reason is logged in PlexEx's own words, never as the error text.
    assert "PlexEx (Test Plex Server): the Plex server could not be" in caplog.text
    assert "secret-token" not in caplog.text
    assert "Markers can be read from" not in caplog.text

    fake_plex.error = None
    await async_set_playback(hass, player.entity_id, 183)
    await async_set_playback(hass, player.entity_id, 0, rating_key=456)

    assert caplog.text.count("Markers cannot be read from") == 1
    assert caplog.text.count("Markers can be read from") == 1


async def test_stop_keeps_its_metadata_when_the_cache_let_go(
    hass, plex_entry, player
):
    entry = await async_setup_plexex(hass, plex_entry)
    stopped = async_capture_events(hass, STOPPED)
    await async_set_playback(hass, player.entity_id, 0)

    entry.runtime_data.monitor._markers.clear()
    hass.states.async_set(player.entity_id, "idle")
    await hass.async_block_till_done()

    assert [event.data["title"] for event in stopped] == ["Pilot"]
