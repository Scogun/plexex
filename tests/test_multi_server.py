"""Tests for using PlexEx with multiple official Plex servers."""

import pytest
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.plexex.common import resolve_plex_connection
from custom_components.plexex.const import DOMAIN
from custom_components.plexex.models import PlexConnection

from tests.common import assert_error


@pytest.mark.parametrize("server_index", [0, 1])
async def test_resolve_connection_selects_each_plex_server(
    hass, multiple_plex_entries, server_index
):
    plexex_entries = []

    for plex_config_entry in multiple_plex_entries:
        plexex_entry = MockConfigEntry(
            domain=DOMAIN,
            unique_id=plex_config_entry.unique_id,
            title=f"PlexEx ({plex_config_entry.title})",
            data={},
        )
        plexex_entry.add_to_hass(hass)
        plexex_entries.append(plexex_entry)

    expected = multiple_plex_entries[server_index].data["server_config"]
    assert resolve_plex_connection(
        hass, plexex_entries[server_index].entry_id
    ) == PlexConnection(
        url=expected["url"],
        token=expected["token"],
        verify_ssl=expected["verify_ssl"],
    )


async def test_resolve_connection_requires_server_when_multiple_are_configured(
    hass, multiple_plex_entries,
):
    for plex_config_entry in multiple_plex_entries:
        MockConfigEntry(
            domain=DOMAIN,
            unique_id=plex_config_entry.unique_id,
            data={},
        ).add_to_hass(hass)

    with pytest.raises(ServiceValidationError) as raised:
        resolve_plex_connection(hass, None)

    assert_error(raised.value, "server_not_specified")
