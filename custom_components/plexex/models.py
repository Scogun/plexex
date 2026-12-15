"""PlexEx data models."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry

from .const import MARKER_KIND_FINAL_CREDITS, MARKER_TYPE_CREDITS

if TYPE_CHECKING:
    from .coordinator import PlexCapabilitiesCoordinator
    from .playback import PlexPlaybackMonitor


@dataclass
class WebhookStatus:
    """What became of the webhook address of a loaded PlexEx config entry."""

    # Whether the address is on the Plex account, which makes Plex send.
    added: bool = False
    # Why the last attempt to add it failed, if it did.
    failure: str | None = None


@dataclass
class PlexExData:
    """What a loaded PlexEx config entry keeps while it runs."""

    coordinator: PlexCapabilitiesCoordinator
    # Also asked by actions what a player is playing.
    monitor: PlexPlaybackMonitor
    webhook: WebhookStatus = field(default_factory=WebhookStatus)


type PlexExConfigEntry = ConfigEntry[PlexExData]


@dataclass(frozen=True)
class PlexConnection:
    """Connection settings taken from the official Plex config entry."""

    url: str
    token: str | None
    verify_ssl: bool = True


@dataclass(frozen=True)
class PlexCapabilities:
    """Plex Pass status of a server and details of its Plex account."""

    username: str | None
    plex_pass_active: bool | None
    subscription_plan: str | None
    subscription_features: tuple[str, ...]


@dataclass(frozen=True)
class Marker:
    """One Plex marker of a movie or an episode. Offsets are milliseconds."""

    type: str
    final: bool
    start: int
    end: int

    @property
    def kind(self) -> str:
        """Return the marker type, telling final credits from other credits."""
        if self.type == MARKER_TYPE_CREDITS and self.final:
            return MARKER_KIND_FINAL_CREDITS
        return self.type


@dataclass(frozen=True)
class WebhookEvent:
    """One Plex webhook that PlexEx reports as an event."""

    type: str
    server_id: str | None
    data: dict[str, Any]


class AudioChannels(StrEnum):
    """Audio channel layouts, named by full-range and subwoofer channels."""

    MONO = "1.0"
    STEREO = "2.0"
    STEREO_LFE = "2.1"
    SURROUND_3_0 = "3.0"
    SURROUND_3_1 = "3.1"
    SURROUND_4_0 = "4.0"
    SURROUND_4_1 = "4.1"
    SURROUND_5_0 = "5.0"
    SURROUND_5_1 = "5.1"
    SURROUND_6_0 = "6.0"
    SURROUND_6_1 = "6.1"
    SURROUND_7_0 = "7.0"
    SURROUND_7_1 = "7.1"


@dataclass(frozen=True)
class MediaDetails:
    """Technical details of a movie or an episode, as stored in the library.

    They describe the first version of the item and its selected audio
    stream, not what a transcode delivers to the player.
    """

    duration: int | None = None
    edition: str | None = None
    file: str | None = None
    aspect_ratio: float | None = None
    audio_channels: AudioChannels | None = None


@dataclass(frozen=True)
class MediaItem:
    """A library item, with the metadata events report."""

    rating_key: int
    media_type: str
    title: str
    show_title: str | None
    season: int | None
    episode: int | None

    def event_data(self) -> dict[str, Any]:
        """Describe the item in the data of an event."""
        return {
            "rating_key": self.rating_key,
            "media_type": self.media_type,
            "title": self.title,
            "show_title": self.show_title,
            "season": self.season,
            "episode": self.episode,
        }


@dataclass(frozen=True)
class MediaMarkers(MediaItem):
    """Markers of a movie or an episode, with the metadata events report."""

    markers: tuple[Marker, ...]
    details: MediaDetails = MediaDetails()
