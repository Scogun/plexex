"""Tests for the automation triggers, run through real automations."""
from datetime import timedelta

import json
from pathlib import Path

import probatio
import pytest
import yaml
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.plexex.const import DOMAIN, EVENT_PREFIX, WEBHOOK_EVENT_TYPES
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


async def test_every_event_has_a_trigger(hass):
    assert set(await async_get_triggers(hass)) == {
        *WEBHOOK_EVENT_TYPES,
        "playback_started",
        "playback_stopped",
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



async def _playback_automation_calls(hass, trigger):
    """Return the calls of an automation that runs on a start or stop trigger."""
    calls = async_mock_service(hass, "test", "playback")
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "triggers": trigger,
                "actions": {
                    "action": "test.playback",
                    "data": {
                        "player": "{{ trigger.entity_id }}",
                        "event": "{{ trigger.event }}",
                        "title": "{{ trigger.title }}",
                        "surround": "{{ trigger.audio_channels == '5.1' }}",
                        "aspect_ratio": "{{ trigger.aspect_ratio }}",
                        "view_offset": "{{ trigger.view_offset }}",
                    },
                },
            }
        },
    )
    await hass.async_block_till_done()
    return calls


async def test_playback_triggers_report_start_and_stop_with_details(
    hass, freezer, player
):
    calls = await _playback_automation_calls(
        hass,
        [
            {"trigger": "plexex.playback_started"},
            {"trigger": "plexex.playback_stopped"},
        ],
    )

    await async_set_playback(hass, player.entity_id, 5)
    hass.states.async_set(player.entity_id, "unavailable")
    await hass.async_block_till_done()

    assert [call.data for call in calls] == [
        {
            "player": player.entity_id,
            "event": "playback_started",
            "title": "Pilot",
            "surround": True,
            "aspect_ratio": 1.78,
            "view_offset": 5000,
        },
        {
            "player": player.entity_id,
            "event": "playback_stopped",
            "title": "Pilot",
            "surround": True,
            "aspect_ratio": 1.78,
            "view_offset": 5000,
        },
    ]


async def test_playback_trigger_follows_only_its_target(hass, plex_entry, player):
    bedroom = add_plex_player(hass, plex_entry, "bedroom")
    calls = await _playback_automation_calls(
        hass,
        {
            "trigger": "plexex.playback_started",
            "target": {"entity_id": bedroom.entity_id},
        },
    )

    await async_set_playback(hass, player.entity_id, 0)
    assert not calls

    await async_set_playback(hass, bedroom.entity_id, 0)
    assert [call.data["player"] for call in calls] == [bedroom.entity_id]


async def test_playback_trigger_fires_at_once_by_default(hass):
    config = await TRIGGERS["playback_started"].async_validate_config(hass, {})

    assert config == {"options": {"for": timedelta(0)}}


@pytest.mark.parametrize(
    "options", [{"offset": "00:00:05"}, {"for": "-00:00:05"}, {"for": "soon"}]
)
async def test_playback_trigger_rejects_an_offset_or_a_bad_duration(hass, options):
    with pytest.raises(probatio.Invalid):
        await TRIGGERS["playback_stopped"].async_validate_config(
            hass, {"options": options}
        )


async def test_started_for_fires_once_the_player_kept_playing(
    hass, freezer, player
):
    calls = await _playback_automation_calls(
        hass, {"trigger": "plexex.playback_started", "options": {"for": "00:00:10"}}
    )

    await async_set_playback(hass, player.entity_id, 0)
    await async_play_for(hass, freezer, 9)
    assert not calls

    await async_play_for(hass, freezer, 2)
    assert [call.data["event"] for call in calls] == ["playback_started"]
    # Reported with the position the playback started at.
    assert calls[0].data["view_offset"] == 0


