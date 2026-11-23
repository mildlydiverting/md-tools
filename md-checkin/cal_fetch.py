#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["python-dateutil"]
# ///
"""
cal_fetch.py: read iCal feeds, write calendar-data.js for the Three Things
page. Runs and exits; no server.

Feeds
  One per line in calendar-feeds.txt (same folder, gitignored):
      Kim | https://calendar.google.com/calendar/ical/.../basic.ics
      Holidays | https://calendar.google.com/calendar/ical/en-gb.uk%23holiday.../basic.ics
  The name before | is optional. Blank lines and # comments are ignored.
  Google: Settings > your calendar > Integrate calendar >
  "Secret address in iCal format". Treat it like a password.

Run
  python3 cal_fetch.py             today + 7 days
  python3 cal_fetch.py --days 14
  uv run cal_fetch.py              (installs python-dateutil for you)
Needs python-dateutil:  python3 -m pip install --user python-dateutil

What it handles
  Repeating events (RRULE, RDATE), cancelled repeats (EXDATE), single
  repeats moved or edited (RECURRENCE-ID), cancelled events, all-day and
  multi-day events, time zones (TZID, UTC, floating), DURATION, folded
  lines and escaped text. An event shows on every day it overlaps.

Changelog
  v1.1 (2026-11-23): Each event carries one "link": a video call, the
                     event URL, or the first link in its description.
  v1.0 (2026-11-23): First version.
"""

import argparse
import datetime as dt
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    from dateutil.rrule import rrulestr
except ImportError:
    sys.exit("cal_fetch.py needs python-dateutil.\n"
             "Install it with:  python3 -m pip install --user python-dateutil\n"
             "or run it with:   uv run cal_fetch.py")

VERSION = "1.1"
HERE = Path(__file__).resolve().parent
FEEDS_FILE = HERE / "calendar-feeds.txt"
OUT_FILE = HERE / "calendar-data.js"
HOME_TZ = "Europe/London"
UTC = dt.timezone.utc


# ---- Reading the iCal text --------------------------------------------

def unfold(text):
    """Join folded lines (a line starting with space or tab continues the
    one before)."""
    out = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line[:1] in (" ", "\t") and out:
            out[-1] += line[1:]
        elif line:
            out.append(line)
    return out


def parse_prop(line):
    """'DTSTART;TZID=Europe/London:20261123T100000' ->
    ('DTSTART', {'TZID': 'Europe/London'}, '20261123T100000').
    Colons inside quoted parameter values don't end the name part."""
    in_q = False
    for i, ch in enumerate(line):
        if ch == '"':
            in_q = not in_q
        elif ch == ":" and not in_q:
            head, value = line[:i], line[i + 1:]
            break
    else:
        return None
    parts = head.split(";")
    params = {}
    for p in parts[1:]:
        if "=" in p:
            k, v = p.split("=", 1)
            params[k.upper()] = v.strip('"')
    return parts[0].upper(), params, value


def unescape(s):
    return re.sub(r"\\([\\;,nN])",
                  lambda m: "\n" if m.group(1) in "nN" else m.group(1), s)


def events_from(text):
    """Each VEVENT as a dict of property name -> list of (params, value).
    Calendar name from X-WR-CALNAME, if any."""
    events, cur, depth, cal_name = [], None, 0, None
    for line in unfold(text):
        p = parse_prop(line)
        if not p:
            continue
        name, params, value = p
        if name == "BEGIN":
            if value.upper() == "VEVENT":
                cur, depth = {}, 0
            elif cur is not None:
                depth += 1                 # VALARM etc. inside an event
        elif name == "END":
            if cur is not None and value.upper() == "VEVENT" and depth == 0:
                events.append(cur)
                cur = None
            elif cur is not None:
                depth -= 1
        elif cur is not None and depth == 0:
            cur.setdefault(name, []).append((params, value))
        elif name == "X-WR-CALNAME":
            cal_name = unescape(value)
    return events, cal_name


# ---- Dates and times ---------------------------------------------------

def zone(name, fallback):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return fallback


