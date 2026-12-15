# PlexEx

PlexEx extends an existing Plex Media Server connection with automation actions and a Plex Pass status sensor:

- `plexex.search` — search the library for movies, shows, seasons, or episodes by title or title fragment.
- `plexex.mark` — mark a library item as watched or unwatched using its Plex `ratingKey`.
- `plexex.skip_marker` — seek a Plex player past the intro, credits, or commercial break it is playing.
- A diagnostic binary sensor that reports whether the Plex account has an active Plex Pass subscription.
- A **Playback event** event entity that reports when playback of a movie or an episode enters or leaves a Plex marker: intro, credits, final credits, or commercial. There is one entity for the whole server and one for each Plex player. Each event type is also fired as a Home Assistant event, for example `plexex_final_credits_started`.
- Automation triggers for the same events, such as `plexex.final_credits_started`, each with its own target players and a before/after offset.
- Events and triggers for a player starting or stopping a movie or an episode, with media details such as audio channels, aspect ratio and edition.
- A **Webhook event** entity, bus events and triggers for what Plex reports through its webhooks: a new library item, an item watched or rated, a database backup, and more. PlexEx sets the webhook up by itself. This needs Plex Pass.

PlexEx reuses the URL and token stored by the official Home Assistant Plex integration. It does not ask for Plex credentials again.

## Use cases

