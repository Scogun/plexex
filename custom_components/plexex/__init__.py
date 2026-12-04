"""PlexEx custom integration."""
from homeassistant.core import HomeAssistant
from homeassistant.const import Platform
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .coordinator import create_coordinator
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
    try:
        coordinator_instance = create_coordinator(hass, entry)
    except HomeAssistantError as err:
        # The linked Plex server may be added back to the official Plex
        # integration later, so keep retrying instead of failing for good.
        raise ConfigEntryNotReady(str(err)) from err

    # Do not fail integration setup if Plex account lookup is temporarily
    # unavailable. The sensor will be created as unavailable and retried.
    await coordinator_instance.async_refresh()

    monitor = PlexPlaybackMonitor(hass, entry)
    entry.runtime_data = PlexExData(
        coordinator=coordinator_instance,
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
