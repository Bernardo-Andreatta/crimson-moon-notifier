"""WhatsApp -> T-Display-S3 bridge (Windows notification listener).

Reads WhatsApp Desktop toast notifications from the Windows Action Center,
keeps only those from whitelisted contacts, and forwards them to the board
over serial as "Title|Message".

Modes:
    python wa_bridge.py --list
        Show current notifications (WhatsApp shown in full; other apps by
        name only). Use this to see how your contacts' names appear.

    python wa_bridge.py --watch --contacts "Mom,Alice,Work Group"
        Forward new WhatsApp messages from those contacts to the board.
        Omit --contacts to forward ALL WhatsApp messages.

First run pops a Windows consent dialog ("let this app access your
notifications") -- click Yes once.

Requires: pip install winsdk pyserial
WhatsApp must be the Desktop app with "Show preview" enabled.
"""
import argparse
import asyncio
import json
import os
import time

import serial
from serial.tools import list_ports
from winsdk.windows.ui.notifications.management import (
    UserNotificationListener, UserNotificationListenerAccessStatus)
from winsdk.windows.ui.notifications import NotificationKinds, KnownNotificationBindings

import reminders as R   # danger-premonition reminder store + alarm encoding

ESP_VID = 0x303A   # Espressif USB vendor id (T-Display-S3 native USB-Serial/JTAG)


def resolve_port(preferred):
    """Find the board by USB vendor id so it survives COM-number changes;
    fall back to the preferred COM name if no Espressif device is present."""
    ports = list(list_ports.comports())
    for p in ports:
        if p.vid == ESP_VID:
            return p.device
    for p in ports:
        if p.device == preferred:
            return preferred
    return None


# ---------- serial helpers (same reset-safe open as notify.py) ----------
def open_port(port, baud):
    ser = serial.Serial()
    ser.port = port
    ser.baudrate = baud
    ser.timeout = 1
    ser.write_timeout = 2      # never block forever on a wedged port
    ser.dtr = False
    ser.rts = False
    ser.open()
    return ser


def send_line(ser, line):
    ser.write((line + "\n").encode("utf-8"))
    ser.flush()


def local_epoch():
    lt = time.localtime()
    return int(time.time()) + (lt.tm_gmtoff or 0)


# ---------- contact config (allowlist + per-contact color), live-reloaded ----------
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
_cfg = {"mtime": None, "contacts": []}


def load_contacts():
    """Return the config contact list, or None if config.json is absent."""
    try:
        m = os.path.getmtime(CONFIG_PATH)
    except OSError:
        return None
    if m != _cfg["mtime"]:
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                _cfg["contacts"] = json.load(f).get("contacts", [])
            _cfg["mtime"] = m
        except Exception:
            pass
    return _cfg["contacts"]


def resolve_allowlist(cli_contacts):
    """(allowlist, has_filter). config.json wins; else --contacts; else no filter."""
    contacts = load_contacts()
    if contacts:
        enabled = [{"name": c.get("name", ""), "color": c.get("color", "")}
                   for c in contacts if c.get("enabled", True) and c.get("name")]
        return enabled, True
    if cli_contacts:
        return [{"name": c.strip(), "color": ""} for c in cli_contacts if c.strip()], True
    return [], False


# ---------- record encoding: title \x1f color \x1f message (newlines -> \x1e) ----------
FSEP = "\x1f"
NLENC = "\x1e"


def encode(title, body, color, kind=""):
    title = (title or "").replace(FSEP, " ").replace(NLENC, " ")
    title = title.replace("\r", " ").replace("\n", " ").strip()
    body = (body or "").replace(FSEP, " ")
    body = body.replace("\r\n", NLENC).replace("\r", NLENC).replace("\n", NLENC)
    color = (color or "").replace("#", "").strip()
    kind = (kind or "").strip()
    return f"{title}{FSEP}{color}{FSEP}{kind}{FSEP}{body}"


def match_contact(title, body, allow):
    """Return the matching contact dict (with color) or None."""
    hay = f"{title} {body}".lower()
    for c in allow:
        if c["name"] and c["name"].lower() in hay:
            return c
    return None


def is_group_msg(title, matched):
    """Group toasts show the GROUP as the title and the sender inside the body; direct
    chats show the contact as the title. So if the matched contact isn't in the title,
    it matched via the body sender -> it's a group message."""
    if not matched:
        return False
    return matched["name"].lower() not in (title or "").lower()


