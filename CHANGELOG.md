# Changelog

## 0.3.0-beta.1 (local test build)

- Added five local reporting periods, configurable filters, electricity
  estimates, vehicle efficiency and optional detection of possible away charging.
- Added the ChargeBuddy dashboard card with Dashboard, Stats and History tabs.
  Install the JavaScript resource separately as described in INSTALL.md.
- Added per-event estimates to recent history. Charts and charge details cover
  up to 50 events. Period totals use all matching imported events.

## 0.2.0 (unreleased)

### Vehicle readings

- Choose an existing Home Assistant battery percentage sensor, odometer
  or both under **Configure**. Charger-only setups need no changes.
- See starting and ending battery levels, charge gained, odometer at
  charge start, distance between charges and distance since the latest charge.
- Recover available Recorder history and collect new readings locally
  without additional vehicle cloud requests.
- Inspect the source timestamp and match quality for battery and odometer
  readings. A parked vehicle can qualify for an estimated starting battery
  level up to 24 hours old when mileage history supports it.

### History and upgrades

- The latest 50 qualifying events can include vehicle readings. Existing
  event fields are unchanged. The events list stays available to dashboards
  and is excluded from Recorder to avoid duplicating the full list.
- Back up Home Assistant, including `.storage`, before upgrading. Keep the
  existing charger entry. The first load upgrades the database to schema 2.
  Rolling back to 0.1.0 requires restoring the pre-upgrade database and
  configuration together.

## 0.1.0

- Set up an Emporia EV charger in Home Assistant and reconnect it if credentials change.
- Import completed charging events manually or at two configurable local times.
- Keep charger history in SQLite and filter small events without deleting them.
- Show the latest charge, energy, duration, timestamps, qualifying count and sync status.
- Request up to 30 days of history gradually, subject to Emporia availability.
