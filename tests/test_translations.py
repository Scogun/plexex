"""Tests that the translations and icons cover what the entities show."""
import json
from pathlib import Path

from homeassistant.helpers import entity_registry as er

from custom_components.plexex.const import DOMAIN, PLAYBACK_EVENT_TYPES

from tests.common import add_plex_player, async_setup_plexex

INTEGRATION = Path(__file__).parent.parent / "custom_components" / DOMAIN
TRANSLATIONS = json.loads((INTEGRATION / "translations" / "en.json").read_text())[
    "entity"
]
ICONS = json.loads((INTEGRATION / "icons.json").read_text())["entity"]


async def test_every_entity_is_named_and_given_an_icon_by_its_translation_key(
    hass, plex_entry, fake_plex
):
    add_plex_player(hass, plex_entry, "living_room")
    add_plex_player(hass, plex_entry, "chrome", service_device=True)
    plexex_entry = await async_setup_plexex(hass, plex_entry)

    entities = er.async_entries_for_config_entry(
        er.async_get(hass), plexex_entry.entry_id
    )

    # The sensor, the server-wide event entity and one for each player.
    assert len(entities) == 4
    for entity in entities:
        assert "name" in TRANSLATIONS[entity.domain][entity.translation_key]
        assert "default" in ICONS[entity.domain][entity.translation_key]
        # No icon set in code, which would win over the one in icons.json.
        assert entity.original_icon is None
        assert "icon" not in hass.states.get(entity.entity_id).attributes


async def test_every_attribute_of_the_plex_pass_sensor_is_named(
    hass, plex_entry, fake_plex
):
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    entity_id = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{plexex_entry.entry_id}_plex_pass"
    )

    named = TRANSLATIONS["binary_sensor"]["plex_pass"]["state_attributes"]

    # All but the name, which Home Assistant adds itself.
    own_attributes = set(hass.states.get(entity_id).attributes) - {"friendly_name"}
    assert own_attributes == set(named)


def test_every_event_type_is_named_for_both_kinds_of_event_entity():
    """A translation file cannot share texts, so the two lists are copies."""
    server = TRANSLATIONS["event"]["playback_event"]["state_attributes"]
    player = TRANSLATIONS["event"]["player_playback_event"]["state_attributes"]

    assert set(server["event_type"]["state"]) == set(PLAYBACK_EVENT_TYPES)
    assert player == server
