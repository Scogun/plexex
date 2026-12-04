"""Base entity of PlexEx."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .models import PlexExConfigEntry


def server_device_info(entry: PlexExConfigEntry) -> DeviceInfo:
    """Describe the PlexEx device of a Plex server."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="Plex",
        model="Plex Media Server",
    )


class PlexExEntity(Entity):
    """An entity of one Plex server, on the PlexEx device of that server."""

    _attr_has_entity_name = True

    def __init__(self, entry: PlexExConfigEntry) -> None:
        """Place the entity on the PlexEx device of its Plex server."""
        self._entry_id = entry.entry_id
        self._attr_device_info = server_device_info(entry)
