"""Shared Plex connection helpers."""
from homeassistant.config_entries import SOURCE_IGNORE, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .const import DOMAIN, PLEX_DOMAIN
from .models import PlexConnection, PlexExConfigEntry

def get_plex_entry(
        hass: HomeAssistant, plexex_entry: PlexExConfigEntry
) -> ConfigEntry | None:
    """Return the official Plex entry a PlexEx entry is linked to, if any."""
    server_id = plexex_entry.unique_id
    if server_id is None:
        return None
    plex_entry = hass.config_entries.async_entry_for_domain_unique_id(
        PLEX_DOMAIN, server_id
    )
    if plex_entry is None or plex_entry.source == SOURCE_IGNORE:
        return None
    return plex_entry


def plex_connection(plex_entry: ConfigEntry) -> PlexConnection:
    """Return the connection settings stored in an official Plex entry."""
    server_config = plex_entry.data.get("server_config") or {}
    url = server_config.get("url")
    token = server_config.get("token")
    if not url:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="plex_server_without_url"
        )

    return PlexConnection(
        url=str(url),
        token=str(token) if token is not None else None,
        # The official integration treats a missing value as "verify".
        verify_ssl=bool(server_config.get("verify_ssl", True)),
    )


def resolve_plex_connection(
        hass: HomeAssistant, plexex_entry_id: str | None
) -> PlexConnection:
    """Resolve a PlexEx config entry ID to its official Plex connection.

    If no ID is supplied, use the only configured PlexEx entry. An explicit ID
    is required when multiple PlexEx entries are configured.
    """
    plexex_entries = hass.config_entries.async_entries(DOMAIN)

    if plexex_entry_id:
        connections = [
            entry for entry in plexex_entries
            if entry.entry_id == plexex_entry_id
        ]
    else:
        # Without an explicit ID, ignore entries whose Plex entry is gone.
        connections = [
            entry for entry in plexex_entries
            if get_plex_entry(hass, entry) is not None
        ]
        if len(connections) > 1:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="server_not_specified"
            )

    if not connections:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="server_not_found"
        )

    plex_entry = get_plex_entry(hass, connections[0])
    if plex_entry is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="plex_server_missing"
        )

    return plex_connection(plex_entry)
