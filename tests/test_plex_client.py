from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from homeassistant.helpers.json import json_dumps
from plexapi.exceptions import NotFound, PlexApiException, Unauthorized
from requests import RequestException

from custom_components.plexex import plex_client
from custom_components.plexex.models import (
    AudioChannels,
    Marker,
    MediaDetails,
    MediaMarkers,
    PlexCapabilities,
    PlexConnection,
)


@pytest.fixture
def connection():
    return PlexConnection(
        url="https://plex.example:32400",
        token="plex-token",
        verify_ssl=True,
    )


def test_connect_uses_default_tls_verification_for_https(
    monkeypatch, connection
):
    calls = []
    monkeypatch.setattr(
        plex_client,
        "PlexServer",
        lambda url, token, session: calls.append((url, token, session)) or "plex",
    )

    assert plex_client._connect(connection) == "plex"
    assert calls == [(connection.url, connection.token, None)]


def test_connect_disables_tls_verification_only_when_configured(
    monkeypatch, connection
):
    sessions = []

    class FakeSession:
        verify = True

    def create_session():
        session = FakeSession()
        sessions.append(session)
        return session

    calls = []
    monkeypatch.setattr(plex_client, "Session", create_session)
    monkeypatch.setattr(
        plex_client,
        "PlexServer",
        lambda url, token, session: calls.append((url, token, session)) or "plex",
    )

    plex_client._connect(
        PlexConnection(connection.url, connection.token, verify_ssl=False)
    )

    assert len(sessions) == 1
    assert sessions[0].verify is False
    assert calls == [(connection.url, connection.token, sessions[0])]


def test_connect_does_not_create_session_for_http(monkeypatch):
    calls = []
    monkeypatch.setattr(
        plex_client,
        "PlexServer",
        lambda url, token, session: calls.append((url, token, session)) or "plex",
    )
    monkeypatch.setattr(
        plex_client,
        "Session",
        lambda: pytest.fail("HTTP connection should not create a requests session"),
    )

    connection = PlexConnection("http://plex.example:32400", None, verify_ssl=False)
    plex_client._connect(connection)

    assert calls == [(connection.url, None, None)]


def test_check_connection_connects_to_the_server(monkeypatch, connection):
    connected = []
    monkeypatch.setattr(plex_client, "_connect", connected.append)

    plex_client.check_connection(connection)

    assert connected == [connection]


PLEX_FAILURES = [
    (RequestException("connection refused"), plex_client.CannotConnect),
    (PlexApiException("bad request"), plex_client.CannotConnect),
    (Unauthorized("401 unauthorized"), plex_client.InvalidAuth),
]


@pytest.mark.parametrize(("error", "expected"), PLEX_FAILURES)
def test_check_connection_tells_a_rejected_token_from_an_unreachable_server(
    monkeypatch, connection, error, expected
):
    def fail(_):
        raise error

    monkeypatch.setattr(plex_client, "_connect", fail)

    with pytest.raises(expected):
        plex_client.check_connection(connection)


def test_get_capabilities_returns_account_and_server_details(
    monkeypatch, connection
):
    plex = SimpleNamespace(myPlexSubscription=True)
    account = SimpleNamespace(
        username="alice",
        subscriptionPlan="plex-pass",
        subscriptionFeatures=["skip-intros", "downloads"],
    )
    monkeypatch.setattr(plex_client, "_connect", lambda _: plex)
    monkeypatch.setattr(plex_client, "MyPlexAccount", lambda **kwargs: account)

    assert plex_client.get_capabilities(connection) == PlexCapabilities(
        username="alice",
        plex_pass_active=True,
        subscription_plan="plex-pass",
        subscription_features=("skip-intros", "downloads"),
    )


@pytest.mark.parametrize(
    "account_error",
    [PlexApiException("offline"), RequestException("offline")],
)
def test_get_capabilities_keeps_server_status_when_account_lookup_fails(
    monkeypatch, connection, account_error
):
    monkeypatch.setattr(
        plex_client, "_connect", lambda _: SimpleNamespace(myPlexSubscription=False)
    )
    def raise_account_error(**kwargs):
        raise account_error

    monkeypatch.setattr(plex_client, "MyPlexAccount", raise_account_error)

    assert plex_client.get_capabilities(connection) == PlexCapabilities(
        username=None,
        plex_pass_active=False,
        subscription_plan=None,
        subscription_features=(),
    )


def test_get_capabilities_skips_account_lookup_without_token(monkeypatch):
    monkeypatch.setattr(
        plex_client, "_connect", lambda _: SimpleNamespace(myPlexSubscription=None)
    )
    monkeypatch.setattr(
        plex_client,
        "MyPlexAccount",
        lambda **kwargs: pytest.fail("Account lookup requires a token"),
    )

    assert plex_client.get_capabilities(
        PlexConnection("http://plex.example:32400", None)
    ) == PlexCapabilities(None, None, None, ())


