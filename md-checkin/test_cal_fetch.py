"""Offline tests for cal_fetch.py. Run: python3 test_cal_fetch.py"""
import datetime as dt
import unittest
from zoneinfo import ZoneInfo

import cal_fetch as cf

HOME = ZoneInfo("Europe/London")
TODAY = dt.date(2026, 11, 23)   # a Monday

FEED = "\r\n".join([
    "BEGIN:VCALENDAR",
    "X-WR-CALNAME:Kim",
    "BEGIN:VTIMEZONE", "TZID:Europe/London", "END:VTIMEZONE",
    # Weekly class, Mondays 10:00 London, one week cancelled, one moved
    "BEGIN:VEVENT", "UID:class",
    "DTSTART;TZID=Europe/London:20261005T100000",
    "DTEND;TZID=Europe/London:20261005T120000",
    "RRULE:FREQ=WEEKLY;BYDAY=MO;UNTIL=20261221",
    "EXDATE;TZID=Europe/London:20261130T100000",
    "SUMMARY:Life drawing\\, Herne Bay",
    "LOCATION:Bay Arts\\nRoom 2",
    "BEGIN:VALARM", "TRIGGER:-PT15M", "SUMMARY:alarm text", "END:VALARM",
    "END:VEVENT",
    "BEGIN:VEVENT", "UID:class",
    "RECURRENCE-ID;TZID=Europe/London:20261207T100000",
    "DTSTART;TZID=Europe/London:20261208T140000",
    "DTEND;TZID=Europe/London:20261208T160000",
    "SUMMARY:Life drawing (moved)",
    "END:VEVENT",
    # UTC timed event, folded long title
    "BEGIN:VEVENT", "UID:call",
    "DTSTART:20261123T153000Z", "DURATION:PT45M",
    "X-GOOGLE-CONFERENCE:https://meet.google.com/abc-defg-hij",
    "DESCRIPTION:Agenda: https://example.com/doc. Notes after.",
    "SUMMARY:Call with Jo about the very long and wonderfully detailed spr",
    " ing booking",
    "END:VEVENT",
    # Multi-day all-day
    "BEGIN:VEVENT", "UID:fair",
    "DTSTART;VALUE=DATE:20261124", "DTEND;VALUE=DATE:20261127",
    "SUMMARY:Print fair",
    "DESCRIPTION:Details at https://fair.example.org/2026.",
    "END:VEVENT",
    # Cancelled
    "BEGIN:VEVENT", "UID:gone", "STATUS:CANCELLED",
    "DTSTART:20261123T090000Z", "DTEND:20261123T100000Z", "SUMMARY:Cancelled thing",
    "END:VEVENT",
    # Daily all-day repeat with plain-date UNTIL, floating time event
    "BEGIN:VEVENT", "UID:walk",
    "DTSTART;VALUE=DATE:20261120", "RRULE:FREQ=DAILY;UNTIL=20261124",
    "SUMMARY:Walk the dog",
    "END:VEVENT",
    "BEGIN:VEVENT", "UID:float",
    "DTSTART:20261125T083000", "DTEND:20261125T090000", "SUMMARY:Floating",
    "END:VEVENT",
    # Out of window
    "BEGIN:VEVENT", "UID:old",
    "DTSTART:20250101T090000Z", "DTEND:20250101T100000Z", "SUMMARY:Old",
    "END:VEVENT",
    # Late-night event crossing midnight
    "BEGIN:VEVENT", "UID:late",
    "DTSTART;TZID=Europe/London:20261126T230000",
    "DTEND;TZID=Europe/London:20261127T010000", "SUMMARY:Night drawing",
    "END:VEVENT",
    "END:VCALENDAR", ""])


def build(days=21, feeds=None, today=TODAY):
    return cf.build(feeds or [("", "x")], today, days, HOME, getter=lambda u: FEED)


def day(data, iso):
    return next(d for d in data["days"] if d["date"] == iso)["events"]


def titles(data, iso):
    return [e["title"] for e in day(data, iso)]