- **Bring the lights up at the credits.** Start an automation when the final credits begin, or a few seconds before with a trigger offset, and dim the lights again when a new item starts. See [Triggers with an offset](#triggers-with-an-offset).
- **Skip intros, credits and commercials.** Skip them automatically on every player, or from a button or a remote. See [Skip intros automatically](#example-skip-intros-automatically).
- **Set the room for a movie.** Dim the lights and close the blinds when a player starts a movie, and undo it when playback has stopped for a while. See [Playback started and stopped](#playback-started-and-stopped).
- **Match the equipment to the media.** Use the audio channels, the aspect ratio or the edition of what is playing to pick a sound mode or a screen format. See [Media details](#media-details).
- **Reset the watched state.** Find movies or episodes by title and mark them as unwatched before watching them again, or mark them as watched from an automation. See [Search and mark all matching movies as unwatched](#example-search-and-mark-all-matching-movies-as-unwatched).
- **Announce new arrivals.** Send a notification when a movie or a new season is added to the library. See [Notify about a new movie](#example-notify-about-a-new-movie).
- **Keep an eye on the server.** Get told when Plex finds its database corrupted, or when a new device reaches the server. See [Plex webhook events](#plex-webhook-events).
- **Act only on one room.** Follow a single player or all of them, so an automation runs for the living room and not for a phone. See [React to one player](#react-to-one-player).

## Requirements

- Home Assistant 2026.11 or newer.
- The official **Plex Media Server** integration configured with the server.
- For [Plex webhook events](#plex-webhook-events) only: a Plex Pass, and a server the official integration signed in to with a token.

## Installation

<!-- ### Install from the Home Assistant Marketplace catalog

1. Open **Settings → Marketplace**.
2. Search for **PlexEx**.
3. Open the PlexEx repository page and select **Install**.
4. Complete the integration setup by selecting the existing official Plex server. -->

### Install as a custom repository

Use these steps while PlexEx is not yet available in the default Marketplace catalog.

1. Open **Settings → Marketplace**.
2. Select **Add from link** in the upper-right corner.
3. In **GitHub link**, enter:
   ```text
   https://github.com/Scogun/plexex
   ```
4. Select **Add**. If Home Assistant asks for the content type, choose **Integration** and confirm.
5. Open the added **PlexEx** repository and select **Install**.
6. Complete the integration setup by selecting the existing official Plex server.

Adding a custom repository requires connecting a GitHub account to the Marketplace. Home Assistant uses this connection to read the public GitHub repository.

### Configure PlexEx

After installation, add PlexEx from **Settings → Devices & services → Add integration → PlexEx**. The setup asks for one thing:

| Field | Description |
|---|---|
| **Plex server** | The server to add PlexEx to. The list shows the servers of the official Plex integration that PlexEx does not use yet. |

PlexEx does not ask for an address or a token. It uses the connection the official Plex integration keeps for the server, so a change made there, such as a new address or a renewed token, applies to PlexEx too. There is nothing to configure after the setup.

Before it adds the server, PlexEx connects to it. If that fails, the form is shown again with one of these errors, and you can try again or select another server:

| Error | What to do |
|---|---|
| PlexEx could not connect to this Plex server | Check that the Plex server is running and that Home Assistant can reach it at the address the official Plex integration uses. |
| The Plex server rejected the token | Re-authenticate the server in the official Plex integration, then try again. |
| Unexpected error | Look in the Home Assistant log for the details. |

The setup stops with a message instead of the form in two cases: when the official Plex integration has no server yet (add the server there first), and when every server already has a PlexEx entry.

Add one PlexEx config entry for each Plex server you want to use.

## Actions

### `plexex.search`

Searches the Plex library for media of one type by full or partial title.

```yaml
action: plexex.search
data:
  type: episode
  title: Pilot
response_variable: result
```

| Field | Required | Description |
|---|---|---|
| `type` | Yes | `movie`, `show`, `season`, or `episode` |
| `title` | Yes | Full or partial title of the item itself. For a season or an episode this is its own title, not the title of the show |
| `server` | No | PlexEx connection, see [Multiple Plex servers](#multiple-plex-servers) |

The action returns structured response data and can be used with `response_variable`:

```yaml
media:
  - type: episode
    ratingKey: 23456
    title: Pilot
    year: 2008
    viewCount: 1
    lastViewedAt: "2025-12-25T20:15:00"
    showTitle: Breaking Bad
    seasonNumber: 1
    episodeNumber: 1
```

| Field | Type | Description |
|---|---|---|
| `type` | String | `movie`, `show`, `season`, or `episode` |
| `ratingKey` | Integer | Plex library item identifier |
| `title` | String | Title of the item |
| `year` | Integer or null | Release year |
| `viewCount` | Integer | Number of times watched |
| `lastViewedAt` | String or null | Last viewed timestamp |
| `showTitle` | String | Title of the show; seasons and episodes only |
| `seasonNumber` | Integer | Season number; seasons and episodes only |
| `episodeNumber` | Integer | Episode number; episodes only |

### `plexex.mark`

Marks a Plex library item as watched or unwatched.

```yaml
action: plexex.mark
data:
  rating_key: 12345
  status: unwatched
```

Use the integer `ratingKey` returned by `plexex.search`.
The supported statuses are `watched` and `unwatched`.

### Example: Search and mark all matching movies as unwatched

```yaml
alias: Mark matching Plex movies as unwatched
fields:
  title:
    name: Movie title
    required: true
    selector:
      text:

sequence:
  - action: plexex.search
    data:
      type: movie
      title: "{{ title }}"
    response_variable: result

  - repeat:
      for_each: "{{ result.media }}"
      sequence:
        - action: plexex.mark
          data:
            rating_key: "{{ repeat.item.ratingKey }}"
            status: unwatched
```

### `plexex.skip_marker`

Seeks a Plex player to the end of the marker it is playing right now: an intro, credits, or a commercial break.

```yaml
action: plexex.skip_marker
data:
  entity_id: media_player.plex_plex_for_apple_tv_living_room
```

| Field | Required | Description |
|---|---|---|
| `entity_id` | Yes | Media player created by the official Plex integration |
| `markers` | No | Kinds of markers to skip: `intro`, `credits`, `final_credits`, `commercial`. Any marker is skipped when empty |

The action fails if the player is not inside a marker (or not inside one of the selected kinds), so it is safe to call from a button. The seek itself is done by the official Plex integration through `media_player.media_seek`, so the player has to support remote seeking. Support varies by Plex app; see [Supported Plex servers and players](#supported-plex-servers-and-players).

Skipping the final credits seeks to their end, which is usually the end of the item.

This action has no `server` field: PlexEx finds the server from the media player.

### Example: Skip intros automatically

This automation skips every intro on every player. The trigger is the PlexEx bus event, which carries the player's entity ID:

```yaml
alias: Skip Plex intros
triggers:
  - trigger: event
    event_type: plexex_intro_started
actions:
  - action: plexex.skip_marker
    data:
      entity_id: "{{ trigger.event.data.player_id }}"
      markers:
        - intro
```

## Multiple Plex servers

If multiple PlexEx entries are configured, select the connection in the action's **Server** field. In YAML, `server` is the PlexEx config entry ID selected by the action selector:

```yaml
action: plexex.search
data:
  type: movie
  title: Interstellar
  server: YOUR_PLEXEX_CONFIG_ENTRY_ID
response_variable: result
```

The same optional `server` field is available for `plexex.search` and `plexex.mark`. Leave it empty if only one PlexEx connection is configured.

The [webhook triggers](#webhook-triggers) have a `server` field too. There it narrows a trigger to one server; left empty, the trigger follows every server.

## Plex Pass sensor

Each PlexEx config entry creates a diagnostic binary sensor named **Plex Pass**. It is on when the Plex server reports an active Plex Pass; this is read from the server itself. Its attributes include the Plex username, subscription plan, and subscription features. These come from plex.tv using the server's token and are empty when the token cannot be used there, for example on a local server without a token. Everything is refreshed hourly; see [Data updates](#data-updates).

## Playback marker triggers

PlexEx listens for state updates from media players created by the official Plex integration. When a movie or an episode starts playing, it fetches and caches the item's markers. Between position updates, it estimates playback locally from `media_position` and `media_position_updated_at` and checks the estimate once per second; it does not poll Plex sessions. When the estimated position moves into or out of a marker, it fires a Home Assistant event and updates the PlexEx **Playback event** entity. [Data updates](#data-updates) has the details.

Markers are created by Plex itself when it analyzes the library (intro and credits detection are Plex Pass features). PlexEx does not guess: an item without markers produces no events.

The **Playback event** entities are unavailable while the official Plex integration is not loaded for the server, for example while it is disabled or being reloaded. No playback events can arrive during that time.

### Event types

| Event type | Fires when playback |
|---|---|
| `intro_started` | enters an intro |
| `intro_ended` | plays past the end of an intro |
| `credits_started` | enters credits that are not the final ones, for example before a post-credits scene |
| `credits_ended` | plays past the end of those credits |
| `final_credits_started` | enters the final credits (the marker Plex flags with `final="1"`) |
| `final_credits_ended` | plays past the end of the final credits |
| `commercial_started` | enters a commercial break of a recording |
| `commercial_ended` | plays past the end of a commercial break |

The automation editor and the entity's history show these as readable names, for example **Intro started**; YAML uses the event types above.

A credits marker is reported either as `credits_*` or as `final_credits_*`, never both. To react to any credits, list both event types in the trigger. Final credits usually run to the end of the item, so `final_credits_ended` is rare: stopping playback is not reported as an end.

### React to one player

PlexEx adds a **Playback event** entity to the device of every media player created by the official Plex integration, for example `event.plex_plex_for_apple_tv_living_room_playback_event`. It only receives events from that player. In the automation editor, choose the **Event received** trigger, target the player's device (or its **Playback event** entity), and select `final_credits_started`:

```yaml
triggers:
  - trigger: event.received
    target:
      device_id: YOUR_PLEX_PLAYER_DEVICE_ID
    options:
      event_type:
        - final_credits_started
```

Entities follow the official Plex integration: a new player gets its entity when Plex creates its media player, and the entity is removed together with the media player. Plex Web and other transient players share a single **Plex Client Service** device, so their entities are added to the PlexEx server device instead and carry the player's name.

### React to any player

The **Playback event** entity on the PlexEx server device receives events from every player of that server. Target the PlexEx device to use it:

```yaml
triggers:
  - trigger: event.received
    target:
      device_id: YOUR_PLEXEX_DEVICE_ID
    options:
      event_type:
        - final_credits_started
```

Every event type is also fired on the Home Assistant event bus with the `plexex_` prefix, for example `plexex_intro_started`.

### Event data

| Field | Description |
|---|---|
| `server` | PlexEx config entry ID (bus event only) |
| `rating_key` | Plex library item identifier |
| `media_type` | `movie` or `episode` |
| `title` | Movie or episode title |
| `show_title`, `season`, `episode` | Show name, season number, and episode number; `null` for movies |
| `marker_type` | Plex marker type: `intro`, `credits`, or `commercial` |
| `final` | `true` for the final credits marker |
| `marker_start`, `marker_end` | Marker boundaries in milliseconds |
| `view_offset` | Estimated playback position in milliseconds when the event fired |
| `user` | Plex username |
| `player_name` | Player name |
| `player_id` | Entity ID of the Plex media player |

To filter a bus event by player, match on `player_id`:

```yaml
triggers:
  - trigger: event
    event_type: plexex_final_credits_started
    event_data:
      player_id: media_player.plex_plex_for_apple_tv_living_room
```

### Triggers with an offset

PlexEx also provides its own automation triggers, one per event type, named like the event: `plexex.intro_started`, `plexex.final_credits_started`, and so on. Unlike the **Playback event** entities, each trigger has its own offset, so it can fire before or after the marker boundary, for example to bring the lights up 20 seconds before the final credits begin.

In the automation editor, add a trigger, search for **Plex**, pick the event, select the Plex players to follow, and set **Offset** to **Before** or **After** with a duration. In YAML a negative offset is before the boundary and a positive one after it:

```yaml
triggers:
  - trigger: plexex.final_credits_started
    target:
      entity_id: media_player.plex_plex_for_apple_tv_living_room
    options:
      offset: "-00:00:20"
```

- **Target:** media players of the official Plex integration, chosen directly or through a device, area, or label. In YAML the target can be left out to follow every Plex player.
- **Offset:** applies to this trigger only and is limited to five minutes before or after the marker. Other triggers, the **Playback event** entities, and the `plexex_*` bus events are not shifted.
- **Trigger data:** the fields of the [event data](#event-data) are available on `trigger`, for example `{{ trigger.title }}`, together with `trigger.entity_id` (the media player), `trigger.event` (the event type), and `trigger.offset`. `marker_start` and `marker_end` always carry the boundaries Plex reports; `view_offset` shows where playback was when the trigger fired.

Two limits follow from how markers are tracked:

- A trigger cannot fire before the item begins, so a **Before** offset on a marker at the very beginning fires at the start of playback.
- A trigger whose offset moves the start of a marker to or past its end, or the end to or before its start, never fires for that marker. For example, `plexex.intro_started` with an offset of one minute after never fires for a 30-second intro.

`plexex.skip_marker` only works while the player is inside the marker, so it cannot be called from a `*_started` trigger with a **Before** offset.

### How seeking and resuming are handled

- Seeking forward into a marker counts as entering it. Seeking over a whole marker, or backward into one, fires nothing.
- A playback that begins inside a marker fires its `*_started` event. This covers intros that start at the very beginning of an episode, and also an item resumed in the middle of its credits.
- If playback is already inside a marker when PlexEx starts, PlexEx establishes a baseline and does not fire `*_started` for it.
- Moving the position while paused only moves the baseline; resuming inside a marker after that fires nothing.

## Playback started and stopped

PlexEx also reports when a Plex player starts or stops playing a movie or an episode, together with technical details of the item. Use it to switch a receiver's sound mode, set projector masking for the aspect ratio, or bring the lights back when playback ends.

| Event type | Fires when a player |
|---|---|
| `playback_started` | starts playing a movie or an episode |
| `playback_stopped` | stops playing it, or moves on to another item |

Both are available the same three ways as the marker events: on the **Playback event** entities, as `plexex_playback_started` and `plexex_playback_stopped` bus events, and as automation triggers:

```yaml
triggers:
  - trigger: plexex.playback_started
    target:
      entity_id: media_player.plex_plex_for_apple_tv_living_room
conditions:
  - condition: template
    value_template: "{{ trigger.audio_channels in ['5.1', '7.1'] }}"
```

The triggers take the same target as the marker triggers. In place of an offset they have an optional `for`: how long the player has to keep playing, or to stay stopped, before the trigger fires.

```yaml
triggers:
  - trigger: plexex.playback_stopped
    target:
      entity_id: media_player.plex_plex_for_apple_tv_living_room
    options:
      for: "00:00:10"
```

- **`playback_started` with `for`:** fires only if the player has not stopped that item within the given time. A pause in between does not cancel it; a stop does.
- **`playback_stopped` with `for`:** fires only if nothing starts on that player within the given time. This keeps the lights down between two episodes, and through a player that drops out for a moment.
- Without `for` both fire at once. The **Playback event** entities and the bus events are never delayed.
- `trigger.for` holds the duration. The other trigger data, including `view_offset`, describes the moment the playback started or stopped, not the moment the trigger fired.

### Media details

The event data has the fields of the marker [event data](#event-data), without the marker fields, plus:

| Field | Description |
|---|---|
| `duration` | Length of the item in milliseconds |
| `edition` | Edition of a movie, for example `Director's Cut`; `null` if none |
| `file` | Path of the media file on the Plex server |
| `aspect_ratio` | Aspect ratio, for example `2.35` |
| `audio_channels` | Audio channel layout: one of `1.0`, `2.0`, `2.1`, `3.0`, `3.1`, `4.0`, `4.1`, `5.0`, `5.1`, `6.0`, `6.1`, `7.0`, `7.1`. It follows the layout Plex reports; without one, six or more channels are taken to include a subwoofer channel. `null` for anything else |

The details come from the Plex library. They describe the first version of the item and the audio stream Plex selects for it. They do not know which version or audio track a particular player chose, or what a transcode delivers to it. A field is `null` when Plex does not report it.

### When the events fire

- **Start:** when a player begins a movie or an episode. The event waits until PlexEx has read the item from Plex, so it can arrive a moment after playback begins, or later if Plex cannot be reached at that time. `view_offset` shows where playback was.
- **Stop:** when the player leaves the playing and paused states, including when it becomes idle or unavailable, and when it moves on to another item. Pausing and resuming are not stops.
- **Already playing at startup:** a playback that is running when PlexEx starts reports only its stop.
- **Other media:** music, clips and anything else that is not a movie or an episode reports nothing.
- **Reconnects:** if a player drops out for a moment, for example while the official Plex integration reconnects, a stop and a new start are reported. A trigger with `for` rides these out.

## Plex webhook events

Some things never show up on a media player: a new item in the library, an item that counts as watched, a rating, a database backup. Plex reports these through [webhooks](https://support.plex.tv/articles/115002267687-webhooks/), which the Plex server sends to an address of your choice. PlexEx gives Plex such an address in Home Assistant and turns what arrives into events.

Webhooks are a Plex Pass feature.

### How it is set up

There is nothing to configure. When PlexEx loads, it adds its address to the webhooks of the Plex account, next to the ones other tools may have there. You can see it in Plex under **Settings → Webhooks**, as an address that ends in `/api/webhook/` and a long ID.

- **The address is the internal one of Home Assistant**, as set under **Settings → System → Network**, or the address of Home Assistant in your network when none is set. The external address is used only when there is no internal one. The Plex server sends the webhooks itself, so it has to reach Home Assistant there.
- **Check that this address is reachable from the Plex server.** Home Assistant can choose an address from the wrong network interface, especially when it runs in WSL, Docker, or behind NAT. Set the internal URL under **Settings → System → Network** to an address Plex can reach. If Home Assistant runs behind NAT, such as WSL 2 with NAT networking, forward its HTTP port (8123 by default) from a reachable host address to Home Assistant.
- **A changed address is replaced.** If the address of Home Assistant changes, PlexEx replaces the old one on the Plex account the next time it loads. Reload PlexEx or restart Home Assistant to apply it.
- **Deleting the PlexEx entry removes the address** from the Plex account. Disabling or reloading the entry leaves it there.
- **The address is a secret.** Whoever knows it can send events to PlexEx. It is not written to the log and is redacted in the diagnostics.

Webhooks are off, and the **Webhook event** entity is unavailable, in two cases:

- **The Plex account has no Plex Pass.** The **Plex Pass** sensor shows this. When a Plex Pass starts, webhooks turn on by themselves within an hour.
- **The official Plex integration has no token for the server.** The webhooks of an account are kept on plex.tv, where PlexEx cannot sign in without a token. Set the server up in the official Plex integration by signing in to Plex to get one.

### Webhook event types

| Event type | Fires when |
|---|---|
| `library_item_added` | a new item is added to a library |
| `library_item_on_deck` | a new item is added that appears on deck |
| `media_watched` | an item counts as watched while it plays, by default once it is played past 90% |
| `media_rated` | an item is rated |
| `database_backup_completed` | a scheduled backup of the Plex database completes |
| `database_corrupted` | Plex detects corruption in its database |
| `device_added` | a new device accesses the Plex server |

Plex also sends webhooks when playback starts, pauses, resumes and stops. PlexEx leaves these out: the media players report the same, and with more detail, as [Playback started and stopped](#playback-started-and-stopped).

Every event is available three ways:

- On the **Webhook event** entity of the PlexEx server device. Use it with the **Event received** trigger, like the **Playback event** entity in [React to any player](#react-to-any-player).
- On the Home Assistant event bus with the `plexex_` prefix, for example `plexex_library_item_added`.
- As an automation trigger, for example `plexex.library_item_added`.

### Webhook triggers

In the automation editor, add a trigger, search for **Plex** and pick the event. The only option is **Server**, which is needed only to follow one of several servers:

```yaml
triggers:
  - trigger: plexex.media_watched
    options:
      server: YOUR_PLEXEX_CONFIG_ENTRY_ID
```

The fields of the [webhook event data](#webhook-event-data) are available on `trigger`, for example `{{ trigger.title }}`, together with `trigger.event` (the event type). To narrow a trigger further, for example to movies or to one library, add a condition on these fields.

### Webhook event data

| Field | Description |
|---|---|
| `server` | PlexEx config entry ID (bus event and trigger) |
| `rating_key` | Plex library item identifier |
| `media_type` | Type of the item as Plex names it, such as `movie`, `show`, `season` or `episode` |
| `title` | Title of the item |
| `show_title`, `season`, `episode` | Show name, season number, and episode number; `null` where they do not apply |
| `library` | Name of the library the item is in |
| `rating` | The rating as Plex reports it (`media_rated` only) |
| `user` | Name of the Plex user the event belongs to, when Plex names one |
| `player_name` | Player name, when Plex names one |

The events of the server itself, such as `database_backup_completed`, describe no item and carry none of the item fields.

### Example: Notify about a new movie

```yaml
alias: Announce new Plex movies
triggers:
  - trigger: plexex.library_item_added
conditions:
  - condition: template
    value_template: "{{ trigger.media_type == 'movie' }}"
actions:
  - action: notify.mobile_app_phone
    data:
      message: "{{ trigger.title }} was added to {{ trigger.library }}."
```

## Data updates

PlexEx gets its data in four ways.

**Playback is pushed, not polled.** PlexEx listens to the state updates of the media players of the official Plex integration and never asks Plex which sessions are running. Each update carries the item a player plays and its position. Between two updates PlexEx counts the position on by itself and checks it once per second, which is when marker events and triggers fire.

**Markers are read once per item.** When a player starts a movie or an episode, PlexEx reads the markers and the media details of that item from the Plex server, and keeps them for later playbacks:

- The last 256 items are kept until PlexEx is reloaded.
- An item Plex had no markers for is read again the next time it is played, so markers Plex detects later are picked up.
- If Plex cannot be read, PlexEx tries again after a minute.

**The Plex Pass status is polled once per hour.** The poll reads the status from the Plex server and the account details from plex.tv. It also runs when PlexEx is set up or reloaded, and at once when the server is removed from the official Plex integration. The same poll is the connection check that raises and withdraws the repair issues.

**Webhooks are pushed by the Plex server.** Plex sends each webhook to Home Assistant when the event happens, and PlexEx fires the event at once. PlexEx contacts plex.tv for this only to put its address on the Plex account: when it loads, and after a failure once at each hourly poll until it succeeds. See [Plex webhook events](#plex-webhook-events).

Everything else is read at the moment it is needed:

- `plexex.search` and `plexex.mark` call the Plex server when the action runs. `plexex.skip_marker` makes no Plex request of its own: it uses the markers already read and lets the official Plex integration seek.
- The address and the token are taken from the official Plex integration for every request, so a change made there applies at once.
- A **Playback event** entity for a new player appears as soon as the official Plex integration adds the media player, and is removed with it.

## Supported Plex servers and players

### Plex servers

PlexEx works with every Plex Media Server that is set up in the official Plex integration, and has no requirements of its own for the server. It uses the address and the token the official integration stores, so a server that works there works in PlexEx.

- **Markers** exist only where Plex created them. Intro and credits detection need Plex Pass and run as part of Plex's library analysis, unless they are turned off in the settings of the Plex server.
- **A server without a token**, such as a local server that is not signed in to a Plex account, is supported. The **Plex Pass** sensor then has no account details, and [Plex webhook events](#plex-webhook-events) are off.
- **Webhooks** need a Plex Pass and a Plex server that can reach Home Assistant at its internal address.
- **Not supported:** a Plex server that is not set up in the official Plex integration, and media servers other than Plex.

### Plex players

Marker and playback events, the triggers and the **Playback event** entities work with every Plex app the official Plex integration creates a media player for, as long as that media player reports the item it plays and its position. Apps that have no device of their own in the official integration, such as Plex Web, are followed too; their **Playback event** entity is on the PlexEx device of the server.

`plexex.skip_marker` also needs the app to accept a seek sent by the official Plex integration. This is what was found in testing:

<table>
  <thead>
    <tr>
      <th>Plex app</th>
      <th>Platform</th>
      <th>Remote seek</th>
      <th>Test status</th>
    </tr>
  </thead>
  <tbody>
   <tr>
      <th>
         Plex on Web 
      </th>
      <td></td>
      <td style="text-align: center;">❌</td>
      <td>Tested</td>
   </tr>
    <tr>
      <th rowspan="3">Plex for Google TV</th>
      <td>Android TV</td>
      <td style="text-align: center;">❌</td>
      <td>Tested</td>
    </tr>
    <tr><td>Fire TV</td><td style="text-align: center;">❔</td><td>Not tested</td></tr>
    <tr><td>NVIDIA SHIELD</td><td style="text-align: center;">❔</td><td>Not tested</td></tr>
    <tr>
      <th rowspan="2">Plex Desktop</th>
      <td>Windows</td>
      <td style="text-align: center;">❌</td>
      <td>Tested</td>
    </tr>
    <tr><td>MacOS</td><td style="text-align: center;">❔</td><td>Not tested</td></tr>
    <tr>
      <th rowspan="2">Plex HTPC</th>
      <td>Windows</td>
      <td style="text-align: center;">✅</td>
      <td>Tested</td>
    </tr>
    <tr><td>MacOS</td><td style="text-align: center;">❔</td><td>Not tested</td></tr>
   <tr>
      <th>
         Other platforms 
      </th>
      <td></td>
      <td style="text-align: center;">❔</td>
      <td>Not tested</td>
   </tr>
  </tbody>
</table>

Marker and playback events do not depend on remote seeking.

## Known limitations

**Markers and playback events**

- Only movies and TV episodes are followed. Music, clips, live TV and other media report nothing.
- PlexEx reports the markers Plex created and does not detect any itself. Intro and credits detection are Plex Pass features, so without Plex Pass, or for an item Plex has not analyzed, there are no marker events.
- Markers of an item are read once and then cached. If Plex changes the markers of an item that already had some, PlexEx keeps the old ones until it is reloaded. An item that had no markers is read again the next time it is played.
- The playback position is an estimate: PlexEx takes the last position a player reported, counts on from there and checks once per second. An event can be about a second late, and a seek or a pause is only noticed once the player reports it.
- Seeking over a whole marker, or backward into one, fires nothing.
- A playback that is already running when PlexEx starts reports only its stop.
- Trigger offsets are limited to five minutes before or after a marker.
- The media details describe the first version of an item in the library and the audio stream Plex selects for it. They do not show which version or audio track a player chose, or what a transcode delivers.

**Webhooks**

- Webhooks need a Plex Pass, and a server the official Plex integration has a token for. There is no manual setup for a server without a token.
- Plex gets the internal address of Home Assistant. A Plex server outside your network cannot reach it, and then no webhook arrives. If Home Assistant is reached over HTTPS, the Plex server also has to accept its certificate.
- `media_watched` means an item was played far enough to count as watched. Marking an item as watched by hand, in Plex or with `plexex.mark`, is not reported.
- The webhooks belong to the Plex account, not to one server. Each PlexEx entry adds its own address and reports only the webhooks of its own server.
- A changed address of Home Assistant is applied when PlexEx loads the next time, not while it runs.
- If the address cannot be removed when a PlexEx entry is deleted, for example because the server was deleted from the official Plex integration first, it stays on the Plex account. Delete it in Plex under **Settings → Webhooks**.
- PlexEx reports what Plex sends and does not check the library itself. Which items Plex reports as added, one by one or as a whole season, is up to Plex.

**Players**

- Only players that the official Plex integration creates a media player for are followed.
- `plexex.skip_marker` needs a player that supports remote seeking. Support varies by Plex app; see [Supported Plex servers and players](#supported-plex-servers-and-players).

**Plex server and account**

- PlexEx has no connection of its own. It needs the official Plex integration and works with the servers set up there.
- If the Plex server goes down while the official Plex integration stays loaded, the **Playback event** entities stay available. Only the **Plex Pass** sensor shows it, at its next hourly poll.
- The Plex Pass status is read once per hour, so a change shows up to an hour late. The username and subscription details come from plex.tv and are empty when the server's token cannot be used there.
- `plexex.mark` changes the watched state for the Plex account whose token the official Plex integration uses. Other users of the server are not affected.
- `plexex.search` searches by title only.

**Language**

- PlexEx is translated into English only.

## Troubleshooting

### PlexEx shows "Failed setup, will retry"

PlexEx connects to the Plex server before it loads. While that fails, Home Assistant retries on its own, and the entry shows the reason:

- **The Plex server could not be reached or answered with an error.** The server is off, or Home Assistant cannot reach it at the address the official Plex integration uses. Nothing has to be done in PlexEx: it loads once the server answers.
- **The Plex server rejected the token.** Re-authenticate the server in the official Plex integration. PlexEx uses the new token on its own.
- **The Plex server is not configured in the official Plex integration.** The server was removed there. Add it again, or delete the PlexEx entry if you no longer use the server.

For the last two, PlexEx also raises an issue under **Settings → System → Repairs**. The issue goes away once the problem is solved.

### No events for a movie or an episode

- **Plex has no markers for it.** PlexEx only reports markers Plex created. Intro and credits detection are Plex Pass features and run when Plex analyzes the library. An item without markers is read again the next time it is played, so markers Plex adds later are picked up.
- **It is not a movie or an episode.** Music, clips and other media report nothing.
- **It was already playing when PlexEx started.** Such a playback reports only its stop, and only the markers it enters from then on.
- **The marker was skipped by seeking.** Seeking over a whole marker, or backward into one, fires nothing.
- **The player does not report a position.** Events follow the media players of the official Plex integration. While playing, the media player needs the `media_content_id` and `media_position` attributes; check them under **Developer tools → States**.
- **The trigger targets another player.** A trigger or a **Playback event** entity of one player ignores the others.

### No webhook events

- **The Webhook event entity is unavailable.** Webhooks are off: the Plex account has no Plex Pass, or the official Plex integration has no token for the server. See [How it is set up](#how-it-is-set-up).
- **The address is not on the Plex account.** Look in Plex under **Settings → Webhooks** for an address that ends in `/api/webhook/` and a long ID. If it is missing, the Home Assistant log has a warning that says why, for example that plex.tv could not be reached. PlexEx tries again every hour; reload PlexEx to try at once.
- **The Plex server cannot reach the address.** Open the address from the machine or container that runs Plex. Check that Home Assistant's internal URL points to an interface reachable from Plex; automatic detection can pick an address on the wrong interface. If Home Assistant is behind WSL 2 NAT, Docker NAT, or another NAT, forward the Home Assistant HTTP port (8123 by default) from a reachable host address to Home Assistant. If Plex shows an address Home Assistant no longer has, reload PlexEx. For a Plex server outside your network, see [Known limitations](#known-limitations).
- **The event belongs to another server.** With several servers on one Plex account, each PlexEx entry reports only its own server. A trigger with a **Server** ignores the others.
- **Plex did not send it.** PlexEx fires an event for every webhook that arrives. With debug logging on, the log shows the requests it ignores.

### Events arrive late

- PlexEx estimates the position between the updates a player sends and checks it once per second, so an event can be about a second late. Use a negative trigger offset to act ahead of a marker.
- `playback_started` waits until PlexEx has read the item from Plex. If Plex cannot be reached at that moment, PlexEx tries again after a minute.

### Entities are unavailable

- **Playback event** entities are unavailable while the official Plex integration is not loaded for the server, for example while it is disabled, reloading, or failing its own setup. Solve it there.
- The **Plex Pass** sensor is unavailable after an hourly poll failed, and returns with the next successful one. Reload PlexEx to check right away.
- The **Webhook event** entity is unavailable after an hourly poll failed too, and while webhooks are off: without a Plex Pass, or without a token for the server. See [How it is set up](#how-it-is-set-up).

### An action fails

- **`plexex.skip_marker` says the player is not playing inside a marker.** This is expected when there is nothing to skip. If the action succeeds but the player does not move, the player does not support remote seeking; see [Supported Plex servers and players](#supported-plex-servers-and-players).
- **More than one PlexEx connection is configured.** Set the **Server** field of the action.
- **The Plex library has no item with the rating key.** Use a `ratingKey` returned by `plexex.search`.
- **The Plex server could not be reached, or rejected the token.** See the setup section above.

### Debug logging and diagnostics

To see what PlexEx does, open **Settings → Devices & services → PlexEx**, open the three-dot menu and select **Enable debug logging**. Reproduce the problem, then disable it again to download the log. Debug logging can also be turned on in `configuration.yaml`:

```yaml
logger:
  logs:
    custom_components.plexex: debug
```

With it on, the log shows when markers cannot be read from the Plex server and when they can be read again, each once. It also shows why webhooks are off, and the webhook requests PlexEx ignores.

For a snapshot of what PlexEx knows, open the three-dot menu of the server's entry and select **Download diagnostics**. The file shows the state of the entry and of the official Plex entry, the Plex Pass data, the players PlexEx follows, the items and markers it has cached, and whether the webhook address is on the Plex account or why it is not. The token, the server address, the webhook address, the Plex username, titles and file paths are redacted.

Attach the log and the diagnostics when you report a problem at <https://github.com/Scogun/PlexEx/issues>.

## Removing PlexEx

PlexEx is removed like any other integration. Nothing has to be undone on the Plex server or in the official Plex integration. Delete PlexEx before the server in the official Plex integration, so that PlexEx can still take its webhook address off the Plex account.

1. Open **Settings → Devices & services** and select **PlexEx**.
2. Next to the entry of the Plex server, open the three-dot menu and select **Delete**. To remove PlexEx completely, repeat this for every server.
3. To uninstall the integration itself, open **Settings → Marketplace**, open **PlexEx** and remove it there, then restart Home Assistant.

Deleting an entry removes the entities PlexEx created for that server: the **Plex Pass** sensor, the **Playback event** entities, the **Webhook event** entity, and the PlexEx device. The official Plex integration, its devices and its media players stay as they are.

The only thing PlexEx keeps outside Home Assistant is its webhook address on the Plex account, and deleting the entry removes it. If that fails, the Home Assistant log has a warning, and the address can be deleted in Plex under **Settings → Webhooks**. Items already marked as watched or unwatched stay that way.

Automations and scripts that use `plexex.*` actions or triggers, `plexex_*` events, or the **Playback event** and **Webhook event** entities stop working once PlexEx is removed, and have to be changed or deleted by hand.

## Technical notes

- PlexAPI network calls run in Home Assistant's executor, not in the event loop.
- `plexex.search` covers movies, shows, seasons, and episodes. Marker and playback events cover movies and TV episodes.
- PlexEx creates one diagnostic binary sensor for each configured Plex server.
- Each PlexEx entry has its own Home Assistant webhook, which accepts `POST` requests only. Requests that are not a Plex webhook of its own server are ignored.
- PlexAPI is supplied by the official Plex integration dependency; PlexEx does not install a second version.

## Development and releases

Pull requests are checked by the validation workflow. When changes are merged into `main`, the release workflow runs the same checks. If all checks pass, it reads `version` from `custom_components/plexex/manifest.json`, creates a Git tag with that exact version, and publishes a GitHub Release.

To publish a new version, update the `version` field in `manifest.json` before merging the change into `main`. The release workflow fails if that tag already exists.