def parse_when(params, value, home):
    """-> (aware datetime, all_day). All-day dates become midnight in the
    home zone, so everything compares on one timeline."""
    value = value.strip()
    if params.get("VALUE", "").upper() == "DATE" or re.fullmatch(r"\d{8}", value):
        d = dt.datetime.strptime(value[:8], "%Y%m%d")
        return d.replace(tzinfo=home), True
    utc = value.endswith("Z")
    d = dt.datetime.strptime(value.rstrip("Z")[:15], "%Y%m%dT%H%M%S")
    if utc:
        return d.replace(tzinfo=UTC), False
    if "TZID" in params:
        return d.replace(tzinfo=zone(params["TZID"], home)), False
    return d.replace(tzinfo=home), False          # floating time


def parse_many(entries, home):
    """EXDATE / RDATE lines may each hold a comma-separated list."""
    out = []
    for params, value in entries or []:
        for v in value.split(","):
            if v.strip():
                out.append(parse_when(params, v, home)[0])
    return out


def parse_duration(s):
    m = re.fullmatch(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", s.strip())
    if not m:
        return None
    sign = -1 if m.group(1) == "-" else 1
    w, d, h, mi, se = (int(x or 0) for x in m.groups()[1:])
    return sign * dt.timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=se)


def fix_until(rule, start, all_day):
    """dateutil wants UNTIL in UTC when DTSTART has a zone. Feeds often
    give a plain date (all-day) or a local time instead."""
    def repl(m):
        v = m.group(1)
        if v.endswith("Z"):
            return "UNTIL=" + v
        if re.fullmatch(r"\d{8}", v):            # whole day, inclusive
            d = dt.datetime.strptime(v, "%Y%m%d").replace(tzinfo=start.tzinfo)
            d = d + dt.timedelta(days=1) - dt.timedelta(seconds=1)
        else:
            d = dt.datetime.strptime(v[:15], "%Y%m%dT%H%M%S").replace(tzinfo=start.tzinfo)
        return "UNTIL=" + d.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return re.sub(r"UNTIL=([0-9TZ]+)", repl, rule)


# ---- Expanding events into occurrences --------------------------------

def first(ev, name, default=None):
    v = ev.get(name)
    return v[0] if v else default


def occurrences(events, cal_name, win_start, win_end, home):
    """Every occurrence overlapping [win_start, win_end)."""
    moved = {}      # (uid, original start) -> True, for repeats edited separately
    for ev in events:
        rid = first(ev, "RECURRENCE-ID")
        uid = first(ev, "UID", ({}, ""))[1]
        if rid:
            moved[(uid, parse_when(rid[0], rid[1], home)[0])] = True

    out = []
    for ev in events:
        status = first(ev, "STATUS", ({}, ""))[1].upper()
        if status == "CANCELLED" or not first(ev, "DTSTART"):
            continue
        uid = first(ev, "UID", ({}, ""))[1]
        start, all_day = parse_when(*first(ev, "DTSTART"), home)
        if first(ev, "DTEND"):
            end = parse_when(*first(ev, "DTEND"), home)[0]
        elif first(ev, "DURATION"):
            end = start + (parse_duration(first(ev, "DURATION")[1]) or dt.timedelta())
        else:
            end = start + (dt.timedelta(days=1) if all_day else dt.timedelta())
        length = end - start

        if first(ev, "RRULE") and not first(ev, "RECURRENCE-ID"):
            rule = rrulestr(fix_until(first(ev, "RRULE")[1], start, all_day),
                            dtstart=start, forceset=True)
            for r in parse_many(ev.get("RDATE"), home):
                rule.rdate(r)
            for x in parse_many(ev.get("EXDATE"), home):
                rule.exdate(x)
            # Start a little early so events already running are caught.
            starts = rule.between(win_start - length - dt.timedelta(seconds=1), win_end)
            starts = [s for s in starts if (uid, s) not in moved]
        else:
            starts = [start]

        summary = unescape(first(ev, "SUMMARY", ({}, ""))[1]) or "(no title)"
        location = unescape(first(ev, "LOCATION", ({}, ""))[1])
        link = event_link(ev)
        for s in starts:
            e = s + length
            # Overlap test; a zero-length event counts at its start.
            if s < win_end and (e > win_start or (e == s and s >= win_start)):
                out.append({"uid": uid, "start": s, "end": e, "allDay": all_day,
                            "title": summary, "location": location, "link": link,
                            "calendar": cal_name or ""})
    return out


URL_RE = re.compile(r"https?://[^\s<>\"']+")


