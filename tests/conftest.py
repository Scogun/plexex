from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from custom_components.plexex.const import PLEX_DOMAIN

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
def mock_setup_entry():
    """Skip the real setup of PlexEx entries, e.g. ones a config flow creates."""
    with patch(
        "custom_components.plexex.async_setup_entry", return_value=True
    ) as mock_setup:
        yield mock_setup
