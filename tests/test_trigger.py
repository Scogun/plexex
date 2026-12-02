"""Tests for the automation triggers, run through real automations."""
from datetime import timedelta

import probatio
import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.plexex.const import DOMAIN
from custom_components.plexex.trigger import TRIGGERS, async_get_triggers

from tests.common import (
    add_plex_player,
    async_play_for,
    async_set_playback,
    async_setup_plexex,
    media_markers,
)

# The intro of the episode every test plays runs from 0:10 to 0:40.


@pytest.fixture
async def player(hass, plex_entry, fake_plex):
    """Set up PlexEx with one Plex player and an episode that has an intro."""
    fake_plex.markers[123] = media_markers(123)
    player = add_plex_player(hass, plex_entry, "living_room")
    await async_setup_plexex(hass, plex_entry)
    return player


async def _automation_calls(hass, trigger):
    """Return the calls of an automation that runs on the given trigger."""
    calls = async_mock_service(hass, "test", "automation")
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "triggers": trigger,
                "actions": {
                    "action": "test.automation",
                    "data": {
                        "player": "{{ trigger.entity_id }}",
                        "event": "{{ trigger.event }}",
                        "offset": "{{ trigger.offset.total_seconds() }}",
                        "title": "{{ trigger.title }}",
                        "show": "{{ trigger.show_title }}",
                        "user": "{{ trigger.user }}",
                        "marker_start": "{{ trigger.marker_start }}",
                        "view_offset": "{{ trigger.view_offset }}",
                    },
                },
            }
        },
    )
    await hass.async_block_till_done()
    return calls


async def test_every_marker_event_has_a_trigger(hass):
    assert set(await async_get_triggers(hass)) == {
        "intro_started",
        "intro_ended",
        "credits_started",
        "credits_ended",
        "commercial_started",
        "commercial_ended",
        "final_credits_started",
        "final_credits_ended",
    }


async def test_trigger_reports_the_marker_and_the_player(hass, freezer, player):
    calls = await _automation_calls(hass, {"trigger": "plexex.intro_started"})

    await async_set_playback(hass, player.entity_id, 8)
    assert not calls

    await async_play_for(hass, freezer, 3)

    assert len(calls) == 1
    assert calls[0].data == {
        "player": player.entity_id,
        "event": "intro_started",
        "offset": 0.0,
        "title": "Pilot",
        "show": "Example Show",
        "user": "alice",
        "marker_start": 10000,
        "view_offset": 11000,
    }

    # Still inside the intro: a marker is entered once.
    await async_play_for(hass, freezer, 3)
    assert len(calls) == 1


async def test_ended_trigger_fires_when_playback_passes_the_marker_end(
    hass, freezer, player
):
    calls = await _automation_calls(hass, {"trigger": "plexex.intro_ended"})

    await async_set_playback(hass, player.entity_id, 38)
    assert not calls

    await async_play_for(hass, freezer, 3)

    assert [call.data["event"] for call in calls] == ["intro_ended"]


async def test_negative_offset_fires_before_the_marker(hass, freezer, player):
    calls = await _automation_calls(
        hass,
        {"trigger": "plexex.intro_started", "options": {"offset": "-00:00:05"}},
    )

    await async_set_playback(hass, player.entity_id, 2)
    await async_play_for(hass, freezer, 2)
    assert not calls

    # 0:06 is past five seconds before the intro, which itself has not begun.
    await async_play_for(hass, freezer, 2)

    assert len(calls) == 1
    assert calls[0].data["offset"] == -5.0
    assert calls[0].data["view_offset"] == 6000
    # The marker is reported where Plex has it, not where the offset moved it.
    assert calls[0].data["marker_start"] == 10000


async def test_positive_offset_fires_after_the_marker(hass, freezer, player):
    calls = await _automation_calls(
        hass,
        {"trigger": "plexex.intro_started", "options": {"offset": {"seconds": 5}}},
    )

    await async_set_playback(hass, player.entity_id, 8)
    await async_play_for(hass, freezer, 3)
    assert not calls

    await async_play_for(hass, freezer, 5)

    assert len(calls) == 1
    assert calls[0].data["view_offset"] == 16000