def event_link(ev):
    """The one link worth a click: a video call if there is one, else the
    event's URL, else the first web link in its description."""
    for name in ("X-GOOGLE-CONFERENCE", "URL"):
        v = first(ev, name)
        if v and URL_RE.match(v[1].strip()):
            return v[1].strip()
    desc = unescape(first(ev, "DESCRIPTION", ({}, ""))[1])
    m = URL_RE.search(desc)
    return m.group(0).rstrip(".,;:)]") if m else ""


def by_day(occs, today, days, home):
    """Group into days; an event appears on every day it overlaps.
    All-day first, then by start time. Duplicates across feeds dropped."""
    out = []
    for i in range(days + 1):
        d = today + dt.timedelta(days=i)
        d0 = dt.datetime(d.year, d.month, d.day, tzinfo=home)
        d1 = d0 + dt.timedelta(days=1)
        seen, evs = set(), []
        for o in occs:
            hit = o["start"] < d1 and (o["end"] > d0 or (o["end"] == o["start"] and o["start"] >= d0))
            key = (o["uid"], o["start"], o["title"])
            if not hit or key in seen:
                continue
            seen.add(key)
            s, e = o["start"].astimezone(home), o["end"].astimezone(home)
            evs.append({
                "title": o["title"],
                "allDay": o["allDay"],
                "start": s.isoformat(),
                "end": e.isoformat(),
                "startTime": "" if o["allDay"] else s.strftime("%H:%M"),
                "endTime": "" if o["allDay"] or e == s else e.strftime("%H:%M"),
                "startsBefore": s < d0,           # carried over from an earlier day
                "endsAfter": e > d1,
                "location": o["location"],
                "link": o["link"],
                "calendar": o["calendar"],
            })
        evs.sort(key=lambda x: (not x["allDay"], x["start"], x["title"].lower()))
        out.append({"date": d.isoformat(), "events": evs})
    return out


# ---- Feeds and output --------------------------------------------------

def read_feeds(path):
    if not path.exists():
        sys.exit(f"No feeds file. Create {path.name} next to this script, "
                 "one iCal link per line (see the top of this file).")
    feeds = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, url = (x.strip() for x in line.split("|", 1)) if "|" in line else ("", line)
        url = re.sub(r"^webcal://", "https://", url)
        feeds.append((name, url))
    return feeds


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "md-checkin/" + VERSION})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def build(feeds, today, days, home, getter=fetch):
    d0 = dt.datetime(today.year, today.month, today.day, tzinfo=home)
    win_start, win_end = d0, d0 + dt.timedelta(days=days + 1)
    occs, errors = [], []
    for name, url in feeds:
        try:
            events, cal_name = events_from(getter(url))
            occs += occurrences(events, name or cal_name, win_start, win_end, home)
        except Exception as e:                  # one bad feed shouldn't stop the rest
            # Never echo the link itself: a secret iCal address is a password.
            label = name or (urllib.parse.urlsplit(url).hostname or "feed")
            errors.append(f"{label}: {e}")
    return {
        "version": VERSION,
        "generated": dt.datetime.now(home).isoformat(timespec="minutes"),
        "timezone": str(home),
        "days": by_day(occs, today, days, home),
        "errors": errors,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description="iCal feeds -> calendar-data.js")
    p.add_argument("--days", type=int, default=7, help="days after today (default 7)")
    p.add_argument("--date", help="act as if today were YYYY-MM-DD")
    p.add_argument("--feeds", default=str(FEEDS_FILE))
    p.add_argument("--out", default=str(OUT_FILE))
    p.add_argument("--tz", default=HOME_TZ)
    a = p.parse_args(argv)

    home = ZoneInfo(a.tz)
    today = dt.date.fromisoformat(a.date) if a.date else dt.datetime.now(home).date()
    data = build(read_feeds(Path(a.feeds)), today, a.days, home)
    js = ("// Written by cal_fetch.py. Do not edit by hand.\n"
          "window.CHECKIN_CALENDAR = " + json.dumps(data, indent=2, ensure_ascii=False) + ";\n")
    out = Path(a.out)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(js, encoding="utf-8")
    tmp.replace(out)                       # atomic: the page never reads half a file
    n = sum(len(d["events"]) for d in data["days"])
    print(f"Wrote {out.name}: {n} events over {a.days + 1} days.")
    for e in data["errors"]:
        print("Problem with feed", e, file=sys.stderr)
    return 1 if data["errors"] and not n else 0


if __name__ == "__main__":
    sys.exit(main())
