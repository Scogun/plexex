"""Tests for the Plex Pass sensor and the coordinator that feeds it."""
from dataclasses import replace

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.plexex.const import DOMAIN
from custom_components.plexex.coordinator import UPDATE_INTERVAL

from tests.common import async_setup_plexex


def _plex_pass_state(hass, plexex_entry):
    entity_id = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{plexex_entry.entry_id}_plex_pass"
    )
    return hass.states.get(entity_id)


async def _async_wait_for_hourly_refresh(hass, freezer):
    freezer.tick(UPDATE_INTERVAL)
    async_fire_time_changed(hass)
    # The coordinator refreshes in a background task, which a plain
    # async_block_till_done does not wait for.
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize(
    ("plex_pass_active", "expected"),
    [(True, "on"), (False, "off"), (None, "unknown")],
)
async def test_sensor_reports_plex_pass(
    hass, plex_entry, fake_plex, plex_pass_active, expected
):
    fake_plex.capabilities = replace(
        fake_plex.capabilities, plex_pass_active=plex_pass_active
    )

    plexex_entry = await async_setup_plexex(hass, plex_entry)

    state = _plex_pass_state(hass, plexex_entry)
    assert state.state == expected
    assert state.attributes["username"] == "alice"
    assert state.attributes["subscription_plan"] == "lifetime"
    assert state.attributes["subscription_features"] == ["pass", "sync"]


async def test_sensor_is_a_diagnostic_entity_of_the_server_device(
    hass, plex_entry, fake_plex
):
    plexex_entry = await async_setup_plexex(hass, plex_entry)

    registry = er.async_get(hass)
    sensor = registry.async_get(
        registry.async_get_entity_id(
            "binary_sensor", DOMAIN, f"{plexex_entry.entry_id}_plex_pass"
        )
    )
    server_event = registry.async_get(
        registry.async_get_entity_id(
            "event", DOMAIN, f"{plexex_entry.entry_id}_playback_event"
        )
    )
    assert sensor.entity_category == "diagnostic"
    assert sensor.device_id == server_event.device_id


async def test_sensor_is_unavailable_until_plex_can_be_read(
    hass, freezer, plex_entry, fake_plex
):
    """A Plex server that is down must not keep PlexEx from being set up."""
    fake_plex.error = ConnectionError("Plex is down")

    plexex_entry = await async_setup_plexex(hass, plex_entry)

    state = _plex_pass_state(hass, plexex_entry)
    assert state.state == "unavailable"
    assert "username" not in state.attributes

    fake_plex.error = None
    await _async_wait_for_hourly_refresh(hass, freezer)

    assert _plex_pass_state(hass, plexex_entry).state == "on"


async def test_sensor_becomes_unavailable_when_plex_stops_answering(
    hass, freezer, plex_entry, fake_plex
):
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    assert _plex_pass_state(hass, plexex_entry).state == "on"

    fake_plex.error = ConnectionError("Plex is down")
    await _async_wait_for_hourly_refresh(hass, freezer)

    assert _plex_pass_state(hass, plexex_entry).state == "unavailable"
