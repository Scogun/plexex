"""Synchronous PlexAPI operations."""
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from plexapi.exceptions import NotFound, PlexApiException, Unauthorized
from plexapi.myplex import MyPlexAccount
from plexapi.server import PlexServer
from requests import RequestException, Session

from .const import MARKER_TYPES
from .models import (
    AudioChannels,
    Marker,
    MediaDetails,
    MediaMarkers,
    PlexCapabilities,
    PlexConnection,
)

_LOGGER = logging.getLogger(__name__)


def _connect(connection: PlexConnection) -> PlexServer:
    """Connect to the Plex server the same way the official integration does.

    Certificate verification is only disabled when the official Plex entry
    was configured with ``verify_ssl`` turned off.
    """
    session = None
    if connection.url.startswith("https") and not connection.verify_ssl:
        session = Session()
        session.verify = False
    return PlexServer(connection.url, connection.token, session)


class PlexError(Exception):
    """A request to the Plex server failed.

    ``translation_key`` names the message that says why, which can be shown
    and logged. The text of the error itself cannot: it can hold the address
    and the token of the Plex server.
    """

    translation_key: str


class CannotConnect(PlexError):
    """The Plex server could not be reached, or it answered with an error."""

    translation_key = "cannot_connect"


class InvalidAuth(PlexError):
    """The Plex server rejected the token."""

    translation_key = "invalid_auth"


class ItemNotFound(PlexError):
    """The Plex library has no item with the given rating key."""

    translation_key = "item_not_found"


@contextmanager
def _plex_errors() -> Iterator[None]:
    """Raise the failures of PlexAPI as the errors of this module."""
    try:
        yield
    except Unauthorized as err:
        raise InvalidAuth(str(err)) from err
    except (PlexApiException, RequestException) as err:
        raise CannotConnect(str(err)) from err


def _fetch_item(plex: PlexServer, rating_key: int) -> Any:
    """Fetch a library item, telling a missing item from a Plex failure."""
    try:
        return plex.fetchItem(rating_key)
    except NotFound as err:
        raise ItemNotFound(str(err)) from err


@_plex_errors()
def check_connection(connection: PlexConnection) -> None:
    """Test that the Plex server answers and accepts the token."""
    _connect(connection)


@_plex_errors()
def get_capabilities(connection: PlexConnection) -> PlexCapabilities:
    """Retrieve Plex Pass status from the server and details from plex.tv."""
    plex = _connect(connection)

    username = None
    subscription_plan = None
    features: list[str] | str = []

    if connection.token is not None:
        try:
            account = MyPlexAccount(token=connection.token)
            username = getattr(account, "username", None)
            subscription_plan = getattr(account, "subscriptionPlan", None)
            features = getattr(account, "subscriptionFeatures", None) or []
        except (PlexApiException, RequestException) as err:
            _LOGGER.debug(
                "Plex account details are not available (%s)",
                type(err).__name__,
            )

    if isinstance(features, str):
        features = [features]

    return PlexCapabilities(
        username=username,
        plex_pass_active=getattr(plex, "myPlexSubscription", None),
        subscription_plan=subscription_plan,
        subscription_features=tuple(str(item) for item in features),
    )

@_plex_errors()
def set_webhook(connection: PlexConnection, path: str, url: str | None) -> None:
    """Keep one webhook address of a Home Assistant webhook on the Plex account.

    The address is told from the other webhooks of the account by its path,
    which stays the same when the address of Home Assistant changes. An
    address with that path which is not the given one is out of date and is
    replaced. Without an address, the webhook is removed from the account.
    """
    account = MyPlexAccount(token=connection.token)
    # Read first: PlexAPI replaces the whole list with what it is given.
    urls = account.webhooks()
    wanted = [url] if url is not None else []
    if [other for other in urls if other.endswith(path)] == wanted:
        return
    account.setWebhooks(
        [other for other in urls if not other.endswith(path)] + wanted
    )


