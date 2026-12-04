"""Tests for the connection test of the PlexEx config flow."""
import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType

from custom_components.plexex.const import CONF_PLEX_ENTRY_ID, DOMAIN
from custom_components.plexex.models import PlexConnection
from custom_components.plexex.plex_client import CannotConnect, InvalidAuth


async def _async_select_server(hass, plex_entry, flow_id=None):
    """Select the Plex server in a new flow, or again in a flow that failed."""
    if flow_id is None:
        flow = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        assert flow["type"] is FlowResultType.FORM
        assert not flow["errors"]
        flow_id = flow["flow_id"]
    return await hass.config_entries.flow.async_configure(
        flow_id, {CONF_PLEX_ENTRY_ID: plex_entry.unique_id}
    )


async def test_flow_tests_the_connection_of_the_selected_server(
    hass, plex_entry, mock_setup_entry, mock_check_connection
):
    result = await _async_select_server(hass, plex_entry)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "PlexEx (Test Plex Server)"
    assert result["data"] == {}
    assert result["result"].unique_id == plex_entry.unique_id
    mock_check_connection.assert_called_once_with(
        PlexConnection(
            url="http://localhost:32400", token="test-token", verify_ssl=True
        )
    )


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (CannotConnect("connection refused"), "cannot_connect"),
        (InvalidAuth("401 unauthorized"), "invalid_auth"),
        (ValueError("something else"), "unknown"),
    ],
)
async def test_flow_recovers_from_a_server_it_cannot_talk_to(
    hass, plex_entry, mock_setup_entry, mock_check_connection, error, reason
):
    mock_check_connection.side_effect = error

    result = await _async_select_server(hass, plex_entry)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": reason}
    assert not hass.config_entries.async_entries(DOMAIN)

    # The same flow succeeds once the server answers.
    mock_check_connection.side_effect = None
    result = await _async_select_server(hass, plex_entry, result["flow_id"])

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == plex_entry.unique_id


async def test_flow_cannot_connect_to_a_plex_entry_without_a_url(
    hass, plex_entry, mock_setup_entry, mock_check_connection
):
    hass.config_entries.async_update_entry(
        plex_entry, data={"server": "Test Plex Server", "server_config": {}}
    )

    result = await _async_select_server(hass, plex_entry)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    mock_check_connection.assert_not_called()
