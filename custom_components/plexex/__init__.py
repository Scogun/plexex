"""PlexEx custom integration."""
from homeassistant.core import HomeAssistant
from homeassistant.const import Platform
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .coordinator import PlexCapabilitiesCoordinator
from .models import PlexExConfigEntry, PlexExData
from .playback import PlexPlaybackMonitor
from .services import async_register_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS = [Platform.BINARY_SENSOR, Platform.EVENT]

async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up PlexEx services."""
    async_register_services(hass)
    return True

async def async_setup_entry(
        hass: HomeAssistant,
        entry: PlexExConfigEntry,
) -> bool:
    """Set up PlexEx config entry."""
    coordinator = PlexCapabilitiesCoordinator(hass, entry)
    # Tests the connection: setup is retried while the Plex server cannot be
    # reached, or while it is missing from the official Plex integration, where
    # it may be added back later.
    await coordinator.async_config_entry_first_refresh()

    monitor = PlexPlaybackMonitor(hass, entry)
    entry.runtime_data = PlexExData(
        coordinator=coordinator,
        monitor=monitor,
    )

    await hass.config_entries.async_forward_entry_setups(
        entry,
        PLATFORMS,
    )
    monitor.start()

    return True


async def async_unload_entry(
        hass: HomeAssistant,
        entry: PlexExConfigEntry,
) -> bool:
    """Unload PlexEx config entry."""
    return await hass.config_entries.async_unload_platforms(
        entry,
        PLATFORMS,
    )
