
"""Plex server capabilities coordinator."""
from __future__ import annotations
from datetime import timedelta
import logging

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)

from .common import resolve_plex_connection
from .const import DOMAIN
from .models import PlexCapabilities, PlexExConfigEntry
from .plex_client import PlexError, get_capabilities

_LOGGER = logging.getLogger(__name__)

UPDATE_INTERVAL = timedelta(hours=1)


class PlexCapabilitiesCoordinator(
    DataUpdateCoordinator[PlexCapabilities]
):
    """Fetch and cache Plex Pass status and account details."""

    def __init__(
            self,
            hass: HomeAssistant,
            entry: PlexExConfigEntry,
    ) -> None:
        """Initialize the coordinator."""
        self._entry_id = entry.entry_id

        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.entry_id}_capabilities",
            update_interval=UPDATE_INTERVAL,
        )

    async def _async_update_data(self) -> PlexCapabilities:
        """Fetch Plex Pass status and account details.

        The first fetch is also the connection test of the config entry: while
        it fails, Home Assistant keeps retrying the setup.
        """
        try:
            connection = resolve_plex_connection(self.hass, self._entry_id)
        except HomeAssistantError as err:
            # The linked server is missing from the official Plex integration.
            raise UpdateFailed(
                translation_domain=err.translation_domain,
                translation_key=err.translation_key,
                translation_placeholders=err.translation_placeholders,
            ) from err

        try:
            return await self.hass.async_add_executor_job(
                get_capabilities,
                connection,
            )
        except PlexError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key=err.translation_key
            ) from err
