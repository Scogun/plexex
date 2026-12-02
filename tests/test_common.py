from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.plexex.common import get_plex_entry, resolve_plex_connection
from custom_components.plexex.const import DOMAIN
from custom_components.plexex.models import PlexConnection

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