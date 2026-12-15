import json

import pytest
from aiohttp import FormData
from homeassistant.components.diagnostics import REDACTED
from homeassistant.const import CONF_WEBHOOK_ID
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_mock_service,
)

from custom_components.plexex.const import (
    DOMAIN,
    PLAYBACK_EVENT_TYPES,
    WEBHOOK_EVENT_TYPES,
)
from custom_components.plexex.diagnostics import async_get_config_entry_diagnostics
from custom_components.plexex.models import WebhookEvent
from custom_components.plexex.webhook import parse_webhook

from tests.common import async_setup_plexex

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


def plex_form(payload):
    """The form Plex posts: the payload as JSON, here with a poster."""
    form = FormData()
    form.add_field("payload", json.dumps(payload), content_type="application/json")
    form.add_field(
        "thumb", b"\xff\xd8\xff", filename="thumb.jpg", content_type="image/jpeg"
    )
    return form


async def post_webhook(hass, hass_client_no_auth, entry, data):
    """Send a request to the webhook address of a PlexEx entry."""
    client = await hass_client_no_auth()
    response = await client.post(
        f"/api/webhook/{entry.data[CONF_WEBHOOK_ID]}", data=data
    )
    await hass.async_block_till_done()
    return response


async def test_webhook_of_the_server_fires_an_event(
    hass, hass_client_no_auth, plex_entry, fake_plex
):
    entry = await async_setup_plexex(hass, plex_entry)
    events = async_capture_events(hass, "plexex_library_item_added")

    response = await post_webhook(
        hass, hass_client_no_auth, entry, plex_form(payload("library.new", EPISODE))
    )

    assert response.status == 200
    assert [event.data for event in events] == [
        {
            "server": entry.entry_id,
            "rating_key": 303,
            "media_type": "episode",
            "title": "Pilot",
            "show_title": "Some Show",
            "season": 1,
            "episode": 3,
            "library": "TV Shows",
            "user": "elan",
            "player_name": "Plex Web (Safari)",
        }
    ]


async def test_webhook_of_the_server_shows_on_the_webhook_event_entity(
    hass, hass_client_no_auth, plex_entry, fake_plex
):
    entry = await async_setup_plexex(hass, plex_entry)
    entity_id = er.async_get(hass).async_get_entity_id(
        "event", DOMAIN, f"{entry.entry_id}_webhook_event"
    )

    await post_webhook(
        hass,
        hass_client_no_auth,
        entry,
        plex_form(payload("media.rate", MOVIE, rating=8)),
    )

    attributes = hass.states.get(entity_id).attributes
    assert attributes["event_type"] == "media_rated"
    assert attributes["title"] == "Big Buck Bunny"
    assert attributes["rating"] == 8


@pytest.mark.parametrize(
    ("plex_event", "event_type"),
    [("library.new", "library_item_added"), ("media.scrobble", "media_watched")],
)
async def test_webhook_of_the_server_runs_an_automation(
    hass, hass_client_no_auth, plex_entry, fake_plex, plex_event, event_type
):
    entry = await async_setup_plexex(hass, plex_entry)
    calls = async_mock_service(hass, "test", "automation")
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "triggers": {"trigger": f"plexex.{event_type}"},
                "actions": {
                    "action": "test.automation",
                    "data": {
                        "event": "{{ trigger.event }}",
                        "title": "{{ trigger.title }}",
                        "library": "{{ trigger.library }}",
                    },
                },
            }
        },
    )

    await post_webhook(
        hass, hass_client_no_auth, entry, plex_form(payload(plex_event, MOVIE))
    )

    assert [call.data for call in calls] == [
        {"event": event_type, "title": "Big Buck Bunny", "library": "Movies"}
    ]


async def test_each_entry_reports_only_the_webhooks_of_its_own_server(
    hass, hass_client_no_auth, multiple_plex_entries, fake_plex
):
    first = await async_setup_plexex(hass, multiple_plex_entries[0])
    second = await async_setup_plexex(hass, multiple_plex_entries[1])
    events = async_capture_events(hass, "plexex_media_watched")
    assert first.data[CONF_WEBHOOK_ID] != second.data[CONF_WEBHOOK_ID]

    # Plex sends the webhooks of every server of the account to both addresses.
    for entry in (first, second):
        await post_webhook(
            hass, hass_client_no_auth, entry, plex_form(payload("media.scrobble", MOVIE))
        )

    assert [event.data["server"] for event in events] == [first.entry_id]


@pytest.mark.parametrize(
    "data",
    [
        None,
        {"payload": "not json"},
        {"other": "field"},
        {"payload": json.dumps(["library.new"])},
        {"payload": json.dumps(payload("media.play", MOVIE))},
    ],
)
async def test_webhook_ignores_requests_plexex_does_not_report(
    hass, hass_client_no_auth, plex_entry, fake_plex, data
):
    entry = await async_setup_plexex(hass, plex_entry)
    events = async_capture_events(hass, "*")
    await hass.async_block_till_done()
    events.clear()

    response = await post_webhook(hass, hass_client_no_auth, entry, data)

    assert response.status == 200
    assert not [e for e in events if e.event_type.startswith("plexex_")]


async def test_webhook_ignores_a_file_sent_as_the_payload(
    hass, hass_client_no_auth, plex_entry, fake_plex
):
    entry = await async_setup_plexex(hass, plex_entry)
    events = async_capture_events(hass, "plexex_library_item_added")
    form = FormData()
    form.add_field(
        "payload", json.dumps(payload("library.new", MOVIE)), filename="payload.json"
    )

    response = await post_webhook(hass, hass_client_no_auth, entry, form)

    assert response.status == 200
    assert not events


async def test_webhook_accepts_only_post(hass, hass_client_no_auth, plex_entry, fake_plex):
    entry = await async_setup_plexex(hass, plex_entry)
    client = await hass_client_no_auth()

    response = await client.get(f"/api/webhook/{entry.data[CONF_WEBHOOK_ID]}")

    assert response.status == 405


async def test_webhook_address_survives_a_reload_and_stops_with_the_entry(
    hass, hass_client_no_auth, plex_entry, fake_plex
):
    entry = await async_setup_plexex(hass, plex_entry)
    webhook_id = entry.data[CONF_WEBHOOK_ID]
    events = async_capture_events(hass, "plexex_library_item_added")
    form = lambda: plex_form(payload("library.new", MOVIE))

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.data[CONF_WEBHOOK_ID] == webhook_id
    await post_webhook(hass, hass_client_no_auth, entry, form())
    assert len(events) == 1

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    response = await post_webhook(hass, hass_client_no_auth, entry, form())

    # Home Assistant does not tell whether an address exists.
    assert response.status == 200
    assert len(events) == 1


async def test_diagnostics_hide_the_webhook_address(hass, plex_entry, fake_plex):
    entry = await async_setup_plexex(hass, plex_entry)

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)

    assert diagnostics["entry"]["data"] == {CONF_WEBHOOK_ID: REDACTED}