def test_get_capabilities_normalizes_string_feature(monkeypatch, connection):
    monkeypatch.setattr(
        plex_client, "_connect", lambda _: SimpleNamespace(myPlexSubscription=True)
    )
    monkeypatch.setattr(
        plex_client,
        "MyPlexAccount",
        lambda **kwargs: SimpleNamespace(
            username=None,
            subscriptionPlan=None,
            subscriptionFeatures="skip-intros",
        ),
    )

    assert plex_client.get_capabilities(connection).subscription_features == (
        "skip-intros",
    )


def test_search_serializes_items_and_type_specific_fields(monkeypatch, connection):
    viewed_at = datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc)
    items = [
        SimpleNamespace(
            type="movie",
            ratingKey="101",
            title="A Movie",
            year=2025,
            viewCount=None,
            lastViewedAt=viewed_at,
        ),
        SimpleNamespace(
            type="season",
            ratingKey="202",
            title="Season 1",
            year=2024,
            viewCount=1,
            lastViewedAt=None,
            parentTitle="A Show",
            index=1,
        ),
        SimpleNamespace(
            type="episode",
            ratingKey="303",
            title="Pilot",
            year=2024,
            viewCount=2,
            lastViewedAt=None,
            grandparentTitle="A Show",
            parentIndex=1,
            index=1,
        ),
    ]
    search_calls = []
    plex = SimpleNamespace(
        library=SimpleNamespace(
            search=lambda **kwargs: search_calls.append(kwargs) or items
        )
    )
    monkeypatch.setattr(plex_client, "_connect", lambda _: plex)

    result = plex_client.search(connection, "episode", "Pilot")

    assert search_calls == [{"title": "Pilot", "libtype": "episode"}]
    assert result == {
        "media": [
            {
                "type": "movie",
                "ratingKey": 101,
                "title": "A Movie",
                "year": 2025,
                "viewCount": 0,
                "lastViewedAt": viewed_at.isoformat(),
            },
            {
                "type": "season",
                "ratingKey": 202,
                "title": "Season 1",
                "year": 2024,
                "viewCount": 1,
                "lastViewedAt": None,
                "showTitle": "A Show",
                "seasonNumber": 1,
            },
            {
                "type": "episode",
                "ratingKey": 303,
                "title": "Pilot",
                "year": 2024,
                "viewCount": 2,
                "lastViewedAt": None,
                "showTitle": "A Show",
                "seasonNumber": 1,
                "episodeNumber": 1,
            },
        ]
    }


def test_search_returns_empty_media_list(monkeypatch, connection):
    plex = SimpleNamespace(library=SimpleNamespace(search=lambda **kwargs: []))
    monkeypatch.setattr(plex_client, "_connect", lambda _: plex)

    assert plex_client.search(connection, "movie", "No match") == {"media": []}


def test_mark_watched_fetches_and_updates_item(monkeypatch, connection):
    calls = []
    item = SimpleNamespace(markWatched=lambda: calls.append("marked"))
    plex = SimpleNamespace(fetchItem=lambda rating_key: calls.append(rating_key) or item)
    monkeypatch.setattr(plex_client, "_connect", lambda _: plex)

    assert plex_client.mark(connection, 456, "watched") is None
    assert calls == [456, "marked"]


@pytest.mark.parametrize("call", [
    lambda connection: plex_client.mark(connection, 456, "watched"),
    lambda connection: plex_client.get_markers(connection, 456),
])
def test_an_unknown_rating_key_is_told_from_a_plex_failure(
    monkeypatch, connection, call
):
    def fetch_item(rating_key):
        raise NotFound("(404) not_found")

    plex = SimpleNamespace(fetchItem=fetch_item)
    monkeypatch.setattr(plex_client, "_connect", lambda _: plex)

    with pytest.raises(plex_client.ItemNotFound):
        call(connection)


@pytest.mark.parametrize("call", [
    lambda connection: plex_client.search(connection, "movie", "Arrival"),
    lambda connection: plex_client.mark(connection, 456, "watched"),
    lambda connection: plex_client.get_markers(connection, 456),
    plex_client.get_capabilities,
])
@pytest.mark.parametrize(("error", "expected"), PLEX_FAILURES)
def test_requests_raise_plex_failures_as_client_errors(
    monkeypatch, connection, call, error, expected
):
    def fail(_):
        raise error

    monkeypatch.setattr(plex_client, "_connect", fail)

    with pytest.raises(expected):
        call(connection)


