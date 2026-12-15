"""Plex webhooks as a source of events."""
from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from typing import Any

from aiohttp import web
from aiohttp.hdrs import METH_POST
from homeassistant.components.webhook import (
    async_generate_id,
    async_register,
    async_unregister,
)
from homeassistant.const import CONF_WEBHOOK_ID
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN, EVENT_PREFIX, WEBHOOK_EVENTS
from .models import MediaItem, PlexExConfigEntry, WebhookEvent

_LOGGER = logging.getLogger(__name__)


def _section(payload: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    """Return one object of the payload, empty if Plex sent none."""
    section = payload.get(name)
    return section if isinstance(section, Mapping) else {}


def _int(value: Any) -> int | None:
    """Return a number Plex may send as text, such as a rating key."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _media_item(metadata: Mapping[str, Any]) -> MediaItem | None:
    """Return the library item of a webhook, if the metadata describes one."""
    rating_key = _int(metadata.get("ratingKey"))
    media_type = metadata.get("type")
    title = metadata.get("title")
    if (
        rating_key is None
        or not isinstance(media_type, str)
        or not isinstance(title, str)
    ):
        return None

    show_title = season = episode = None
    if media_type == "season":
        show_title = metadata.get("parentTitle")
        season = _int(metadata.get("index"))
    elif media_type == "episode":
        show_title = metadata.get("grandparentTitle")
        season = _int(metadata.get("parentIndex"))
        episode = _int(metadata.get("index"))
    return MediaItem(
        rating_key=rating_key,
        media_type=media_type,
        title=title,
        show_title=show_title,
        season=season,
        episode=episode,
    )


def parse_webhook(payload: Any) -> WebhookEvent | None:
    """Turn the payload of a Plex webhook into the event PlexEx reports.

    Returns nothing for an event PlexEx does not report, and for anything
    that is not a Plex payload: the address accepts requests from anyone.
    """
    if not isinstance(payload, Mapping):
        return None
    plex_event = payload.get("event")
    if not isinstance(plex_event, str) or plex_event not in WEBHOOK_EVENTS:
        return None

    data: dict[str, Any] = {}
    if metadata := _section(payload, "Metadata"):
        if (item := _media_item(metadata)) is None:
            return None
        data.update(item.event_data())
        data["library"] = metadata.get("librarySectionTitle")
    if plex_event == "media.rate":
        data["rating"] = payload.get("rating")
    # Missing on the events of the server itself, such as a backup.
    if (user := _section(payload, "Account").get("title")) is not None:
        data["user"] = user
    if (player_name := _section(payload, "Player").get("title")) is not None:
        data["player_name"] = player_name

    server_id = _section(payload, "Server").get("uuid")
    return WebhookEvent(
        type=WEBHOOK_EVENTS[plex_event],
        server_id=str(server_id) if server_id is not None else None,
        data=data,
    )


@callback
def async_setup_webhook(hass: HomeAssistant, entry: PlexExConfigEntry) -> None:
    """Receive the webhooks of the Plex server of an entry, until it unloads."""
    if CONF_WEBHOOK_ID not in entry.data:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_WEBHOOK_ID: async_generate_id()}
        )
    webhook_id: str = entry.data[CONF_WEBHOOK_ID]

    async def async_handle_webhook(
        hass: HomeAssistant, webhook_id: str, request: web.Request
    ) -> None:
        """Fire the event of a webhook sent by the Plex server of the entry."""
        try:
            # Plex sends a form: the payload as JSON, at times with a poster.
            payload = json.loads((await request.post())["payload"])
        except (KeyError, TypeError, ValueError):
            _LOGGER.debug("Ignoring a webhook request without a Plex payload")
            return

        event = parse_webhook(payload)
        if event is None:
            return
        if event.server_id != entry.unique_id:
            _LOGGER.debug("Ignoring the webhook %s of another server", event.type)
            return
        hass.bus.async_fire(
            f"{EVENT_PREFIX}{event.type}", {"server": entry.entry_id, **event.data}
        )

    async_register(
        hass,
        DOMAIN,
        entry.title,
        webhook_id,
        async_handle_webhook,
        allowed_methods=[METH_POST],
    )
    entry.async_on_unload(lambda: async_unregister(hass, webhook_id))
