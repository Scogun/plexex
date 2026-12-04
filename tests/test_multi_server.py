"""Tests for configuring PlexEx with multiple official Plex integrations."""

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.plexex.common import resolve_plex_connection
from custom_components.plexex.const import CONF_PLEX_ENTRY_ID, DOMAIN, PLEX_DOMAIN
from custom_components.plexex.models import PlexConnection


@pytest.fixture
def multiple_plex_entries(hass, plex_entry):
    second_plex_entry = MockConfigEntry(
        domain=PLEX_DOMAIN,
        unique_id="second-plex-id",
        title="Bedroom",
        data={
            "server": "Bedroom",
            "server_config": {
                "url": "http://plex-two:32400",
                "token": "token-two",
                "verify_ssl": True,
            },
        },
    )
    second_plex_entry.add_to_hass(hass)
    return [plex_entry, second_plex_entry]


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

    with pytest.raises(ServiceValidationError, match="Specify 'server'"):
        resolve_plex_connection(hass, None)


async def test_config_flow_can_add_a_second_plex_server(
    hass, multiple_plex_entries, mock_setup_entry, mock_check_connection
):
    plex_entry, second_plex_entry = multiple_plex_entries

    await _assert_flow(hass, plex_entry)

    await _assert_flow(hass, second_plex_entry)

    already_configured_flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert already_configured_flow["type"] == "abort"
    assert already_configured_flow["reason"] == "already_configured"


async def _assert_flow(hass, plex_entry: MockConfigEntry):
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert flow["type"] == "form"

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        {CONF_PLEX_ENTRY_ID: plex_entry.unique_id},
    )
    assert result["type"] == "create_entry"
    assert result["result"].unique_id == plex_entry.unique_id