async def test_started_for_is_cancelled_by_a_stop(hass, freezer, player):
    calls = await _playback_automation_calls(
        hass, {"trigger": "plexex.playback_started", "options": {"for": "00:00:10"}}
    )

    await async_set_playback(hass, player.entity_id, 0)
    await async_play_for(hass, freezer, 5)
    hass.states.async_set(player.entity_id, "idle")
    await hass.async_block_till_done()
    await async_play_for(hass, freezer, 30)

    assert not calls


async def test_stopped_for_ignores_a_stop_followed_by_the_next_item(
    hass, freezer, fake_plex, player
):
    fake_plex.markers[456] = media_markers(456)
    calls = await _playback_automation_calls(
        hass, {"trigger": "plexex.playback_stopped", "options": {"for": "00:00:10"}}
    )

    await async_set_playback(hass, player.entity_id, 0)
    # The next episode: a stop of the first one and a start of the second.
    await async_set_playback(hass, player.entity_id, 0, rating_key=456)
    await async_play_for(hass, freezer, 30)
    assert not calls

    hass.states.async_set(player.entity_id, "idle")
    await hass.async_block_till_done()
    await async_play_for(hass, freezer, 9)
    assert not calls

    await async_play_for(hass, freezer, 2)
    assert [call.data["event"] for call in calls] == ["playback_stopped"]


async def test_stopped_for_is_cancelled_by_resuming_the_same_item(
    hass, freezer, player
):
    calls = await _playback_automation_calls(
        hass, {"trigger": "plexex.playback_stopped", "options": {"for": "00:00:10"}}
    )

    await async_set_playback(hass, player.entity_id, 100)
    hass.states.async_set(player.entity_id, "unavailable")
    await hass.async_block_till_done()
    await async_play_for(hass, freezer, 3)
    await async_set_playback(hass, player.entity_id, 100)
    await async_play_for(hass, freezer, 30)

    assert not calls


async def test_waiting_for_one_player_does_not_delay_another(
    hass, freezer, plex_entry, player
):
    bedroom = add_plex_player(hass, plex_entry, "bedroom")
    calls = await _playback_automation_calls(
        hass, {"trigger": "plexex.playback_started", "options": {"for": "00:00:10"}}
    )

    await async_set_playback(hass, player.entity_id, 0)
    await async_play_for(hass, freezer, 6)
    await async_set_playback(hass, bedroom.entity_id, 0)
    await async_play_for(hass, freezer, 5)
    assert [call.data["player"] for call in calls] == [player.entity_id]

    await async_play_for(hass, freezer, 6)
    assert [call.data["player"] for call in calls] == [
        player.entity_id,
        bedroom.entity_id,
    ]


async def test_turning_the_automation_off_stops_waiting(hass, freezer, player):
    calls = await _playback_automation_calls(
        hass, {"trigger": "plexex.playback_started", "options": {"for": "00:00:10"}}
    )

    await async_set_playback(hass, player.entity_id, 0)
    await hass.services.async_call(
        "automation", "turn_off", {"entity_id": "all"}, blocking=True
    )
    await async_play_for(hass, freezer, 30)

    assert not calls


INTEGRATION = Path(__file__).parent.parent / "custom_components" / DOMAIN


def test_every_trigger_is_described_named_and_given_an_icon():
    described = yaml.safe_load((INTEGRATION / "triggers.yaml").read_text())
    named = json.loads((INTEGRATION / "translations" / "en.json").read_text())
    icons = json.loads((INTEGRATION / "icons.json").read_text())

    # The keys with a dot only hold what the triggers share.
    assert {key for key in described if not key.startswith(".")} == set(TRIGGERS)
    assert set(named["triggers"]) == set(TRIGGERS)
    assert set(icons["triggers"]) == set(TRIGGERS)
    for key, trigger in named["triggers"].items():
        assert set(trigger["fields"]) == set(described[key]["fields"])


