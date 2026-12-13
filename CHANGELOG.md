# Changelog

## 0.1.0 (unreleased)

- Set up an Emporia EV charger in Home Assistant and reconnect it if credentials change.
- Import completed charging events manually or at two configurable local times.
- Keep charger history in SQLite and filter small events without deleting them.
- Show the latest charge, energy, duration, timestamps, qualifying count and sync status.
- Request up to 30 days of history gradually, subject to Emporia availability.