@pytest.mark.parametrize("unsupported_type", ["show", "season", "artist"])
def test_get_markers_returns_none_for_unsupported_item_type(
    monkeypatch, connection, unsupported_type
):
    item = SimpleNamespace(type=unsupported_type, reload=lambda **kwargs: pytest.fail())
    monkeypatch.setattr(
        plex_client, "_connect", lambda _: SimpleNamespace(fetchItem=lambda _: item)
    )

    assert plex_client.get_markers(connection, 123) is None


def test_get_markers_filters_and_sorts_movie_markers(monkeypatch, connection):
    markers = [
        SimpleNamespace(type="credits", final=True, start=30_000, end=40_000),
        SimpleNamespace(type="intro", final=False, start=5_000, end=9_000),
        SimpleNamespace(type="unknown", final=False, start=1_000, end=2_000),
        SimpleNamespace(type="commercial", final=False, start=None, end=2_000),
        SimpleNamespace(type="credits", final=False, start=20_000, end=None),
    ]
    item = SimpleNamespace(
        type="movie",
        ratingKey="123",
        title="A Movie",
        markers=markers,
        reload=lambda **kwargs: calls.append(kwargs),
    )
    calls = []
    monkeypatch.setattr(
        plex_client, "_connect", lambda _: SimpleNamespace(fetchItem=lambda _: item)
    )

    result = plex_client.get_markers(connection, 123)

    assert calls == [{"includeMarkers": True}]
    assert result == MediaMarkers(
        rating_key=123,
        media_type="movie",
        title="A Movie",
        show_title=None,
        season=None,
        episode=None,
        markers=(
            Marker("intro", False, 5_000, 9_000),
            Marker("credits", True, 30_000, 40_000),
        ),
    )


def test_get_markers_includes_episode_metadata(monkeypatch, connection):
    item = SimpleNamespace(
        type="episode",
        ratingKey=789,
        title="Pilot",
        grandparentTitle="A Show",
        parentIndex=2,
        index=3,
        markers=[
            SimpleNamespace(type="commercial", final=False, start=50, end=100)
        ],
        reload=lambda **kwargs: None,
    )
    monkeypatch.setattr(
        plex_client, "_connect", lambda _: SimpleNamespace(fetchItem=lambda _: item)
    )

    assert plex_client.get_markers(connection, 789) == MediaMarkers(
        rating_key=789,
        media_type="episode",
        title="Pilot",
        show_title="A Show",
        season=2,
        episode=3,
        markers=(Marker("commercial", False, 50, 100),),
    )



def _video_item(media, **attributes):
    """Return a movie the way PlexAPI describes it, without markers."""
    return SimpleNamespace(
        type="movie",
        ratingKey=123,
        title="A Movie",
        markers=[],
        media=media,
        reload=lambda **kwargs: None,
        **attributes,
    )


def _audio(channels, layout=None, selected=False):
    return SimpleNamespace(
        channels=channels, audioChannelLayout=layout, selected=selected
    )


def _media(streams, **attributes):
    part = SimpleNamespace(
        file="/media/movies/A Movie (2024).mkv", audioStreams=lambda: streams
    )
    return SimpleNamespace(
        **{
            "duration": 7_200_000,
            "aspectRatio": 2.35,
            "audioChannels": 2,
            "parts": [part],
            **attributes,
        }
    )


def _details(monkeypatch, connection, item):
    monkeypatch.setattr(
        plex_client, "_connect", lambda _: SimpleNamespace(fetchItem=lambda _: item)
    )
    return plex_client.get_markers(connection, 123).details


def test_get_markers_describes_the_first_version_and_selected_audio(
    monkeypatch, connection
):
    streams = [_audio(2, "stereo"), _audio(8, "7.1", selected=True)]
    item = _video_item(
        [_media(streams), _media([], aspectRatio=1.78)],
        duration=7_100_000,
        editionTitle="Director's Cut",
    )

    assert _details(monkeypatch, connection, item) == MediaDetails(
        duration=7_200_000,
        edition="Director's Cut",
        file="/media/movies/A Movie (2024).mkv",
        aspect_ratio=2.35,
        audio_channels=AudioChannels.SURROUND_7_1,
    )


def test_get_markers_uses_the_first_audio_stream_when_none_is_selected(
    monkeypatch, connection
):
    streams = [_audio(3, "2.1"), _audio(2, "stereo")]

    details = _details(monkeypatch, connection, _video_item([_media(streams)]))

    assert details.audio_channels is AudioChannels.STEREO_LFE
    assert details.edition is None


def test_get_markers_falls_back_to_the_version_without_audio_streams(
    monkeypatch, connection
):
    details = _details(monkeypatch, connection, _video_item([_media([])]))

    assert details.audio_channels is AudioChannels.STEREO


def test_get_markers_without_a_version_only_knows_the_duration(
    monkeypatch, connection
):
    details = _details(monkeypatch, connection, _video_item([], duration=5_000))

    assert details == MediaDetails(duration=5_000)