@pytest.mark.parametrize("offset", ["00:05:00", "-00:05:00", {"minutes": 5}])
async def test_offset_of_up_to_five_minutes_is_valid(hass, offset):
    config = await TRIGGERS["intro_started"].async_validate_config(
        hass, {"options": {"offset": offset}}
    )

    assert abs(config["options"]["offset"]) == timedelta(minutes=5)


@pytest.mark.parametrize("offset", ["00:05:01", "-00:05:01", {"hours": 1}])
async def test_offset_over_five_minutes_is_rejected(hass, offset):
    with pytest.raises(probatio.Invalid, match="between -5 minutes and 5 minutes"):
        await TRIGGERS["intro_started"].async_validate_config(
            hass, {"options": {"offset": offset}}
        )


async def test_offset_defaults_to_the_marker_boundary(hass):
    config = await TRIGGERS["intro_started"].async_validate_config(hass, {})

    assert config == {"options": {"offset": timedelta(0)}}


async def _play_into_the_intro(hass, freezer, *players):
    """Move each player from before the intro into it."""
    for player in players:
        await async_set_playback(hass, player.entity_id, 8)
    await async_play_for(hass, freezer, 3)


async def test_trigger_without_a_target_follows_every_player(
    hass, freezer, plex_entry, player
):
    bedroom = add_plex_player(hass, plex_entry, "bedroom")
    calls = await _automation_calls(hass, {"trigger": "plexex.intro_started"})

    await _play_into_the_intro(hass, freezer, player, bedroom)

    assert {call.data["player"] for call in calls} == {
        player.entity_id,
        bedroom.entity_id,
    }


async def test_entity_target_follows_only_that_player(
    hass, freezer, plex_entry, player
):
    bedroom = add_plex_player(hass, plex_entry, "bedroom")
    calls = await _automation_calls(
        hass,
        {
            "trigger": "plexex.intro_started",
            "target": {"entity_id": bedroom.entity_id},
        },
    )

    await _play_into_the_intro(hass, freezer, player, bedroom)

    assert [call.data["player"] for call in calls] == [bedroom.entity_id]


async def test_device_target_follows_the_player_of_that_device(
    hass, freezer, plex_entry, player
):
    bedroom = add_plex_player(hass, plex_entry, "bedroom")
    calls = await _automation_calls(
        hass,
        {
            "trigger": "plexex.intro_started",
            "target": {"device_id": bedroom.device_id},
        },
    )

    await _play_into_the_intro(hass, freezer, player, bedroom)

    assert [call.data["player"] for call in calls] == [bedroom.entity_id]


async def test_playback_event_entity_target_follows_its_player(
    hass, freezer, plex_entry, player
):
    """The editor also offers the PlexEx event entity of a player as a target."""
    bedroom = add_plex_player(hass, plex_entry, "bedroom")
    await hass.async_block_till_done()
    plexex_entry = hass.config_entries.async_entries(DOMAIN)[0]
    bedroom_event = er.async_get(hass).async_get_entity_id(
        "event", DOMAIN, f"{plexex_entry.entry_id}_{bedroom.unique_id}_playback_event"
    )
    calls = await _automation_calls(
        hass,
        {"trigger": "plexex.intro_started", "target": {"entity_id": bedroom_event}},
    )

    await _play_into_the_intro(hass, freezer, player, bedroom)

    assert [call.data["player"] for call in calls] == [bedroom.entity_id]


async def test_target_that_is_not_a_plex_player_never_fires(hass, freezer, player):
    calls = await _automation_calls(
        hass,
        {
            "trigger": "plexex.intro_started",
            "target": {"entity_id": "media_player.something_else"},
        },
    )

    await _play_into_the_intro(hass, freezer, player)

    assert not calls
