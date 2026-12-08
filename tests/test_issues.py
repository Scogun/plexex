"""Tests for the repair issues of problems only the user can solve."""
from datetime import timedelta
import json
from pathlib import Path

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.plexex.const import DOMAIN
from custom_components.plexex.coordinator import UPDATE_INTERVAL
from custom_components.plexex.issues import (
    ISSUE_INVALID_AUTH,
    ISSUE_PLEX_SERVER_MISSING,
    ISSUES,
)
from custom_components.plexex.plex_client import CannotConnect, InvalidAuth

from tests.common import add_plex_player, async_set_playback, async_setup_plexex


def _issue(hass, plexex_entry, issue):
    return ir.async_get(hass).async_get_issue(
        DOMAIN, f"{issue}_{plexex_entry.entry_id}"
    )


async def _async_setup_failing(hass, plex_entry):
    """Add a PlexEx entry whose setup fails, and so keeps being retried."""
    plexex_entry = MockConfigEntry(
        domain=DOMAIN, unique_id=plex_entry.unique_id, title="PlexEx (Living Room)"
    )
    plexex_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(plexex_entry.entry_id)
    await hass.async_block_till_done()
    assert plexex_entry.state is ConfigEntryState.SETUP_RETRY
    return plexex_entry


async def _async_retry_setup(hass, freezer):
    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _async_poll(hass, freezer):
    freezer.tick(UPDATE_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_rejected_token_is_an_issue_until_plex_accepts_it(
    hass, freezer, plex_entry, fake_plex
):
    fake_plex.error = InvalidAuth("401 unauthorized")
    plexex_entry = await _async_setup_failing(hass, plex_entry)

    issue = _issue(hass, plexex_entry, ISSUE_INVALID_AUTH)
    assert issue.translation_key == "invalid_auth"
    assert issue.translation_placeholders == {"name": "PlexEx (Living Room)"}
    assert issue.severity is ir.IssueSeverity.ERROR
    assert not issue.is_fixable

    fake_plex.error = None
    await _async_retry_setup(hass, freezer)

    assert plexex_entry.state is ConfigEntryState.LOADED
    assert _issue(hass, plexex_entry, ISSUE_INVALID_AUTH) is None


async def test_token_rejected_later_is_an_issue_too(
    hass, freezer, plex_entry, fake_plex
):
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    assert _issue(hass, plexex_entry, ISSUE_INVALID_AUTH) is None

    fake_plex.error = InvalidAuth("401 unauthorized")
    await _async_poll(hass, freezer)
    assert _issue(hass, plexex_entry, ISSUE_INVALID_AUTH) is not None

    # Not knowing whether the token works is no reason to withdraw the issue.
    fake_plex.error = CannotConnect("Plex is down")
    await _async_poll(hass, freezer)
    assert _issue(hass, plexex_entry, ISSUE_INVALID_AUTH) is not None

    fake_plex.error = None
    await _async_poll(hass, freezer)
    assert _issue(hass, plexex_entry, ISSUE_INVALID_AUTH) is None


async def test_unreachable_plex_is_not_an_issue(hass, plex_entry, fake_plex):
    """Home Assistant retries on its own; there is nothing for the user to do."""
    fake_plex.error = CannotConnect("Plex is down")
    plexex_entry = await _async_setup_failing(hass, plex_entry)

    for issue in ISSUES:
        assert _issue(hass, plexex_entry, issue) is None


async def test_playback_reports_a_rejected_token_before_the_next_poll(
    hass, freezer, plex_entry, fake_plex
):
    player = add_plex_player(hass, plex_entry, "living_room")
    plexex_entry = await async_setup_plexex(hass, plex_entry)

    fake_plex.error = InvalidAuth("401 unauthorized")
    await async_set_playback(hass, player.entity_id, 0)
    assert _issue(hass, plexex_entry, ISSUE_INVALID_AUTH) is not None

    fake_plex.error = None
    freezer.tick(timedelta(seconds=61))
    await async_set_playback(hass, player.entity_id, 61)
    assert _issue(hass, plexex_entry, ISSUE_INVALID_AUTH) is None


async def test_missing_server_is_an_issue_until_it_is_added_back(
    hass, freezer, plex_entry, fake_plex
):
    # Removed from the official Plex integration: no entry has its ID any more.
    hass.config_entries.async_update_entry(plex_entry, unique_id="another-server")
    plexex_entry = MockConfigEntry(
        domain=DOMAIN, unique_id="test_plex_unique_id", title="PlexEx (Living Room)"
    )
    plexex_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(plexex_entry.entry_id)
    await hass.async_block_till_done()

    issue = _issue(hass, plexex_entry, ISSUE_PLEX_SERVER_MISSING)
    assert issue.translation_key == "plex_server_missing"
    assert issue.translation_placeholders == {"name": "PlexEx (Living Room)"}
    assert _issue(hass, plexex_entry, ISSUE_INVALID_AUTH) is None

    hass.config_entries.async_update_entry(plex_entry, unique_id="test_plex_unique_id")
    await _async_retry_setup(hass, freezer)

    assert plexex_entry.state is ConfigEntryState.LOADED
    assert _issue(hass, plexex_entry, ISSUE_PLEX_SERVER_MISSING) is None


async def test_deleting_the_entry_withdraws_its_issue(hass, plex_entry, fake_plex):
    """Deleting PlexEx is one of the two ways to solve a missing server."""
    fake_plex.error = InvalidAuth("401 unauthorized")
    plexex_entry = await _async_setup_failing(hass, plex_entry)
    assert _issue(hass, plexex_entry, ISSUE_INVALID_AUTH) is not None

    assert await hass.config_entries.async_remove(plexex_entry.entry_id)
    await hass.async_block_till_done()

    assert _issue(hass, plexex_entry, ISSUE_INVALID_AUTH) is None


async def test_unloading_the_entry_withdraws_its_issue(
    hass, freezer, plex_entry, fake_plex
):
    plexex_entry = await async_setup_plexex(hass, plex_entry)
    fake_plex.error = InvalidAuth("401 unauthorized")
    await _async_poll(hass, freezer)
    assert _issue(hass, plexex_entry, ISSUE_INVALID_AUTH) is not None

    assert await hass.config_entries.async_unload(plexex_entry.entry_id)

    assert _issue(hass, plexex_entry, ISSUE_INVALID_AUTH) is None


@pytest.mark.parametrize("issue", ISSUES)
def test_every_issue_has_a_title_and_a_description(issue):
    translations = json.loads(
        (
            Path(__file__).parent.parent
            / "custom_components"
            / DOMAIN
            / "translations"
            / "en.json"
        ).read_text()
    )["issues"]

    assert set(translations) == set(ISSUES)
    assert "{name}" in translations[issue]["title"]
    assert translations[issue]["description"]
