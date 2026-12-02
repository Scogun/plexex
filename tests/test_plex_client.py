from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from plexapi.exceptions import PlexApiException
from requests import RequestException

from custom_components.plexex import plex_client
from custom_components.plexex.models import (
    Marker,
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


def test_mark_unwatched_fetches_and_updates_item(monkeypatch, connection):
    calls = []
    item = SimpleNamespace(markUnwatched=lambda: calls.append("marked"))
    plex = SimpleNamespace(fetchItem=lambda rating_key: calls.append(rating_key) or item)
    monkeypatch.setattr(plex_client, "_connect", lambda _: plex)

    assert plex_client.mark_unwatched(connection, 456) is None
    assert calls == [456, "marked"]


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
