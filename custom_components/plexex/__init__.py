"""PlexEx custom integration."""
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.const import Platform
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .common import get_plex_entry
from .const import DOMAIN, PLEX_DOMAIN
from .coordinator import PlexCapabilitiesCoordinator
from .issues import async_delete_issues
from .models import PlexExConfigEntry, PlexExData
from .playback import PlexPlaybackMonitor
from .services import async_register_services
from .webhook import async_remove_plex_webhook, async_setup_webhook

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
    async_setup_webhook(hass, entry)

    @callback
    def async_plex_entry_changed(
        change: ConfigEntryChange, changed_entry: ConfigEntry
    ) -> None:
        """Follow the server leaving the official Plex integration or returning."""
        if (
            changed_entry.domain != PLEX_DOMAIN
            or changed_entry.unique_id != entry.unique_id
        ):
            return
        if change is ConfigEntryChange.REMOVED:
            # Reports the missing server now, not at the next hourly poll.
            entry.async_create_background_task(
                hass,
                coordinator.async_request_refresh(),
                name=f"{DOMAIN}_refresh_after_plex_entry_removed",
            )
        elif (
            change is ConfigEntryChange.ADDED
            and get_plex_entry(hass, entry) is changed_entry
        ):
            # The server came back as a new entry with new media players.
            # Everything PlexEx follows belongs to the old one, so start over.
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, SIGNAL_CONFIG_ENTRY_CHANGED, async_plex_entry_changed
        )
    )

    return True


async def async_unload_entry(
        hass: HomeAssistant,
        entry: PlexExConfigEntry,
) -> bool:
    """Unload PlexEx config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(
        entry,
        PLATFORMS,
    )
    if unloaded:
        async_delete_issues(hass, entry)
    return unloaded


async def async_remove_entry(
        hass: HomeAssistant,
        entry: PlexExConfigEntry,
) -> None:
    """Withdraw the issues of a deleted entry, also one that never loaded.

    Its webhook address is taken off the Plex account as well.
    """
    async_delete_issues(hass, entry)
    await async_remove_plex_webhook(hass, entry)
