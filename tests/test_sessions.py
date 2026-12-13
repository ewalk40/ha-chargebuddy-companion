"""Sanitized Emporia charging history examples."""

from datetime import UTC, timedelta, timezone
import json
from pathlib import Path
import unittest

from custom_components.chargebuddy_companion.sessions import InvalidHistory, parse_history

FIXTURE = Path(__file__).parent / "fixtures" / "sessions.json"
CHARGER = "example-charger"


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.parent = self.data["success"][0]["sessions"][0]
        self.children = self.parent["sessions"]

    def test_sample(self):
        events = parse_history(self.data, CHARGER)
        morning, overnight, brief = events
        self.assertEqual([e.energy_kwh for e in events], [
            0.6029076990760122, 36.30366061709414, 0.00007395601031555506,
        ])
        self.assertEqual([e.event_id for e in events if e.energy_kwh >= 1], ["event-2"])
        self.assertEqual(len([e for e in events if e.energy_kwh >= 0]), 3)
        self.assertEqual(round(sum(e.energy_kwh for e in events), 1), 36.9)
        self.assertEqual(overnight.duration_seconds, 13450.244)
        self.assertEqual(brief.start_reason, "PlugIn")
        self.assertEqual(morning.end_reason, "Vehicle")
        self.assertEqual(overnight.parent_id, "parent-1")
        self.assertEqual(overnight.charger_id, CHARGER)
        # New York's December offset for these specific fixture dates.
        eastern = timezone(timedelta(hours=-5))
        times = [t.astimezone(eastern).strftime("%m-%d %H:%M")
                 for e in (overnight, morning) for t in (e.start, e.end)]
        self.assertEqual(times, ["12-10 20:00", "12-10 23:44", "12-11 05:45", "12-11 06:14"])

    def test_open_parent_and_offset(self):
        self.parent["plug_out"] = None
        self.children[2]["interval"]["start"] = "2026-12-11T05:45:06.672-05:00"
        event = parse_history(self.data, CHARGER)[0]
        self.assertIsNone(event.plug_out)
        self.assertIs(event.start.tzinfo, UTC)
        self.assertEqual(event.start.hour, 10)

    def test_tied_starts(self):
        self.children[2]["interval"]["start"] = self.children[1]["interval"]["start"]
        events = parse_history(self.data, CHARGER)
        self.children.reverse()
        self.assertEqual(parse_history(self.data, CHARGER), events)

    def test_bad_energy(self):
        for value in (None, True, "1", -1, float("inf"), float("nan"), 10**500):
            with self.subTest(value=value), self.assertRaises(InvalidHistory):
                self.children[-1]["energy_kwhs"] = value
                parse_history(self.data, CHARGER)

    def test_incomplete_or_invalid_child(self):
        for end in (None, "bad", "2026-12-11T11:14:51", "2026-12-10T10:00:00Z"):
            with self.subTest(end=end), self.assertRaises(InvalidHistory):
                self.children[-1]["interval"]["end"] = end
                parse_history(self.data, CHARGER)

    def test_incomplete_envelopes(self):
        for success in ([], None, [{}], [{"device_id": CHARGER, "sessions": [None]}],
                        [{"device_id": "other", "sessions": []}]):
            with self.subTest(success=success), self.assertRaises(InvalidHistory):
                parse_history({"success": success, "error": []}, CHARGER)
        del self.data["error"]
        with self.assertRaises(InvalidHistory):
            parse_history(self.data, CHARGER)

    def test_missing_id(self):
        del self.children[-1]["session_id"]
        with self.assertRaises(InvalidHistory):
            parse_history(self.data, CHARGER)

    def test_duplicate_and_conflicting_events(self):
        self.children.append(dict(self.children[0]))
        self.assertEqual(len(parse_history(self.data, CHARGER)), 3)
        self.children[-1]["energy_kwhs"] = 9
        with self.assertRaises(InvalidHistory):
            parse_history(self.data, CHARGER)
