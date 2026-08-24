"""Manage danger-premonition reminders for the T-Display-S3.

The bridge (wa_bridge.py --watch) fires due reminders automatically; this tool
just edits the store and can preview an alarm on the board.

    python remind.py add "Take the potion" --in 30m
    python remind.py add "Ritual at dusk" --at "18:00" --color FF4D6D
    python remind.py add "Stand-up" --at "09:30" --repeat weekdays
    python remind.py list
    python remind.py rm 3
    python remind.py test "The fog thickens"      # show an alarm now (not stored)

Durations for --in: 30m, 2h, 1h30m, 1d, or a bare number (minutes).
Times for --at: '2026-08-24 18:00', '24/08 18:00', or '18:00' (today/tomorrow).
"""
import argparse
import time
from datetime import datetime

import serial  # pip install pyserial
from serial.tools import list_ports

import reminders as R

ESP_VID = 0x303A


# ---------- serial (reset-safe open, same as notify.py) ----------
def resolve_port(preferred):
    ports = list(list_ports.comports())
    for p in ports:
        if p.vid == ESP_VID:
            return p.device
    for p in ports:
        if p.device == preferred:
            return preferred
    return None


def open_port(port, baud):
    ser = serial.Serial()
    ser.port = port
    ser.baudrate = baud
    ser.timeout = 1
    ser.write_timeout = 2
    ser.dtr = False
    ser.rts = False
    ser.open()
    return ser


def send_now(line, port, baud):
    dev = resolve_port(port)
    if dev is None:
        print("No ESP32-S3 board found on any serial port.")
        return False
    ser = open_port(dev, baud)
    try:
        time.sleep(0.3)
        ser.write((line + "\n").encode("utf-8"))
        ser.flush()
        print(f"sent -> {dev}")
        return True
    finally:
        ser.close()


# ---------- commands ----------
def cmd_add(args):
    try:
        when = R.parse_when(at=args.at, in_=getattr(args, "in"))
    except ValueError as e:
        print(f"error: {e}")
        return
    if args.repeat not in R.REPEATS:
        print(f"error: --repeat must be one of {', '.join(R.REPEATS)}")
        return
    r = R.add(args.text, when, title=args.title, color=args.color,
              repeat=args.repeat)
    rep = "" if r["repeat"] == "none" else f"  [{r['repeat']}]"
    print(f"#{r['id']}  {r['when'].replace('T', ' ')}{rep}  {r['title']}: "
          f"{r['text']}")


def cmd_list(args):
    reminders = sorted(R.load(), key=lambda r: r.get("when", ""))
    if not reminders:
        print("No reminders. Add one:  python remind.py add \"...\" --in 30m")
        return
    now = datetime.now()
    print(f"{'ID':>3}  {'WHEN':<19}  {'REPEAT':<8}  STATUS   TITLE / TEXT")
    print("-" * 72)
    for r in reminders:
        when = r.get("when", "").replace("T", " ")
        rep = r.get("repeat", "none")
        if r.get("fired"):
            status = "done"
        else:
            try:
                due = datetime.strptime(r["when"], R.ISO) <= now
            except (KeyError, ValueError):
                due = False
            status = "DUE" if due else "armed"
        text = r.get("text", "")
        if len(text) > 30:
            text = text[:29] + "…"
        print(f"{r.get('id', 0):>3}  {when:<19}  {rep:<8}  {status:<7}  "
              f"{r.get('title', 'Reminder')}: {text}")


def cmd_rm(args):
    n = R.remove(args.id)
    print(f"removed {n} reminder(s)." if n else f"no reminder with id {args.id}.")


def cmd_test(args):
    line = R.encode_alarm(args.title, args.text, args.color)
    send_now(line, args.port, args.baud)


def main():
    p = argparse.ArgumentParser(description="Manage T-Display-S3 reminders")
    p.add_argument("--port", default="COM4", help="serial port (auto by USB id)")
    p.add_argument("--baud", type=int, default=115200)
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="add a reminder")
    a.add_argument("text", help="reminder text (the premonition)")
    a.add_argument("--title", default="Reminder", help="short title")
    a.add_argument("--at", help="wall-clock time, e.g. '18:00' or '2026-08-24 18:00'")
    a.add_argument("--in", help="duration from now, e.g. 30m, 2h, 1h30m")
    a.add_argument("--color", default=R.DEFAULT_COLOR, help="RRGGBB accent color")
    a.add_argument("--repeat", default="none",
                   help="none | daily | weekdays | weekly")
    a.set_defaults(func=cmd_add)

    ls = sub.add_parser("list", help="list reminders")
    ls.set_defaults(func=cmd_list)

    rm = sub.add_parser("rm", help="remove a reminder by id")
    rm.add_argument("id", type=int)
    rm.set_defaults(func=cmd_rm)

    t = sub.add_parser("test", help="show an alarm on the board now (not stored)")
    t.add_argument("text", nargs="?", default="A premonition of danger.",
                   help="alarm text")
    t.add_argument("--title", default="Premonition")
    t.add_argument("--color", default=R.DEFAULT_COLOR)
    t.set_defaults(func=cmd_test)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
