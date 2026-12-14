# ChargeBuddy Companion 0.3.0-beta.1

Manual test build for Home Assistant Core 2026.12.0 or newer.
The integration and dashboard module are paired. Neither installs automatically.

## Before installing

Make a restorable Home Assistant backup including configuration, custom
components, www and .storage. Keep a copy outside Home Assistant.
A 0.1 installation upgrades its local history schema on startup.
Keep the existing charger entry and all .storage files in place.
Never copy credentials into the card or the www directory.

## Install

1. Extract the archive on your computer. Copy only the following folder
   and file, preserving other integrations and dashboard resources.
   - Copy `custom_components/chargebuddy_companion/` into
     `/config/custom_components/chargebuddy_companion/`. The manifest should
     be directly inside that folder. Update the existing files in place.
   - Copy `www/chargebuddy-card.js` to `/config/www/chargebuddy-card.js`.
     Create www if necessary.
2. Restart Home Assistant once. Keep the original integration entry.
   For a new installation add ChargeBuddy Companion under Devices & services.
3. In advanced mode, open Settings → Dashboards → Resources. Add
   `/local/chargebuddy-card.js?v=0.3.0-beta.1` as a JavaScript module.
   Update any existing ChargeBuddy resource instead of registering it twice.
   For YAML resources use the same URL and type `module`.
4. Reload the browser. Edit a dashboard and add a Manual card.

```yaml
type: custom:chargebuddy-card
period: month
```

## Check the upgrade

- Confirm your prior history count and last successful sync. Check all five
  reporting sensors. If an ID differs, use the entity overrides in README.md.
- Compare a known charge with Emporia, including local start and end times.
  Select a chart bar and open Details. Check that the same event opens.
- Confirm the period selector and all three tabs work, including on mobile.
  The chart and recent history use up to 50 events. Totals use all imports.
- Unpriced sessions and missing vehicle estimates are expected without
  matching rates or readings. Check Configure before judging the estimates.
- If the card is missing, check the resource URL and reload the frontend.
  If the integration fails, check Settings → System → Logs before retrying.
  Redact device IDs, credentials and tokens from any shared logs.

## Rollback

Remove the new dashboard card and resource or revert to their previous
versions. Restore the pre-upgrade backup including the previous integration,
configuration, and matching .storage database and sync state together.
Restart and verify history. Restoring a backup may discard changes after
the backup. Do not delete and recreate the charger entry.
