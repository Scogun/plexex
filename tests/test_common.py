import pytest
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.plexex.common import get_plex_entry, resolve_plex_connection
from custom_components.plexex.const import DOMAIN
from custom_components.plexex.models import PlexConnection

from tests.common import assert_error

async def test_plexex_config(hass, plex_entry):
    plexex_entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=plex_entry.unique_id,
    )
    plexex_entry.add_to_hass(hass)

    assert get_plex_entry(hass, plexex_entry) is plex_entry
    assert resolve_plex_connection(hass, plexex_entry.entry_id) == PlexConnection(
        url="http://localhost:32400",
        token="test-token",
        verify_ssl=True,
    )


async def test_entry_without_a_server_id_has_no_plex_entry(hass, plex_entry):
    plexex_entry = MockConfigEntry(domain=DOMAIN)
    plexex_entry.add_to_hass(hass)

    assert get_plex_entry(hass, plexex_entry) is None


@pytest.mark.parametrize("server", [None, "not-a-plexex-entry-id"])
async def test_resolve_connection_needs_a_matching_plexex_entry(
    hass, plex_entry, server
):
    if server is not None:
        # An entry of another server does not stand in for the one asked for.
        MockConfigEntry(domain=DOMAIN, unique_id=plex_entry.unique_id).add_to_hass(hass)

    with pytest.raises(ServiceValidationError) as raised:
        resolve_plex_connection(hass, server)

    assert_error(raised.value, "server_not_found")


async def test_resolve_connection_needs_the_server_in_the_plex_integration(hass):
    plexex_entry = MockConfigEntry(domain=DOMAIN, unique_id="removed-plex-server")
    plexex_entry.add_to_hass(hass)

    with pytest.raises(ServiceValidationError) as raised:
        resolve_plex_connection(hass, plexex_entry.entry_id)

    assert_error(raised.value, "plex_server_missing")
