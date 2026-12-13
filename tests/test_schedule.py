"""Local clock behavior with a small, offline 2026 Eastern time-zone fixture."""

from datetime import UTC, datetime
from io import BytesIO
import struct
import unittest
from zoneinfo import ZoneInfo

from custom_components.chargebuddy_companion.const import DEFAULT_OPTIONS
from custom_components.chargebuddy_companion.schedule import enabled_times, surrounding_slots


def eastern_2026():
    # TZif v1 with the March and November US Eastern transitions. Windows
    # Python does not always ship an IANA timezone database.
    spring = int(datetime(2026, 3, 8, 7, tzinfo=UTC).timestamp())
    fall = int(datetime(2026, 11, 1, 6, tzinfo=UTC).timestamp())
    data = (
        b"TZif" + bytes(16) + struct.pack(">6i", 0, 0, 0, 2, 2, 8)
        + struct.pack(">iiBB", spring, fall, 1, 0)
        + struct.pack(">iBBiBB", -18000, 0, 0, -14400, 1, 4)
        + b"EST\0EDT\0"
    )
    return ZoneInfo.from_file(BytesIO(data))


class ScheduleTests(unittest.TestCase):
    def test_switches_and_duplicate_times(self):
        for changes, expected in [
            ({}, ["07:00:00", "19:00:00"]),
            ({"automatic_sync": False}, []),
            ({"second_enabled": False}, ["07:00:00"]),
            ({"first_enabled": False}, ["19:00:00"]),
            ({"first_enabled": False, "second_enabled": False}, []),
            ({"second_time": "07:00"}, ["07:00:00"]),
        ]:
            self.assertEqual(enabled_times(DEFAULT_OPTIONS | changes), expected)

    def test_spring_gap(self):
        local = datetime(2026, 3, 8, 1, 59, tzinfo=eastern_2026())
        self.assertEqual(surrounding_slots(local, ["02:30:00"]), (
            datetime(2026, 3, 7, 7, 30, tzinfo=UTC),
            datetime(2026, 3, 9, 6, 30, tzinfo=UTC),
        ))

    def test_fall_fold(self):
        local = datetime(2026, 11, 1, 1, 15, fold=1, tzinfo=eastern_2026())
        self.assertEqual(surrounding_slots(local, ["01:30:00"]), (
            datetime(2026, 11, 1, 5, 30, tzinfo=UTC),
            datetime(2026, 11, 2, 6, 30, tzinfo=UTC),
        ))
