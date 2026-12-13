<img src="custom_components/chargebuddy_companion/brand/icon.png" width="80" alt="ChargeBuddy">

# ChargeBuddy Companion

Track completed charging sessions from an Emporia EV charger in Home Assistant.
See when your last charge started and stopped, how long it ran and how much
energy the charger delivered. A single plug-in period can contain several
separate charges.

| Example reading | Value |
| --- | --- |
| Last charge | 24.50 kWh in 2h 15m 0s |
| Last charge start | 10:00 PM |
| Last charge end | 12:15 AM the next day |
| Charging history | 12 qualifying events |

The integration works independently. [ChargeBuddy for iOS](https://apps.apple.com/us/app/chargebuddy-ev-charge-log/id6801120402)
is optional. This version does not send data to the app.

ChargeBuddy Companion is an unofficial, read-only integration. It uses
Emporia's cloud service for sign-in and synchronization. The API can change
without notice. Home Assistant loads cached history from SQLite, so viewing
a dashboard never requests data from Emporia.

## Installation

Requires Home Assistant Core 2026.12.0 or later and an Emporia EV charger.

### HACS custom repository

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ewalk40&repository=ha-chargebuddy-companion&category=integration)

1. In HACS, open the three-dot menu and select **Custom repositories**.
2. Add `https://github.com/ewalk40/ha-chargebuddy-companion` as an **Integration**.
3. Download **ChargeBuddy Companion** and restart Home Assistant.

### Manual installation

Copy the `custom_components/chargebuddy_companion` folder from the release
into your Home Assistant configuration directory under `custom_components/`.
Check that `custom_components/chargebuddy_companion/manifest.json` exists
and restart Home Assistant.

If switching from a manual installation, back up the configuration directory
including `.storage` first. Keep the existing config entry. Removing it and
adding the charger again creates a new entry with a different history file.

## Configuration

Open **Settings > Devices & services > Add integration** and search for **ChargeBuddy Companion**. Sign in with native
Emporia credentials, select one EV charger and review the preferences.
Google and Apple sign-in are unsupported. Home Assistant stores the email
and password in its config entry. Protect the configuration directory and
backups, which may contain these credentials.

Use **Configure** to change preferences without contacting Emporia. The
defaults enable both daily times (07:00 and 19:00 local), request 30 days
initially and 3 days thereafter, set a 15-minute manual cooldown and hide
events below 1 kWh. Reauthentication checks
access to the original charger before replacing credentials.

## Automatic sync

Both daily times use Home Assistant's local time zone. Disable either time
independently or turn off automatic sync to keep only the manual button.
Identical times run once. A time skipped by daylight saving does not run
that day. A repeated time runs only at its first occurrence.

With at least one automatic time enabled, a new entry schedules its first
import about five seconds after setup. Existing entries load cached data
first. If Home Assistant missed one or more slots on the same schedule,
one catch-up request covers the recent window. It does not replay each
missed day. Changing the times applies the new schedule going forward.

Manual and automatic requests share a cooldown and cannot run concurrently.
A recent manual request can cover a nearby scheduled sync. Rate limits can
delay the next request. Check Last sync for gaps after extended downtime.

## Manual sync and sensors

Each sync requests recent history ending now, capped at three days while
API limits remain unverified. The first successful import establishes a
fixed target up to 30 days back. Subsequent syncs can request
one additional older window of up to three days each, resuming across
restarts. A default new entry needs nine additional successful syncs to
request the full 30 days. Emporia's actual retention remains unknown.

Last sync reports the requested range with `history_target` and the oldest
requested boundary reached with `history_cursor`. Check `backfill_pending`
for unfinished requests. A malformed historical response sets
`backfill_paused` and fails that sync. Future syncs continue recent history
only. The flag `initial_import_limited` describes the first request only.

Failed attempts also start the cooldown.
After a connection failure, rate limit or incomplete response, the minimum
wait starts at 15 minutes and doubles after consecutive failures up to four
hours. The configured cooldown or a longer server-requested wait takes
precedence. A successful import resets the failure count. Reloading keeps
these limits in effect. No retries run in a polling loop.

Home Assistant may assign different entity IDs. Check the charger device
before using these examples.

| Suggested entity | Value |
| --- | --- |
| `sensor.chargebuddy_last_charge_energy` | Latest qualifying transfer in kWh |
| `sensor.chargebuddy_last_charge_start` | Start timestamp |
| `sensor.chargebuddy_last_charge_end` | End timestamp |
| `sensor.chargebuddy_last_charge` | Last charge, such as 40.72 kWh in 4h 10m 50s |
| `sensor.chargebuddy_last_charge_duration` | Numeric seconds for automations, disabled by default |
| `sensor.chargebuddy_charge_time` | Last charge duration rounded to seconds, such as 4h 10m 50s |
| `sensor.chargebuddy_charging_history` | Qualifying count with recent events |
| `sensor.chargebuddy_last_sync` | Last successful import timestamp |
| `button.chargebuddy_sync` | Request an import |

Enable **Last charge duration (seconds)** under **Settings > Devices &
services > Entities** if you need a numeric value for automations.

Last sync attributes include `status`, `last_attempt`, `next_allowed` and
`window_days` after an attempt. Check `initial_import_limited` for a shortened
initial request and `history_gap` for a gap between requests. A failed sync
keeps the previous successful timestamp and cached readings available.

The history sensor's `events` attribute holds up to 50 qualifying transfers,
newest first. Each includes `event_id`, UTC ISO timestamps `start` and `end`,
`energy_kwh` and `duration_seconds`. This native Markdown card shows the
five most recent start times in local time.

```yaml
type: markdown
title: Recent charges
content: |
  {% set events = state_attr('sensor.chargebuddy_charging_history', 'events') or [] %}
  {% for event in events[:5] %}
  - {{ as_local(as_datetime(event.start)).strftime('%b %d, %H:%M') }} · {{ event.energy_kwh | round(2) }} kWh
  {% else %}
  No qualifying charges yet.
  {% endfor %}
```

## Charging history

`fetch_sessions(charger_id, start, end)` requests one charger and one
timezone-aware date range. It returns completed energy transfers newest
first, with UTC timestamps and unrounded charger-side kWh. Small events
remain separate. A completed transfer can belong to an open plug-in session.

An empty session list for the requested charger returns an empty result.
A missing charger, API error, malformed record or unfinished transfer
rejects the window. Repeated identical events count once. Conflicting
versions of the same event in one response reject the window. An active
charge may therefore delay retrieval until
it ends. The client does not assume a maximum range or historical retention.

## Local storage

`HistoryStore` creates one SQLite file per configuration entry on first use
at `.storage/chargebuddy_companion/<entry_id>.sqlite3` under the Home Assistant
configuration directory. Each import is a single transaction. Repeated events
are matched by charger and event ID. Corrections retain the first import
time, and missing events never delete earlier history.

`async_history` returns the qualifying count and up to 50 recent events.
The default 1 kWh minimum applies only to queries. Set it to zero to include
all events. This filter cannot distinguish preconditioning from a small charge.
If no event qualifies, the latest event is absent.

## Development

The offline tests use stand-ins for Home Assistant and aiohttp and
temporary SQLite databases. They do not require Emporia credentials.

Run the offline tests from the project root with Python 3.12 or newer.

```sh
python -m unittest discover -s tests -v
```

Keep raw API responses in the ignored `captures/` directory. Use only
sanitized fixtures in tests. Never commit credentials or local databases.

## License

The code is available under the [MIT License](LICENSE). The ChargeBuddy
name and artwork in `custom_components/chargebuddy_companion/brand/` are
separate from the code license.