@_plex_errors()
def search(connection: PlexConnection, media_type: str, title: str) -> dict[str, Any]:
    """Search the Plex library for media of one type by title."""
    plex = _connect(connection)
    media = []
    for item in plex.library.search(title=title, libtype=media_type):
        last_viewed_at = item.lastViewedAt
        found = {
            "type": item.type,
            "ratingKey": int(item.ratingKey),
            "title": item.title,
            "year": item.year,
            "viewCount": item.viewCount or 0,
            "lastViewedAt": (
                last_viewed_at.isoformat() if last_viewed_at is not None else None
            ),
        }
        if item.type == "season":
            found["showTitle"] = item.parentTitle
            found["seasonNumber"] = item.index
        elif item.type == "episode":
            found["showTitle"] = item.grandparentTitle
            found["seasonNumber"] = item.parentIndex
            found["episodeNumber"] = item.index
        media.append(found)
    return {"media": media}

@_plex_errors()
def mark(connection: PlexConnection, rating_key: int, status: str) -> None:
    """Mark a Plex library item as watched or unwatched."""
    plex = _connect(connection)
    method = {"watched": "markWatched", "unwatched": "markUnwatched"}[status]
    getattr(_fetch_item(plex, rating_key), method)()

# Layouts Plex names in words; the others start with their channel numbers.
_NAMED_LAYOUTS = {
    "mono": AudioChannels.MONO,
    "stereo": AudioChannels.STEREO,
    "quad": AudioChannels.SURROUND_4_0,
}


def _audio_channels(count: int | None, layout: str | None = None) -> AudioChannels | None:
    """Name the audio channels of a stream, such as 5.1.

    The layout Plex reports tells a subwoofer channel from a full-range one,
    as in 2.1 against 3.0. Without a usable layout the name follows from the
    number of channels, where six or more are taken to include a subwoofer.
    """
    names = []
    if layout:
        layout = layout.lower()
        if layout in _NAMED_LAYOUTS:
            return _NAMED_LAYOUTS[layout]
        # "5.1(side)" and the like.
        if match := re.match(r"\d+\.\d+", layout):
            names.append(match[0])
    if count:
        names.append(f"{count - 1}.1" if count >= 6 else f"{count}.0")
    for name in names:
        try:
            return AudioChannels(name)
        except ValueError:
            continue
    return None


def _media_details(item: Any) -> MediaDetails:
    """Describe the first version of an item and its selected audio stream."""
    media = next(iter(getattr(item, "media", None) or ()), None)
    if media is None:
        return MediaDetails(duration=getattr(item, "duration", None))

    part = next(iter(media.parts or ()), None)
    audio_streams = part.audioStreams() if part is not None else []
    # The stream Plex plays by default; the first one if none is marked.
    audio = next(
        (stream for stream in audio_streams if stream.selected),
        next(iter(audio_streams), None),
    )
    return MediaDetails(
        duration=media.duration or getattr(item, "duration", None),
        edition=getattr(item, "editionTitle", None),
        file=part.file if part is not None else None,
        aspect_ratio=media.aspectRatio,
        audio_channels=(
            _audio_channels(audio.channels, audio.audioChannelLayout)
            if audio is not None
            else _audio_channels(media.audioChannels)
        ),
    )


@_plex_errors()
def get_markers(connection: PlexConnection, rating_key: int) -> MediaMarkers | None:
    """Fetch the markers of a movie or an episode with cacheable metadata."""
    plex = _connect(connection)
    item = _fetch_item(plex, rating_key)
    if item.type not in ("movie", "episode"):
        return None
    item.reload(includeMarkers=True)

    is_episode = item.type == "episode"
    markers = (
        Marker(
            type=marker.type,
            final=bool(marker.final),
            start=int(marker.start),
            end=int(marker.end),
        )
        for marker in item.markers
        if marker.type in MARKER_TYPES
        and marker.start is not None
        and marker.end is not None
    )
    return MediaMarkers(
        rating_key=int(item.ratingKey),
        media_type=item.type,
        title=item.title,
        show_title=item.grandparentTitle if is_episode else None,
        season=item.parentIndex if is_episode else None,
        episode=item.index if is_episode else None,
        markers=tuple(sorted(markers, key=lambda marker: marker.start)),
        details=_media_details(item),
    )
