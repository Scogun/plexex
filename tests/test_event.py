"""Tests for the server-wide and the per-player playback event entities."""
from types import SimpleNamespace
from unittest.mock import Mock

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.plexex import event as event_platform
from custom_components.plexex.const import DOMAIN, EVENT_PREFIX, WEBHOOK_EVENT_TYPES

from tests.common import add_plex_player, async_setup_plexex


def _event_entity_id(hass, plexex_entry, player=None):
    """Return the entity ID of the server-wide or of a player's event entity."""
    unique_id = (
        f"{plexex_entry.entry_id}_playback_event"
        if player is None
        else f"{plexex_entry.entry_id}_{player.unique_id}_playback_event"
    )
    return er.async_get(hass).async_get_entity_id("event", DOMAIN, unique_id)


async def _fire(hass, plexex_entry, event_type, player_id):
    """Fire a marker event the way the playback monitor does."""
    hass.bus.async_fire(
        f"{EVENT_PREFIX}{event_type}",
        {"server": plexex_entry.entry_id, "title": "Pilot", "player_id": player_id},
    )
    await hass.async_block_till_done()


async def test_server_entity_reports_events_of_every_player(
    hass, plex_entry, fake_plex
):
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    entity_id = _event_entity_id(hass, plexex_entry)
    state = hass.states.get(entity_id)
    assert state.state == "unknown"
    assert state.attributes["friendly_name"] == (
        "PlexEx (Test Plex Server) Playback event"
    )

    await _fire(hass, plexex_entry, "intro_started", "media_player.anything")

    state = hass.states.get(entity_id)
    assert state.attributes["event_type"] == "intro_started"
    assert state.attributes["title"] == "Pilot"
    assert state.attributes["player_id"] == "media_player.anything"
    # The server is the entity itself, so it is not repeated in the event.
    assert "server" not in state.attributes


async def test_server_entity_reports_playback_start_and_stop(
    hass, plex_entry, fake_plex
):
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    entity_id = _event_entity_id(hass, plexex_entry)

    for event_type in ("playback_started", "playback_stopped"):
        await _fire(hass, plexex_entry, event_type, "media_player.anything")
        assert hass.states.get(entity_id).attributes["event_type"] == event_type


async def test_events_of_another_server_are_ignored(hass, plex_entry, fake_plex):
    player = add_plex_player(hass, plex_entry, "living_room")
    plexex_entry = await async_setup_plexex(hass, plex_entry)

    hass.bus.async_fire(
        f"{EVENT_PREFIX}intro_started",
        {"server": "another-plexex-entry", "player_id": player.entity_id},
    )
    await hass.async_block_till_done()

    assert hass.states.get(_event_entity_id(hass, plexex_entry)).state == "unknown"
    # Not even when the other server names a player of this one.
    player_entity_id = _event_entity_id(hass, plexex_entry, player)
    assert hass.states.get(player_entity_id).state == "unknown"


async def test_player_entity_joins_the_device_of_its_player(
    hass, plex_entry, fake_plex
):
    player = add_plex_player(hass, plex_entry, "living_room")
    other_player = add_plex_player(hass, plex_entry, "bedroom")
    plexex_entry = await async_setup_plexex(hass, plex_entry)

    entity_id = _event_entity_id(hass, plexex_entry, player)
    other_entity_id = _event_entity_id(hass, plexex_entry, other_player)
    assert er.async_get(hass).async_get(entity_id).device_id == player.device_id
    # Named after the device of the player.
    assert hass.states.get(entity_id).attributes["friendly_name"] == (
        "Living_Room Playback event"
    )

    await _fire(hass, plexex_entry, "credits_started", player.entity_id)

    assert hass.states.get(entity_id).attributes["event_type"] == "credits_started"
    # Each player entity only reports its own player.
    assert hass.states.get(other_entity_id).state == "unknown"


async def test_player_entity_ignores_event_without_a_known_player(
    hass, plex_entry, fake_plex
):
    player = add_plex_player(hass, plex_entry)
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    entity_id = _event_entity_id(hass, plexex_entry, player)

    await _fire(hass, plexex_entry, "intro_started", None)
    await _fire(hass, plexex_entry, "intro_started", "media_player.not_registered")

    assert hass.states.get(entity_id).state == "unknown"


async def test_transient_players_are_named_on_the_server_device(
    hass, plex_entry, fake_plex
):
    """Plex Web players share one service device, which cannot tell them apart."""
    chrome = add_plex_player(hass, plex_entry, "chrome", service_device=True)
    firefox = add_plex_player(hass, plex_entry, "firefox", service_device=True)
    plexex_entry = await async_setup_plexex(hass, plex_entry)

    server_device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, plexex_entry.entry_id), plexex_entry.entry_id
    )
    registry = er.async_get(hass)
    for player, name in ((chrome, "Chrome"), (firefox, "Firefox")):
        entity = registry.async_get(_event_entity_id(hass, plexex_entry, player))
        assert entity.device_id == server_device.id
        assert entity.original_name == f"{name} playback event"
        assert hass.states.get(entity.entity_id).attributes["friendly_name"] == (
            f"PlexEx (Test Plex Server) {name} playback event"
        )


async def test_player_entity_is_created_and_removed_with_its_player(
    hass, plex_entry, fake_plex
):
    plexex_entry = await async_setup_plexex(hass, plex_entry)

    player = add_plex_player(hass, plex_entry)
    await hass.async_block_till_done()

    entity_id = _event_entity_id(hass, plexex_entry, player)
    assert entity_id is not None
    assert hass.states.get(entity_id) is not None

    er.async_get(hass).async_remove(player.entity_id)
    await hass.async_block_till_done()

    assert _event_entity_id(hass, plexex_entry, player) is None
    assert hass.states.get(entity_id) is None
    # The server-wide entity stays.
    assert _event_entity_id(hass, plexex_entry) is not None


