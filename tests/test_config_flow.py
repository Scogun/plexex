"""Tests for the PlexEx config flow."""
import pytest
from homeassistant.config_entries import SOURCE_IGNORE, SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.plexex.const import CONF_PLEX_ENTRY_ID, DOMAIN, PLEX_DOMAIN
from custom_components.plexex.models import PlexConnection
from custom_components.plexex.plex_client import CannotConnect, InvalidAuth


async def _async_start_flow(hass):
    """Start a flow the way a user does."""
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )


async def _async_select_server(hass, plex_entry, flow_id=None):
    """Select the Plex server in a new flow, or again in a flow that failed."""
    if flow_id is None:
        flow = await _async_start_flow(hass)
        assert flow["type"] is FlowResultType.FORM
        assert flow["step_id"] == "user"
        assert not flow["errors"]
        flow_id = flow["flow_id"]
    return await hass.config_entries.flow.async_configure(
        flow_id, {CONF_PLEX_ENTRY_ID: plex_entry.unique_id}
    )


def _offered_servers(flow):
    """Return the servers a form lets the user choose from, by label."""
    selector = flow["data_schema"].schema[CONF_PLEX_ENTRY_ID]
    return {option["label"]: option["value"] for option in selector.config["options"]}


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

    # The same flow succeeds once the official integration knows the URL.
    hass.config_entries.async_update_entry(
        plex_entry,
        data={
            "server": "Test Plex Server",
            "server_config": {"url": "http://localhost:32400"},
        },
    )
    result = await _async_select_server(hass, plex_entry, result["flow_id"])

    assert result["type"] is FlowResultType.CREATE_ENTRY
    mock_check_connection.assert_called_once_with(
        PlexConnection(url="http://localhost:32400", token=None, verify_ssl=True)
    )


async def test_flow_sets_the_entry_up(hass, plex_entry, fake_plex, mock_check_connection):
    """The entry the flow creates is one PlexEx can load."""
    result = await _async_select_server(hass, plex_entry)
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].state is ConfigEntryState.LOADED


async def test_flow_aborts_without_an_official_plex_server(hass):
    result = await _async_start_flow(hass)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_plex_servers"


async def test_flow_does_not_offer_an_ignored_plex_server(hass):
    MockConfigEntry(
        domain=PLEX_DOMAIN, unique_id="ignored-plex-id", source=SOURCE_IGNORE
    ).add_to_hass(hass)

    result = await _async_start_flow(hass)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_plex_servers"


async def test_flow_offers_every_plex_server_once(
    hass, multiple_plex_entries, mock_setup_entry, mock_check_connection
):
    plex_entry, second_plex_entry = multiple_plex_entries

    flow = await _async_start_flow(hass)
    assert _offered_servers(flow) == {
        "Test Plex Server": plex_entry.unique_id,
        "Bedroom": second_plex_entry.unique_id,
    }
    result = await _async_select_server(hass, plex_entry, flow["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY

    # A server PlexEx already uses is not offered again.
    flow = await _async_start_flow(hass)
    assert _offered_servers(flow) == {"Bedroom": second_plex_entry.unique_id}
    result = await _async_select_server(hass, second_plex_entry, flow["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "PlexEx (Bedroom)"

    result = await _async_start_flow(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 2


async def test_flow_aborts_when_another_flow_added_the_server_first(
    hass, multiple_plex_entries, mock_setup_entry, mock_check_connection
):
    plex_entry, _ = multiple_plex_entries
    slow_flow = await _async_start_flow(hass)

    result = await _async_select_server(hass, plex_entry)
    assert result["type"] is FlowResultType.CREATE_ENTRY

    result = await _async_select_server(hass, plex_entry, slow_flow["flow_id"])
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_flow_aborts_when_the_only_server_was_added_meanwhile(
    hass, plex_entry, mock_setup_entry, mock_check_connection
):
    slow_flow = await _async_start_flow(hass)

    result = await _async_select_server(hass, plex_entry)
    assert result["type"] is FlowResultType.CREATE_ENTRY

    result = await _async_select_server(hass, plex_entry, slow_flow["flow_id"])
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_flow_aborts_when_the_selected_server_was_removed_meanwhile(
    hass, multiple_plex_entries, mock_setup_entry, mock_check_connection
):
    plex_entry, _ = multiple_plex_entries
    flow = await _async_start_flow(hass)
    # Stands in for removing the server from the official Plex integration:
    # removing the entry itself would load that integration, which the tests
    # do not install.
    hass.config_entries.async_update_entry(plex_entry, unique_id="replaced-plex-id")

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_PLEX_ENTRY_ID: "test_plex_unique_id"}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_plex_servers"
    mock_check_connection.assert_not_called()
    assert not hass.config_entries.async_entries(DOMAIN)