@pytest.mark.parametrize(
    ("count", "layout", "expected"),
    [
        # The layout tells a subwoofer channel from a full-range one.
        (3, "2.1", AudioChannels.STEREO_LFE),
        (3, "3.0", AudioChannels.SURROUND_3_0),
        (6, "5.1(side)", AudioChannels.SURROUND_5_1),
        (6, "6.0", AudioChannels.SURROUND_6_0),
        (8, "7.1(wide)", AudioChannels.SURROUND_7_1),
        (1, "mono", AudioChannels.MONO),
        (2, "Stereo", AudioChannels.STEREO),
        (4, "quad", AudioChannels.SURROUND_4_0),
        (None, "5.1", AudioChannels.SURROUND_5_1),
        # Without a usable layout the number of channels decides.
        (1, None, AudioChannels.MONO),
        (2, None, AudioChannels.STEREO),
        (3, None, AudioChannels.SURROUND_3_0),
        (6, None, AudioChannels.SURROUND_5_1),
        (7, None, AudioChannels.SURROUND_6_1),
        (8, None, AudioChannels.SURROUND_7_1),
        (6, "hexagonal", AudioChannels.SURROUND_5_1),
        (8, "22.2", AudioChannels.SURROUND_7_1),
        # Nothing PlexEx has a name for.
        (12, None, None),
        (None, "22.2", None),
        (None, None, None),
        (0, None, None),
    ],
)
def test_audio_channels_are_named_from_the_layout_or_the_count(
    count, layout, expected
):
    assert plex_client._audio_channels(count, layout) is expected


def test_audio_channels_are_reported_as_their_name():
    """Events and templates see the plain value, such as "5.1"."""
    assert AudioChannels.SURROUND_5_1 == "5.1"
    assert f"{AudioChannels.STEREO_LFE}" == "2.1"
    assert json_dumps({"audio_channels": AudioChannels.STEREO}) == (
        '{"audio_channels":"2.0"}'
    )


WEBHOOK_PATH = "/api/webhook/abc123"
WEBHOOK_URL = f"http://homeassistant.local:8123{WEBHOOK_PATH}"
OTHER_URL = "https://tautulli.example/api/webhook/other"


class FakeAccount:
    """A Plex account that keeps a list of webhook addresses."""

    def __init__(self, urls):
        self.urls = list(urls)
        self.written = 0

    def webhooks(self):
        return list(self.urls)

    def setWebhooks(self, urls):
        self.urls = list(urls)
        self.written += 1


def _set_webhook(monkeypatch, connection, urls, url):
    """Run set_webhook against an account that has the given addresses."""
    account = FakeAccount(urls)
    tokens = []

    def sign_in(token):
        tokens.append(token)
        return account

    monkeypatch.setattr(plex_client, "MyPlexAccount", sign_in)
    plex_client.set_webhook(connection, WEBHOOK_PATH, url)
    assert tokens == ["plex-token"]
    return account


@pytest.mark.parametrize(
    ("urls", "url", "expected"),
    [
        # Added next to the webhooks of other tools.
        ([], WEBHOOK_URL, [WEBHOOK_URL]),
        ([OTHER_URL], WEBHOOK_URL, [OTHER_URL, WEBHOOK_URL]),
        # An address Home Assistant no longer has is replaced.
        (
            [f"http://192.168.1.5:8123{WEBHOOK_PATH}", OTHER_URL],
            WEBHOOK_URL,
            [OTHER_URL, WEBHOOK_URL],
        ),
        # Removed, leaving the others.
        ([WEBHOOK_URL, OTHER_URL], None, [OTHER_URL]),
        ([WEBHOOK_URL], None, []),
    ],
)
def test_set_webhook_changes_only_its_own_address(
    monkeypatch, connection, urls, url, expected
):
    account = _set_webhook(monkeypatch, connection, urls, url)

    assert account.urls == expected
    assert account.written == 1


@pytest.mark.parametrize(
    ("urls", "url"),
    [
        ([WEBHOOK_URL, OTHER_URL], WEBHOOK_URL),
        ([OTHER_URL], None),
        ([], None),
    ],
)
def test_set_webhook_writes_nothing_when_the_account_is_up_to_date(
    monkeypatch, connection, urls, url
):
    account = _set_webhook(monkeypatch, connection, urls, url)

    assert account.urls == urls
    assert account.written == 0


@pytest.mark.parametrize(("error", "expected"), PLEX_FAILURES)
def test_set_webhook_tells_a_rejected_token_from_an_unreachable_account(
    monkeypatch, connection, error, expected
):
    def raise_error(token):
        raise error

    monkeypatch.setattr(plex_client, "MyPlexAccount", raise_error)

    with pytest.raises(expected):
        plex_client.set_webhook(connection, WEBHOOK_PATH, WEBHOOK_URL)