# ---------- notification extraction ----------
# WhatsApp fallback toasts that carry no real content -- skip these
GENERIC_TITLES = {"you may have new messages"}


def extract(notif):
    app = ""
    try:
        app = notif.app_info.display_info.display_name or ""
    except Exception:
        pass
    texts = []
    try:
        for b in notif.notification.visual.bindings:
            for el in b.get_text_elements():
                if el.text:
                    texts.append(el.text)
    except Exception:
        pass
    title = texts[0] if texts else ""
    body = " ".join(texts[1:]) if len(texts) > 1 else ""
    return app, title, body


def is_whatsapp(app):
    return "whatsapp" in (app or "").lower()


async def get_listener():
    listener = UserNotificationListener.current
    status = await listener.request_access_async()
    if status != UserNotificationListenerAccessStatus.ALLOWED:
        print(f"Notification access not granted (status={status}).")
        print("Enable it: Settings > Privacy & security > Notifications, "
              "and allow this Python app.")
        return None
    return listener


async def cmd_list():
    listener = await get_listener()
    if not listener:
        return
    toasts = await listener.get_notifications_async(NotificationKinds.TOAST)
    print(f"{len(toasts)} notification(s) currently in the Action Center:\n")
    for n in toasts:
        app, title, body = extract(n)
        if is_whatsapp(app):
            print(f"  [WhatsApp]  contact/title={title!r}  message={body!r}")
        else:
            print(f"  [{app or 'unknown app'}]  (contents hidden)")
    print("\nTip: the WhatsApp 'contact/title' text is what --contacts matches on.")


async def cmd_watch(port, baud, contacts, poll):
    listener = await get_listener()
    if not listener:
        return

    allow0, has_filter0 = resolve_allowlist(contacts)
    who = ", ".join(c["name"] for c in allow0) if has_filter0 else "ALL contacts"
    print("Watching WhatsApp for:", who or "(none configured)", flush=True)

    ser = None
    last_sync = 0.0
    connected_dev = None

    def ensure_serial():
        # detect unplug and (re)connect + re-sync the clock; called every loop
        nonlocal ser, last_sync, connected_dev
        # 1) liveness probe: a stale handle (board yanked) raises here
        if ser is not None:
            try:
                _ = ser.in_waiting
            except Exception:
                try: ser.close()
                except Exception: pass
                ser = None; connected_dev = None
        # 2) bus check: board vanished, or re-enumerated on a different port
        dev = resolve_port(port)
        if ser is not None and (dev is None or dev != connected_dev):
            try: ser.close()
            except Exception: pass
            ser = None; connected_dev = None
        # 3) (re)connect when the board is present and we're not connected
        if ser is None and dev is not None:
            try:
                ser = open_port(dev, baud)
                time.sleep(0.3)
                send_line(ser, f"~SYNC {local_epoch()}")
                last_sync = time.time()
                connected_dev = dev
                print(f"connected to {dev}, clock synced", flush=True)
            except Exception:
                try:
                    if ser is not None:
                        ser.close()
                except Exception:
                    pass
                ser = None; connected_dev = None

    def forward(line):
        nonlocal ser
        if ser is None:
            print(f"board offline, dropped -> {line}", flush=True)
            return
        try:
            send_line(ser, line)
            print(f"forwarded -> {line}", flush=True)
        except Exception:
            try:
                ser.close()
            except Exception:
                pass
            ser = None
            print(f"board disconnected, dropped -> {line}", flush=True)

    def content_key(n, title, body):
        # Dedupe by CONTENT only. WhatsApp re-raises/bumps a lingering notification with a
        # fresh id AND a fresh creation time for the SAME message (esp. group chats), so any
        # key using id/time produces duplicate lights. Content alone is stable across bumps.
        # Trade-off: an identical repeat (same text + same chat, both still unread on the PC)
        # lights once -- rare, and preferable to duplicates.
        return f"{title}\x00{body}"

    # prime: content already in the Action Center, so we don't forward the backlog on startup
    seen_keys = set()
    for n in await listener.get_notifications_async(NotificationKinds.TOAST):
        app, title, body = extract(n)
        if is_whatsapp(app) and title.lower() not in GENERIC_TITLES:
            seen_keys.add(content_key(n, title, body))

    try:
        last_cfg_mtime = os.path.getmtime(CONFIG_PATH)   # a config save -> preview burst
    except OSError:
        last_cfg_mtime = None

    while True:
        ensure_serial()

        # keep the clock fresh (also recovers after a board power-cycle)
        if ser is not None and time.time() - last_sync > 1800:
            try:
                send_line(ser, f"~SYNC {local_epoch()}")
                last_sync = time.time()
            except Exception:
                try:
                    ser.close()
                except Exception:
                    pass
                ser = None

        # fire any due reminders as full-screen "danger premonition" alarms.
        # only when the board is connected -- otherwise leave them armed so they
        # surface when it reconnects (repeats advance past now, so no pile-up).
        if ser is not None:
            rem = R.load()
            due, changed = R.collect_due(rem)
            if changed:
                R.save(rem)
            for d in due:
                forward(R.encode_alarm(d.get("title", "Reminder"),
                                       d.get("text", ""), d.get("color")))

        try:
            toasts = await listener.get_notifications_async(NotificationKinds.TOAST)
        except Exception:
            toasts = []

        allow, has_filter = resolve_allowlist(contacts)   # re-read config live (mtime-cached)

        # config saved (settings UI) -> flash one preview light per contact color
        try:
            m = os.path.getmtime(CONFIG_PATH)
        except OSError:
            m = None
        if m is not None and m != last_cfg_mtime:
            last_cfg_mtime = m
            colors = [c["color"].replace("#", "") for c in allow if c.get("color")]
            if colors and ser is not None:
                forward("~PREVIEW " + " ".join(colors))

        current = set()
        for n in toasts:
            app, title, body = extract(n)
            if not is_whatsapp(app) or title.lower() in GENERIC_TITLES:
                continue
            key = content_key(n, title, body)
            current.add(key)                              # every WhatsApp message present now
            if key in seen_keys:                          # already forwarded (or primed) -> skip
                continue
            match = match_contact(title, body, allow)
            if has_filter and not match:
                continue
            seen_keys.add(key)
            color = match["color"] if match else ""
            kind = "g" if is_group_msg(title, match) else ""
            forward(encode(title, body, color, kind))

        # forget a message only after its PC toast is gone, so WhatsApp re-raising older
        # unread toasts (with fresh ids) can't repeat them; a truly new identical message later
        # will have re-entered `current` fresh and can notify again.
        seen_keys &= current

        await asyncio.sleep(poll)


