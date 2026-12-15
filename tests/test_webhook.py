import pytest

from custom_components.plexex.const import PLAYBACK_EVENT_TYPES, WEBHOOK_EVENT_TYPES
from custom_components.plexex.models import WebhookEvent
from custom_components.plexex.webhook import parse_webhook

SERVER_ID = "test_plex_unique_id"


def payload(event, metadata=None, **extra):
    """A Plex webhook payload, shaped like the ones Plex documents."""
    result = {
        "event": event,
        "user": True,
        "owner": True,
        "Account": {"id": 1, "title": "elan"},
        "Server": {"title": "Office", "uuid": SERVER_ID},
        "Player": {"local": True, "title": "Plex Web (Safari)", "uuid": "abc"},
        **extra,
    }
    if metadata is not None:
        result["Metadata"] = metadata
    return result


MOVIE = {
    "librarySectionTitle": "Movies",
    "ratingKey": "101",
    "type": "movie",
    "title": "Big Buck Bunny",
}
SEASON = {
    "librarySectionTitle": "TV Shows",
    "ratingKey": "202",
    "type": "season",
    "title": "Season 2",
    "parentTitle": "Some Show",
    "index": 2,
}
EPISODE = {
    "librarySectionTitle": "TV Shows",
    "ratingKey": "303",
    "type": "episode",
    "title": "Pilot",
    "grandparentTitle": "Some Show",
    "parentIndex": 1,
    "index": "3",
}


def test_webhook_event_types_do_not_clash_with_playback_event_types():
    assert not set(WEBHOOK_EVENT_TYPES) & set(PLAYBACK_EVENT_TYPES)
    assert len(set(WEBHOOK_EVENT_TYPES)) == len(WEBHOOK_EVENT_TYPES)


@pytest.mark.parametrize(
    ("plex_event", "event_type"),
    [
        ("library.new", "library_item_added"),
        ("library.on.deck", "library_item_on_deck"),
        ("media.scrobble", "media_watched"),
    ],
)
def test_parse_webhook_describes_a_movie(plex_event, event_type):
    assert parse_webhook(payload(plex_event, MOVIE)) == WebhookEvent(
        type=event_type,
        server_id=SERVER_ID,
        data={
            "rating_key": 101,
            "media_type": "movie",
            "title": "Big Buck Bunny",
            "show_title": None,
            "season": None,
            "episode": None,
            "library": "Movies",
            "user": "elan",
            "player_name": "Plex Web (Safari)",
        },
    )


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        (SEASON, {"show_title": "Some Show", "season": 2, "episode": None}),
        (EPISODE, {"show_title": "Some Show", "season": 1, "episode": 3}),
    ],
)
def test_parse_webhook_places_seasons_and_episodes_in_their_show(metadata, expected):
    event = parse_webhook(payload("library.new", metadata))

    assert event.data | expected == event.data
    assert event.data["media_type"] == metadata["type"]


def test_parse_webhook_reports_the_rating_of_a_rated_item():
    event = parse_webhook(payload("media.rate", MOVIE, rating=8))

    assert event.type == "media_rated"
    assert event.data["rating"] == 8
    assert event.data["rating_key"] == 101


@pytest.mark.parametrize(
    ("plex_event", "event_type"),
    [
        ("admin.database.backup", "database_backup_completed"),
        ("admin.database.corrupted", "database_corrupted"),
        ("device.new", "device_added"),
    ],
)
def test_parse_webhook_reports_server_events_without_media(plex_event, event_type):
    event = parse_webhook(
        {"event": plex_event, "Server": {"title": "Office", "uuid": SERVER_ID}}
    )

    assert event == WebhookEvent(type=event_type, server_id=SERVER_ID, data={})


@pytest.mark.parametrize(
    "plex_event",
    ["media.play", "media.pause", "media.resume", "media.stop", "playback.started"],
)
def test_parse_webhook_leaves_playback_to_the_media_players(plex_event):
    assert parse_webhook(payload(plex_event, MOVIE)) is None


@pytest.mark.parametrize(
    "not_a_payload",
    [None, [], "library.new", {}, {"event": None}, {"event": ["library.new"]}],
)
def test_parse_webhook_ignores_what_is_not_a_plex_payload(not_a_payload):
    assert parse_webhook(not_a_payload) is None


def test_parse_webhook_tolerates_missing_and_malformed_sections():
    event = parse_webhook(
        {
            "event": "library.new",
            "Server": "Office",
            "Account": None,
            "Metadata": {"type": "movie", "ratingKey": "101", "title": "Big Buck Bunny"},
        }
    )

    assert event.server_id is None
    assert event.data == {
        "rating_key": 101,
        "media_type": "movie",
        "title": "Big Buck Bunny",
        "show_title": None,
        "season": None,
        "episode": None,
        "library": None,
    }


@pytest.mark.parametrize(
    "metadata",
    [
        {"type": "movie", "title": "Big Buck Bunny"},
        {"type": "movie", "title": "Big Buck Bunny", "ratingKey": "not-a-number"},
        {"ratingKey": "101", "title": "Big Buck Bunny"},
        {"ratingKey": "101", "type": "movie"},
    ],
)
def test_parse_webhook_ignores_metadata_that_is_not_a_library_item(metadata):
    assert parse_webhook(payload("library.new", metadata)) is None
