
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

from .common import get_plex_entry, plex_connection
from .const import DOMAIN
from .issues import (
    ISSUE_INVALID_AUTH,
    ISSUE_PLEX_SERVER_MISSING,
    async_create_issue,
    async_delete_issue,
)
from .models import PlexCapabilities, PlexExConfigEntry
from .plex_client import InvalidAuth, PlexError, get_capabilities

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
        self._entry = entry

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

        A failure only the user can solve is also raised as a repair issue,
        which is withdrawn as soon as a fetch shows the problem is gone.
        """
        plex_entry = get_plex_entry(self.hass, self._entry)
        if plex_entry is None:
            async_create_issue(self.hass, self._entry, ISSUE_PLEX_SERVER_MISSING)
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="plex_server_missing"
            )
        async_delete_issue(self.hass, self._entry, ISSUE_PLEX_SERVER_MISSING)

        try:
            connection = plex_connection(plex_entry)
        except HomeAssistantError as err:
            raise UpdateFailed(
                translation_domain=err.translation_domain,
                translation_key=err.translation_key,
            ) from err

        try:
            capabilities = await self.hass.async_add_executor_job(
                get_capabilities,
                connection,
            )
        except PlexError as err:
            if isinstance(err, InvalidAuth):
                async_create_issue(self.hass, self._entry, ISSUE_INVALID_AUTH)
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key=err.translation_key
            ) from err
        async_delete_issue(self.hass, self._entry, ISSUE_INVALID_AUTH)
        return capabilities