class Tests(unittest.TestCase):
    def test_repeats_exdate_and_moved(self):
        d = build()
        self.assertIn("Life drawing, Herne Bay", titles(d, "2026-11-23"))
        self.assertEqual(titles(d, "2026-11-30"), [], "cancelled week")
        self.assertNotIn("Life drawing, Herne Bay", titles(d, "2026-12-07"), "moved week gone")
        self.assertIn("Life drawing (moved)", titles(d, "2026-12-08"))
        self.assertIn("Life drawing, Herne Bay", titles(d, "2026-12-14"), "UNTIL inclusive")

    def test_times_and_text(self):
        ev = day(build(), "2026-11-23")
        cls = next(e for e in ev if e["title"].startswith("Life"))
        self.assertEqual((cls["startTime"], cls["endTime"]), ("10:00", "12:00"))
        self.assertEqual(cls["location"], "Bay Arts\nRoom 2")
        self.assertEqual(cls["calendar"], "Kim")
        call = next(e for e in ev if e["title"].startswith("Call"))
        self.assertTrue(call["title"].endswith("spring booking"), "folded line joined")
        self.assertEqual((call["startTime"], call["endTime"]), ("15:30", "16:15"), "UTC to London, DURATION")

    def test_links(self):
        d = build()
        call = next(e for e in day(d, "2026-11-23") if e["title"].startswith("Call"))
        self.assertEqual(call["link"], "https://meet.google.com/abc-defg-hij", "video call wins")
        fair = day(d, "2026-11-24")[0]
        self.assertEqual(fair["link"], "https://fair.example.org/2026", "trailing full stop trimmed")
        cls = next(e for e in day(d, "2026-11-23") if e["title"].startswith("Life"))
        self.assertEqual(cls["link"], "")

    def test_all_day(self):
        d = build()
        for iso in ["2026-11-24", "2026-11-25", "2026-11-26"]:
            self.assertIn("Print fair", titles(d, iso))
        self.assertNotIn("Print fair", titles(d, "2026-11-27"), "DTEND is exclusive")
        self.assertEqual(titles(d, "2026-11-24")[0], "Print fair", "all-day sorts first")
        self.assertIn("Walk the dog", titles(d, "2026-11-24"))
        self.assertNotIn("Walk the dog", titles(d, "2026-11-25"), "date-only UNTIL")

    def test_cancelled_floating_old(self):
        d = build()
        self.assertNotIn("Cancelled thing", titles(d, "2026-11-23"))
        self.assertEqual(day(d, "2026-11-25")[-1]["startTime"], "08:30")
        self.assertFalse(any("Old" == t for x in d["days"] for t in [e["title"] for e in x["events"]]))

    def test_crossing_midnight(self):
        d = build()
        a = next(e for e in day(d, "2026-11-26") if e["title"] == "Night drawing")
        b = next(e for e in day(d, "2026-11-27") if e["title"] == "Night drawing")
        self.assertTrue(a["endsAfter"] and b["startsBefore"])

    def test_dst_wall_clock(self):
        # Class started in October (BST); still 10:00 local after clocks change.
        d = build(today=dt.date(2026, 10, 26), days=0)
        self.assertEqual(day(d, "2026-10-26")[0]["startTime"], "10:00")

    def test_duplicate_feeds_and_errors(self):
        d = cf.build([("A", "x"), ("B", "x")], TODAY, 0, HOME, getter=lambda u: FEED)
        self.assertEqual(titles(d, "2026-11-23").count("Life drawing, Herne Bay"), 1)

        def bad(u):
            raise OSError("boom")
        d = cf.build([("Work", "x")], TODAY, 0, HOME, getter=bad)
        self.assertEqual(d["errors"], ["Work: boom"])

    def test_unfold_and_quotes(self):
        self.assertEqual(cf.parse_prop('X;ALTREP="http://a:b":v'), ("X", {"ALTREP": "http://a:b"}, "v"))
        self.assertEqual(cf.parse_duration("P1DT2H"), dt.timedelta(days=1, hours=2))


if __name__ == "__main__":
    unittest.main(verbosity=1)