async def cmd_flush(port, baud, contacts):
    listener = await get_listener()
    if not listener:
        return
    dev = resolve_port(port)
    if dev is None:
        print("No ESP32-S3 board found on any serial port.")
        return
    ser = open_port(dev, baud)
    time.sleep(0.3)
    send_line(ser, f"~SYNC {local_epoch()}")
    allow, has_filter = resolve_allowlist(contacts)
    toasts = await listener.get_notifications_async(NotificationKinds.TOAST)
    sent = 0
    for n in toasts:
        app, title, body = extract(n)
        if not is_whatsapp(app) or title.lower() in GENERIC_TITLES:
            continue
        match = match_contact(title, body, allow)
        if has_filter and not match:
            continue
        color = match["color"] if match else ""
        send_line(ser, encode(title, body, color))
        sent += 1
        print(f"forwarded -> {title}")
        time.sleep(0.4)
    if sent == 0:
        print("No matching WhatsApp notifications currently in the Action Center.")
    ser.close()


def main():
    p = argparse.ArgumentParser(description="WhatsApp -> T-Display-S3 bridge")
    p.add_argument("--list", action="store_true", help="list current notifications and exit")
    p.add_argument("--flush", action="store_true", help="forward current WhatsApp toasts once, then exit")
    p.add_argument("--watch", action="store_true", help="forward new WhatsApp messages")
    p.add_argument("--contacts", default="", help="comma-separated allowlist of contact names")
    p.add_argument("--port", default="COM4")
    p.add_argument("--baud", type=int, default=115200)
    p.add_argument("--poll", type=float, default=2.0, help="seconds between checks")
    args = p.parse_args()

    if args.list:
        asyncio.run(cmd_list())
    elif args.flush:
        contacts = args.contacts.split(",") if args.contacts else []
        asyncio.run(cmd_flush(args.port, args.baud, contacts))
    elif args.watch:
        contacts = args.contacts.split(",") if args.contacts else []
        asyncio.run(cmd_watch(args.port, args.baud, contacts, args.poll))
    else:
        p.print_help()


if __name__ == "__main__":
    main()
