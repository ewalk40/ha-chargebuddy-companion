"""Constants for ChargeBuddy Companion."""

DOMAIN = "chargebuddy_companion"

DEFAULT_OPTIONS = {
    "automatic_sync": True,
    "first_enabled": True,
    "first_time": "07:00:00",
    "second_enabled": True,
    "second_time": "19:00:00",
    "minimum_kwh": 1.0,
    "minimum_minutes": 0.0,
    "minimum_kw": 0.0,
    "initial_days": 30,
    "lookback_days": 3,
    "cooldown_minutes": 15,
}
