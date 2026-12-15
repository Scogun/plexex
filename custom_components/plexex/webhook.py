"""Plex webhooks as a source of events."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .const import WEBHOOK_EVENTS
from .models import MediaItem, WebhookEvent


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
