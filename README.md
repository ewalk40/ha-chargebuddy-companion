<img src="custom_components/chargebuddy_companion/brand/icon.png" width="80" alt="ChargeBuddy">

# ChargeBuddy Companion

Track completed charges from an Emporia EV charger in Home Assistant.
Each transfer has its own start time, end time and charger-side energy,
even when the vehicle stays plugged in between transfers.

**Version 0.2.0 preview** adds optional vehicle readings. Select an existing
Home Assistant battery sensor, odometer, or both to see how much charge
the vehicle gained and how far it traveled between charges. No specific
vehicle integration is required. Version 0.1.0 supports charger data only.

| Example charge | Reading |
| --- | --- |
| Energy and charging time | 24.50 kWh in 2h 15m 0s |
| Start and end | 10:00 PM to 12:15 AM the next day |
| Battery level | 50% to 80% |
| Distance between charges | 64 mi |

The integration works independently. [ChargeBuddy for iOS](https://apps.apple.com/us/app/chargebuddy-ev-charge-log/id6801120402)
is optional. This version does not send data to the app.

ChargeBuddy Companion is an unofficial, read-only integration. It uses
Emporia's cloud service for sign-in and synchronization. The API can change
without notice. Home Assistant loads cached history from SQLite, so viewing
a dashboard never requests data from Emporia.

## Installation

Requires Home Assistant Core 2026.12.0 or later and an Emporia EV charger.

### Marketplace

1. Go to **Settings > Marketplace** and select **Add from link**.
2. Enter `https://github.com/ewalk40/ha-chargebuddy-companion` and select
   **Add**. Connect GitHub if prompted. If asked for a type, select **Integration**.
3. Open **ChargeBuddy Companion**, install it and restart Home Assistant.
4. Follow [Configuration](#configuration) to select your charger.

See the [Marketplace guide](https://www.home-assistant.io/integrations/marketplace/#custom-repositories)
for help adding a custom repository or checking for updates.

### Upgrading from 0.1.0

**Back up your configuration, including `.storage`, before the first restart
with 0.2.0.** ChargeBuddy upgrades the local database even if you leave both
vehicle selections blank. To return to 0.1.0, restore the earlier configuration
and database together. Reinstalling the old code alone will leave it unable
to open the upgraded database.

Keep the existing charger entry so it continues to use the same history file.
After restarting, check **Charging history** on the charger device. Select
**Configure** on the integration to add vehicle sensors. If upgrading from
a 0.2.0 preview, keep your existing selections. Vehicle history recovery
starts automatically without a manual Emporia sync.

### Manual installation

Copy the `custom_components/chargebuddy_companion` folder from the release
into your Home Assistant configuration directory under `custom_components/`.
Check that `custom_components/chargebuddy_companion/manifest.json` exists
and restart Home Assistant.

For a local preview ZIP containing just `chargebuddy_companion/`, extract
it directly into `/config/custom_components/`. Avoid nesting two folders
with the same name. When switching installation methods, keep the existing
entry. Removing and adding the charger again creates a different history file.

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

## Optional vehicle sensors

During setup or under **Configure**, select an odometer (mi or km), a
battery state of charge (%), or both for one vehicle per charger. Clear
either selection to remove it. Existing installations start with both blank.
The selected entity IDs can contain a VIN and are saved in Home Assistant
options. ChargeBuddy stores the selected sensor IDs, values, units and UTC
state change times in the local database. Protect backups accordingly.
Clearing a selection stops collection and keeps previously saved samples.

On setup, restart or reload, ChargeBuddy saves current valid states and
tries to recover recorded changes for the **Initial history request** period
(up to 30 days in three-day windows). Recovery depends on Recorder retention
and exclusions. Live changes work without Recorder or any extra cloud calls.
Unavailable states, unsupported units and invalid readings provide no numeric
value. Their timestamps are retained to flag breaks in vehicle history.

### Vehicle matching

ChargeBuddy recalculates matches locally for the latest 50 qualifying charges
when history or selected readings change. Select either source to add its
three sensors to the charger device. With neither selected, the original
charger sensors work as before. Missing values show as unknown, even if
an older charge has complete data.

| Source | Sensor | Meaning |
| --- | --- | --- |
| Battery | Last charge starting SoC | Battery percentage near the start |
| Battery | Last charge ending SoC | Battery percentage near the end |
| Battery | Last charge SoC gained | Percentage-point difference, e.g. 63.5% to 90% displays as 26.5% |
| Odometer | Last charge odometer | Mileage at the start of the charge |
| Odometer | Distance between charges | Distance from the previous qualifying charge to this one |
| Odometer | Distance since last charge | Distance to the latest available reading after charging |

Distance sensors use kilometers internally. For miles, choose **mi** in
the sensor settings if needed. The starting SoC, ending SoC and odometer
sensors include `observed_at` (UTC) and `match_quality` attributes.

- **Starting battery** uses the latest reading up to two hours before the
  charge. A closer update in the first minute takes priority. Without a
  prior reading, an update in the first five minutes can serve as an estimate.
- **Stationary fallback** applies only if the normal starting match fails.
  A battery reading over two and up to 24 hours old needs an odometer
  reading within five minutes on either side. The last such reading allows
  for delayed arrival reports. Later mileage or unit changes, known sensor
  gaps, intervening charges (even filtered ones), or an ending battery
  below that starting level rule it out. One transfer starting within five
  minutes of the battery reading may be ignored for this check if it lasts
  at most ten seconds and delivers less than 1 Wh. It remains in history
  and counts toward distance calculations when visible. The original timestamp is retained.
- **Ending battery** uses the nearest reading within ten minutes of the end.
  The midpoint separates start and end samples. A decrease leaves the gain
  unknown. Gain is measured in percentage points.
- **Odometer** uses the latest reading at or before the start, up to seven
  days old. Parked vehicles can go days without a mileage change.
- **Distance between charges** compares consecutive qualifying starts.
  **Distance since the latest charge** requires a reading at or after its end.
  Both use the charge odometer's unit. Missing or reused samples and falling
  odometers leave distance unknown.

A reading within one minute of its target is marked close. Stationary matches
are estimates supported by mileage history. Other accepted readings are
marked estimated. Silent outages and gaps outside Recorder retention may
go undetected. Timing alone cannot verify which vehicle charged.
All distances reflect the selected charger and filter. Charges elsewhere
may be missing.

### Troubleshooting vehicle readings

| What you see | What to check |
| --- | --- |
| No vehicle sensors | Open **Configure** and select a source for the same vehicle that uses this charger. |
| A charge has no battery or odometer reading | Check the source sensor history around the charge. Recorder may have excluded the sensor or purged older samples. |
| Distance since last charge is unknown | Wait for an odometer update after charging ends. An Emporia sync cannot refresh the vehicle sensor. |
| Distance between charges looks short | Check the minimum energy filter. A small transfer can count as a separate charge. |
| A match looks wrong | Compare `observed_at` with the charge time. If vehicles share a charger, time alone cannot identify the vehicle. |

When reporting a problem, remove VINs, entity and event IDs, account details
and location information. Never share credentials, backups or raw databases.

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

### Import windows and retries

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

## Charger entities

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
`energy_kwh` and `duration_seconds`. Matched events also have a `vehicle`
object. It includes available `start_soc`, `end_soc` and `odometer` values,
each with a corresponding `_quality` field (`close`, `estimated` or `stationary`).
Other optional fields are `soc_gained_pp`, `distance_between` and
`distance_unit` (mi or km for both distance values). Missing fields are
omitted. Distance since the last charge is live and stays out of past events.
The current events list remains available to dashboards. It is excluded
from Recorder to avoid copying the entire list on each change.

### Dashboard example

Replace the example entity ID with your **Charging history** sensor. The
card shows the five most recent charges in local time, including the battery
change when both readings are available.

```yaml
type: markdown
title: Recent charges
content: |
  {% set events = state_attr('sensor.chargebuddy_charging_history', 'events') or [] %}
  {% for event in events[:5] %}
  {% set vehicle = event.vehicle | default({}) %}
  {% set local_start = as_local(as_datetime(event.start)).strftime('%b %d, %H:%M') %}
  - {{ local_start }} | {{ event.energy_kwh | round(2) }} kWh
    {%- if vehicle.start_soc is defined and vehicle.end_soc is defined %} | {{ vehicle.start_soc }}% to {{ vehicle.end_soc }}%{% endif %}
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