async def test_entities_are_unavailable_while_the_plex_entry_is_not_loaded(
    hass, plex_entry, fake_plex
):
    """No playback event can arrive without the official Plex integration."""
    player = add_plex_player(hass, plex_entry, "living_room")
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    server_entity_id = _event_entity_id(hass, plexex_entry)
    player_entity_id = _event_entity_id(hass, plexex_entry, player)
    await _fire(hass, plexex_entry, "intro_started", player.entity_id)
    last_event = hass.states.get(server_entity_id).state
    assert hass.states.get(player_entity_id).state == last_event

    assert await hass.config_entries.async_unload(plex_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(server_entity_id).state == "unavailable"
    assert hass.states.get(player_entity_id).state == "unavailable"

    assert await hass.config_entries.async_setup(plex_entry.entry_id)
    await hass.async_block_till_done()

    # Back, and still showing the last event.
    assert hass.states.get(server_entity_id).state == last_event
    assert hass.states.get(player_entity_id).state == last_event


async def test_entities_are_unavailable_once_the_plex_entry_is_removed(
    hass, plex_entry, fake_plex
):
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    entity_id = _event_entity_id(hass, plexex_entry)

    assert await hass.config_entries.async_remove(plex_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(entity_id).state == "unavailable"


async def test_server_entity_is_unavailable_without_a_plex_entry(hass):
    """Setup tests the connection first, so it takes a race to get here."""
    plexex_entry = MockConfigEntry(domain=DOMAIN, unique_id="removed-plex-id")
    plexex_entry.add_to_hass(hass)
    plexex_entry.runtime_data = SimpleNamespace(coordinator=Mock())
    added = []

    await event_platform.async_setup_entry(hass, plexex_entry, added.extend)

    [entity, _webhook_entity] = added
    entity.hass = hass
    assert not entity.available


async def test_player_entity_follows_a_renamed_player(hass, plex_entry, fake_plex):
    player = add_plex_player(hass, plex_entry, "living_room")
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    entity_id = _event_entity_id(hass, plexex_entry, player)

    er.async_get(hass).async_update_entity(
        player.entity_id, new_entity_id="media_player.cinema"
    )
    await hass.async_block_till_done()
    await _fire(hass, plexex_entry, "intro_ended", "media_player.cinema")

    assert _event_entity_id(hass, plexex_entry, player) == entity_id
    assert hass.states.get(entity_id).attributes["event_type"] == "intro_ended"


async def test_player_entities_are_not_added_twice(hass, plex_entry, fake_plex):
    player = add_plex_player(hass, plex_entry, "living_room")
    plexex_entry = await async_setup_plexex(hass, plex_entry)

    add_plex_player(hass, plex_entry, "bedroom")
    await hass.async_block_till_done()

    events = [
        entity
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), plexex_entry.entry_id
        )
        if entity.domain == "event"
    ]
    # Two for the server and one for each of the two players.
    assert len(events) == 4
    assert _event_entity_id(hass, plexex_entry, player) is not None


def _webhook_entity_id(hass, plexex_entry):
    """Return the entity ID of the webhook event entity."""
    return er.async_get(hass).async_get_entity_id(
        "event", DOMAIN, f"{plexex_entry.entry_id}_webhook_event"
    )


async def test_webhook_entity_reports_the_webhooks_of_its_server(
    hass, plex_entry, fake_plex
):
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    entity_id = _webhook_entity_id(hass, plexex_entry)
    state = hass.states.get(entity_id)
    assert state.state == "unknown"
    assert state.attributes["friendly_name"] == (
        "PlexEx (Test Plex Server) Webhook event"
    )
    assert state.attributes["event_types"] == list(WEBHOOK_EVENT_TYPES)

    for server in ("another-plexex-entry", plexex_entry.entry_id):
        hass.bus.async_fire(
            f"{EVENT_PREFIX}library_item_added", {"server": server, "title": server}
        )
    await hass.async_block_till_done()

    state = hass.states.get(entity_id)
    assert state.attributes["event_type"] == "library_item_added"
    assert state.attributes["title"] == plexex_entry.entry_id
    assert "server" not in state.attributes


async def test_webhook_and_playback_entities_keep_to_their_own_events(
    hass, plex_entry, fake_plex
):
    plexex_entry = await async_setup_plexex(hass, plex_entry)

    await _fire(hass, plexex_entry, "media_watched", "media_player.anything")
    await _fire(hass, plexex_entry, "intro_started", "media_player.anything")

    webhook = hass.states.get(_webhook_entity_id(hass, plexex_entry))
    playback = hass.states.get(_event_entity_id(hass, plexex_entry))
    assert webhook.attributes["event_type"] == "media_watched"
    assert playback.attributes["event_type"] == "intro_started"


async def test_webhook_entity_stays_when_a_player_is_removed(
    hass, plex_entry, fake_plex
):
    player = add_plex_player(hass, plex_entry, "living_room")
    plexex_entry = await async_setup_plexex(hass, plex_entry)

    er.async_get(hass).async_remove(player.entity_id)
    await hass.async_block_till_done()

    assert _event_entity_id(hass, plexex_entry, player) is None
    assert _webhook_entity_id(hass, plexex_entry) is not None
