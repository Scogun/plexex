from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from custom_components.plexex.const import PLEX_DOMAIN

from tests.common import FakePlex

@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield

@pytest.fixture
def plex_entry(hass):
    entry = MockConfigEntry(
        domain=PLEX_DOMAIN,
        unique_id="test_plex_unique_id",
        title="Test Plex Server",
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
    return entry

@pytest.fixture
def multiple_plex_entries(hass, plex_entry):
    """Two servers set up in the official Plex integration."""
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

    with (
        patch("custom_components.plexex.coordinator.get_capabilities", get_capabilities),
        patch("custom_components.plexex.playback.get_markers", get_markers),
    ):
        yield plex
