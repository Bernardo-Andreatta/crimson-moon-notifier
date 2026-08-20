"""Send time-sync and/or a test notification to the LilyGO T-Display-S3.

Examples:
    python notify.py                                  # sync clock + default greeting
    python notify.py --sync-only                      # just set the clock
    python notify.py "The ritual is complete"
    python notify.py --title "Backlund" --color FF4D6D "The fog thickens tonight"
    python notify.py --title "Marcia" "Line one\nLine two\nLine three"   # \n -> real break
"""
import argparse
import time

import serial  # pip install pyserial
from serial.tools import list_ports

ESP_VID = 0x303A
FSEP = "\x1f"
NLENC = "\x1e"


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
    # Open WITHOUT asserting DTR/RTS (the S3's native USB-Serial/JTAG resets otherwise).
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


def encode(title, body, color, kind=""):
    title = title.replace(FSEP, " ").replace(NLENC, " ").replace("\r", " ").replace("\n", " ").strip()
    body = body.replace(FSEP, " ")
    body = body.replace("\r\n", NLENC).replace("\r", NLENC).replace("\n", NLENC)
    color = (color or "").replace("#", "").strip()
    return f"{title}{FSEP}{color}{FSEP}{kind}{FSEP}{body}"


def main():
    p = argparse.ArgumentParser(description="Notify the T-Display-S3")
    p.add_argument("--port", default="COM4", help="Serial port (auto-detected by USB id)")
    p.add_argument("--baud", type=int, default=115200)
    p.add_argument("--title", default="Revelation")
    p.add_argument("--color", default="", help="prayer-light color as RRGGBB hex")
    p.add_argument("--group", action="store_true", help="render as a shimmer star (group message)")
    p.add_argument("--sync-only", action="store_true", help="only set the clock")
    p.add_argument("--no-sync", action="store_true", help="skip the clock sync")
    p.add_argument("message", nargs="*", help="Message text (\\n becomes a line break)")
    args = p.parse_args()

    dev = resolve_port(args.port)
    if dev is None:
        print("No ESP32-S3 board found on any serial port.")
        return

    ser = open_port(dev, args.baud)
    try:
        time.sleep(0.3)
        ser.reset_input_buffer()

        if not args.no_sync:
            send_line(ser, f"~SYNC {local_epoch()}")
            print(f"Clock synced -> {dev}")
            time.sleep(0.2)

        if not args.sync_only:
            msg = " ".join(args.message) if args.message else \
                "The Fool greets you from beyond the fog."
            msg = msg.replace("\\n", "\n")            # let CLI \n become a real newline
            send_line(ser, encode(args.title, msg, args.color, "g" if args.group else ""))
            print(f"Sent: {args.title} ({args.color or 'default color'}{', group' if args.group else ''})")

        deadline = time.time() + 1.5
        while time.time() < deadline:
            resp = ser.readline().decode("utf-8", errors="replace").strip()
            if resp:
                print(f"  board> {resp}")
    finally:
        ser.close()


if __name__ == "__main__":
    main()
