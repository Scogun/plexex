from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState, ConfigFlow
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    mock_config_flow,
    mock_integration,
    mock_platform,
)
from custom_components.plexex.const import PLEX_DOMAIN

from tests.common import FakePlex

@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield

class PlexStandInFlow(ConfigFlow):
    """Config flow of the stand-in for the official Plex integration."""


@pytest.fixture
def plex_entry(hass):
    """A loaded server of the official Plex integration.

    The integration itself is a stand-in that loads and unloads its entries
    without talking to Plex.
    """
    mock_integration(
        hass,
        MockModule(
            PLEX_DOMAIN,
            async_setup_entry=AsyncMock(return_value=True),
            async_unload_entry=AsyncMock(return_value=True),
        ),
    )
    # Home Assistant looks for the config flow when it sets an entry up.
    mock_platform(hass, f"{PLEX_DOMAIN}.config_flow")
    entry = MockConfigEntry(
        domain=PLEX_DOMAIN,
        unique_id="test_plex_unique_id",
        title="Test Plex Server",
        state=ConfigEntryState.LOADED,
        data={
            "server": "Test Plex Server",
            "server_config": {
                "url": "http://localhost:32400",
                "token": "test-token",
                "verify_ssl": True,
            },
        },
    )
    entry.add_to_hass(hass)
    with mock_config_flow(PLEX_DOMAIN, PlexStandInFlow):
        yield entry

@pytest.fixture
def multiple_plex_entries(hass, plex_entry):
    """Two servers set up in the official Plex integration."""
    second_plex_entry = MockConfigEntry(
        domain=PLEX_DOMAIN,
        unique_id="second-plex-id",
        title="Bedroom",
        state=ConfigEntryState.LOADED,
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

@pytest.fixture
def mock_setup_entry():
    """Skip the real setup of PlexEx entries, e.g. ones a config flow creates."""
    with patch(
        "custom_components.plexex.async_setup_entry", return_value=True
    ) as mock_setup:
        yield mock_setup

@pytest.fixture
def mock_check_connection():
    """Answer the connection test of the config flow; succeeds by default."""
    with patch(
        "custom_components.plexex.config_flow.check_connection", return_value=None
    ) as mock_check:
        yield mock_check

@pytest.fixture
def fake_plex():
    """Answer the Plex calls of a PlexEx entry that is set up for real."""
    plex = FakePlex()

    # Plain functions, not mocks: the harness runs a Mock inline instead of in
    # the executor, which would change the timing the marker engine sees.
    def get_capabilities(connection):
        if plex.error is not None:
            raise plex.error
        return plex.capabilities

    def get_markers(connection, rating_key):
        if plex.error is not None:
            raise plex.error
        return plex.markers.get(rating_key)

    def set_webhook(connection, path, url):
        if (error := plex.error or plex.webhook_error) is not None:
            raise error
        plex.webhooks = [
            other for other in plex.webhooks if not other.endswith(path)
        ] + ([url] if url is not None else [])

    with (
        patch("custom_components.plexex.coordinator.get_capabilities", get_capabilities),
        patch("custom_components.plexex.playback.get_markers", get_markers),
        patch("custom_components.plexex.webhook.set_webhook", set_webhook),
    ):
        yield plex
