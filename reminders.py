"""Reminder store + alarm encoding for the Crimson Moon Notifier.

A reminder is a *danger premonition*: at its due time the PC bridge forwards it
to the board, which raises a full-screen crimson warning that clears only when
BOTH buttons are held. No Wi-Fi, no cloud, no Windows scheduler -- the running
bridge simply checks this file every poll and fires what is due.

Stored in reminders.json next to this file:

    {
      "reminders": [
        {"id": 1, "title": "Reminder", "text": "Take the potion",
         "when": "2026-08-24T18:00:00", "color": "9A2634",
         "repeat": "none", "fired": false}
      ]
    }

Times are naive LOCAL time -- the same frame the board clock runs in (the bridge
syncs the board to local time). Both remind.py (the CLI/GUI) and wa_bridge.py
(the firing loop) import this module; it has no side effects on import.
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta


def _base_dir():
    """Folder holding reminders.json -- shared by the bridge and the app.

    The bridge and config.json live in this project folder, and reminders.json
    sits alongside them. Resolution order:
      1. $CRIMSON_NOTIFIER_HOME (explicit override),
      2. when running as the packaged .exe, the baked-in `_home.HOME` that
         build_app.py wrote (so the .exe points back at this install wherever
         it is placed), falling back to the .exe's own folder,
      3. otherwise this file's directory (the normal run-from-source case).
    """
    env = os.environ.get("CRIMSON_NOTIFIER_HOME")
    if env:
        return env
    if getattr(sys, "frozen", False):          # packaged app
        try:
            from _home import HOME
            return HOME
        except Exception:
            return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def home_path(name):
    """A path to `name` in the shared install folder (config.json, reminders.json)."""
    return os.path.join(_base_dir(), name)


REMINDERS_PATH = os.path.join(_base_dir(), "reminders.json")

# serial record separators (must match notifier.ino / wa_bridge.py)
FSEP = "\x1f"
NLENC = "\x1e"

DEFAULT_COLOR = "9A2634"          # crimson -- the color of an omen
REPEATS = ("none", "daily", "weekdays", "weekly")
ISO = "%Y-%m-%dT%H:%M:%S"


# ---------- store I/O ----------
def load():
    """Return the reminder list (empty if the file is missing or corrupt)."""
    try:
        with open(REMINDERS_PATH, encoding="utf-8") as f:
            return json.load(f).get("reminders", [])
    except (OSError, ValueError):
        return []


def save(reminders):
    os.makedirs(os.path.dirname(REMINDERS_PATH), exist_ok=True)
    with open(REMINDERS_PATH, "w", encoding="utf-8") as f:
        json.dump({"reminders": reminders}, f, indent=2, ensure_ascii=False)


def next_id(reminders):
    return max((r.get("id", 0) for r in reminders), default=0) + 1


# ---------- time parsing ----------
_DUR = re.compile(r"(\d+)\s*([dhms])", re.I)


def parse_duration(s):
    """'30m' / '2h' / '1h30m' / '1d' / '90' (bare = minutes) -> timedelta."""
    s = s.strip().lower()
    if s.isdigit():
        return timedelta(minutes=int(s))
    total = timedelta()
    matched = False
    for num, unit in _DUR.findall(s):
        matched = True
        n = int(num)
        total += {"d": timedelta(days=n), "h": timedelta(hours=n),
                  "m": timedelta(minutes=n), "s": timedelta(seconds=n)}[unit]
    if not matched:
        raise ValueError(f"bad duration {s!r} (try 30m, 2h, 1h30m, 90)")
    return total


def parse_at(s, now=None):
    """A wall-clock time -> naive local datetime.

    Accepts '2026-08-24 18:00[:SS]', '24/08/2026 18:00', '24/08 18:00',
    or a bare time '18:00[:SS]' (today, or tomorrow if already past).
    """
    now = now or datetime.now()
    s = s.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
                "%d/%m/%Y %H:%M", "%d/%m %H:%M"):
        try:
            dt = datetime.strptime(s, fmt)
            if "%Y" not in fmt:
                dt = dt.replace(year=now.year)
            return dt
        except ValueError:
            pass
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            t = datetime.strptime(s, fmt).time()
            dt = now.replace(hour=t.hour, minute=t.minute,
                             second=t.second, microsecond=0)
            return dt + timedelta(days=1) if dt <= now else dt
        except ValueError:
            pass
    raise ValueError(f"bad time {s!r} (try '2026-08-24 18:00' or '18:00')")


def parse_when(at=None, in_=None, now=None):
    """Resolve --at / --in into a naive local datetime."""
    now = now or datetime.now()
    if in_:
        return now + parse_duration(in_)
    if at:
        return parse_at(at, now)
    raise ValueError("give a time with --at or --in")


def advance(dt, repeat, now=None):
    """Next occurrence strictly after `now`, or None for a one-shot."""
    now = now or datetime.now()
    if repeat == "weekdays":
        nxt = dt + timedelta(days=1)
        while nxt <= now or nxt.weekday() >= 5:      # skip Sat(5)/Sun(6)
            nxt += timedelta(days=1)
        return nxt
    step = {"daily": timedelta(days=1), "weekly": timedelta(days=7)}.get(repeat)
    if not step:
        return None
    nxt = dt
    while nxt <= now:
        nxt += step
    return nxt


# ---------- firing ----------
def collect_due(reminders, now=None):
    """Mutate `reminders` in place; return (due_snapshots, changed).

    Each due reminder is either advanced to its next occurrence (repeating) or
    marked fired (one-shot). The returned snapshots are what to send now.
    """
    now = now or datetime.now()
    due, changed = [], False
    for r in reminders:
        if r.get("fired"):
            continue
        try:
            when = datetime.strptime(r["when"], ISO)
        except (KeyError, ValueError):
            continue
        if when <= now:
            due.append(dict(r))
            nxt = advance(when, r.get("repeat", "none"), now)
            if nxt:
                r["when"] = nxt.strftime(ISO)
                r["fired"] = False
            else:
                r["fired"] = True
            changed = True
    return due, changed


# ---------- mutations used by the CLI/GUI ----------
def add(text, when_dt, title="Reminder", color=DEFAULT_COLOR, repeat="none"):
    reminders = load()
    r = {
        "id": next_id(reminders),
        "title": (title or "Reminder").strip() or "Reminder",
        "text": text or "",
        "when": when_dt.strftime(ISO),
        "color": (color or DEFAULT_COLOR).replace("#", "").upper(),
        "repeat": repeat if repeat in REPEATS else "none",
        "fired": False,
    }
    reminders.append(r)
    save(reminders)
    return r


def remove(reminder_id):
    reminders = load()
    kept = [r for r in reminders if r.get("id") != reminder_id]
    save(kept)
    return len(reminders) - len(kept)


# ---------- serial encoding ----------
def encode_alarm(title, text, when=""):
    """Build a '~ALARM ' record: '~ALARM <HH:MM>\\x1f<title>\\x1f<body>'.

    `when` is the reminder's scheduled time (shown in the band); pass "" to omit.
    """
    title = (title or "Reminder").replace(FSEP, " ").replace(NLENC, " ")
    title = title.replace("\r", " ").replace("\n", " ").strip() or "Reminder"
    body = (text or "").replace(FSEP, " ")
    body = body.replace("\r\n", NLENC).replace("\r", NLENC).replace("\n", NLENC)
    when = (when or "").replace(FSEP, " ").replace("\n", " ").strip()
    return f"~ALARM {when}{FSEP}{title}{FSEP}{body}"


def when_hhmm(reminder):
    """Extract 'HH:MM' from a reminder's ISO `when` field (or '')."""
    w = reminder.get("when", "")
    return w[11:16] if len(w) >= 16 else ""