async def _webhook_automation_calls(hass, trigger):
    """Return the calls of an automation that runs on a webhook trigger."""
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
                        "event": "{{ trigger.event }}",
                        "server": "{{ trigger.server }}",
                        "title": "{{ trigger.title }}",
                        "description": "{{ trigger.description }}",
                    },
                },
            }
        },
    )
    await hass.async_block_till_done()
    return calls


async def _fire_webhook_event(hass, event_type, server, title="Big Buck Bunny"):
    """Fire a webhook event the way the webhook of an entry does."""
    hass.bus.async_fire(
        f"{EVENT_PREFIX}{event_type}", {"server": server, "title": title}
    )
    await hass.async_block_till_done()


async def test_webhook_trigger_reports_the_event_and_the_server(
    hass, plex_entry, fake_plex
):
    entry = await async_setup_plexex(hass, plex_entry)
    calls = await _webhook_automation_calls(
        hass, {"trigger": "plexex.library_item_added"}
    )

    await _fire_webhook_event(hass, "library_item_added", entry.entry_id)
    # Another kind of webhook is the business of another trigger.
    await _fire_webhook_event(hass, "media_watched", entry.entry_id)

    assert [call.data for call in calls] == [
        {
            "event": "library_item_added",
            "server": entry.entry_id,
            "title": "Big Buck Bunny",
            "description": "library item added on PlexEx (Test Plex Server)",
        }
    ]


async def test_webhook_trigger_without_a_server_follows_every_server(
    hass, multiple_plex_entries, fake_plex
):
    entries = [
        await async_setup_plexex(hass, plex_entry)
        for plex_entry in multiple_plex_entries
    ]
    calls = await _webhook_automation_calls(hass, {"trigger": "plexex.media_watched"})

    for entry in entries:
        await _fire_webhook_event(hass, "media_watched", entry.entry_id)

    assert [call.data["server"] for call in calls] == [
        entry.entry_id for entry in entries
    ]


async def test_webhook_trigger_with_a_server_follows_only_that_server(
    hass, multiple_plex_entries, fake_plex
):
    first, second = [
        await async_setup_plexex(hass, plex_entry)
        for plex_entry in multiple_plex_entries
    ]
    calls = await _webhook_automation_calls(
        hass,
        {"trigger": "plexex.media_watched", "options": {"server": second.entry_id}},
    )

    for entry in (first, second):
        await _fire_webhook_event(hass, "media_watched", entry.entry_id)

    assert [call.data["server"] for call in calls] == [second.entry_id]


async def test_webhook_trigger_names_a_server_that_is_gone_by_its_id(hass):
    calls = await _webhook_automation_calls(hass, {"trigger": "plexex.media_rated"})

    await _fire_webhook_event(hass, "media_rated", "removed-entry")

    assert calls[0].data["description"] == "media rated on removed-entry"


async def test_turning_the_automation_off_stops_a_webhook_trigger(hass):
    calls = await _webhook_automation_calls(hass, {"trigger": "plexex.media_rated"})

    await hass.services.async_call(
        "automation", "turn_off", {"entity_id": "all"}, blocking=True
    )
    await _fire_webhook_event(hass, "media_rated", "any-entry")

    assert not calls


async def test_webhook_trigger_follows_every_server_by_default(hass):
    trigger = TRIGGERS["library_item_added"]

    assert await trigger.async_validate_config(hass, {}) == {"options": {}}
    assert await trigger.async_validate_config(
        hass, {"options": {"server": "an-entry"}}
    ) == {"options": {"server": "an-entry"}}


@pytest.mark.parametrize(
    "config",
    [
        {"options": {"offset": "00:00:05"}},
        {"options": {"server": ["an-entry", "another-entry"]}},
        {"target": {"entity_id": "media_player.living_room"}},
    ],
)
async def test_webhook_trigger_rejects_what_it_does_not_support(hass, config):
    with pytest.raises(probatio.Invalid):
        await TRIGGERS["library_item_added"].async_validate_config(hass, config)
