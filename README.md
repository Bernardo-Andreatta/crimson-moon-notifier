# Crimson Moon Notifier

A *Lord of the Mysteries*–themed desk clock and **WhatsApp notification mirror** for the
[LilyGO T-Display-S3](https://www.lilygo.cc/products/t-display-s3). The board shows a
sphere-shaded crimson-moon clock, and messages from a chosen set of WhatsApp contacts appear
as pulsating, per-contact–colored **“prayer lights”** drifting around the moon — read them
with the two side buttons.

It also raises **danger premonitions**: reminders you set on the PC surface at their due time
by showing the reminder text under the moon and making the moon gently bob up and down — a sign
that lingers on the Home screen until you hold *both* buttons to dispel it.

It works over plain USB serial: a small Python bridge on the PC reads Windows notifications
and forwards the ones you care about to the board. No Wi-Fi, no cloud, no accounts — reminders
are a local file the bridge checks, not a Windows scheduler, so they follow the same ethos.

---

## How it works

```
Windows Action Center ──► wa_bridge.py (PC) ──USB serial──► notifier.ino (T-Display-S3)
   (WhatsApp toasts)        filter + color                     clock + prayer lights
```

- **`notifier.ino`** — the board firmware: crimson-moon clock, notification history, prayer
  lights, button navigation.
- **`wa_bridge.py`** — the PC bridge: reads WhatsApp desktop toasts via the Windows
  `UserNotificationListener`, keeps only whitelisted contacts, and streams them to the board.
- **`notifier_app.py`** — the desktop app (Tkinter), with two tabs: **Reminders** (writes
  `reminders.json`) and **Contacts** (pick which contacts light a prayer light and their colors,
  writes `config.json`). The bridge live-reloads both.
- **`notify.py`** — a manual sender for testing (send any title/message/color to the board).
- **`reminders.py` / `remind.py`** — the reminder store (module) and a CLI alternative to the
  Reminders tab; the bridge fires whatever is due.
- **`build_app.py`** (+ `moon.ico`) — packages `notifier_app.py` into a standalone
  `dist/Crimson Moon Notifier.exe` with PyInstaller.

The board has no battery-backed clock, so the PC pushes the current time over serial; the
clock re-syncs automatically whenever the bridge (re)connects.

---

## Hardware

- **LilyGO T-Display-S3** (ESP32-S3, 8 MB PSRAM, 1.9″ ST7789 170×320 IPS, 8-bit parallel)
- USB-C cable to the PC. That's it — the two on-board buttons (BOOT/`IO0`, KEY/`IO14`) are the UI.

---

## Firmware setup

You can use the Arduino IDE or `arduino-cli`.

1. **ESP32 board support** — add the board manager URL
   `https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json`
   and install **esp32 by Espressif Systems**.
2. **TFT_eSPI** — install **TFT_eSPI by Bodmer**, then enable the T-Display-S3 setup in
   `TFT_eSPI/User_Setup_Select.h`:
   ```cpp
   //#include <User_Setup.h>
   #include <User_Setups/Setup206_LilyGo_T_Display_S3.h>
   ```
   (This gets overwritten if you update TFT_eSPI — re-apply it.)
3. **Board** — select **LilyGo T-Display-S3** (or *ESP32S3 Dev Module* with `USB CDC On Boot:
   Enabled` and `PSRAM: OPI PSRAM`). Keep the sketch in a folder named `notifier`.
4. **Flash** it. With `arduino-cli`:
   ```bash
   arduino-cli compile --fqbn esp32:esp32:lilygo_t_display_s3 notifier
   arduino-cli upload  -p COM4 --fqbn esp32:esp32:lilygo_t_display_s3 notifier
   ```

## PC bridge setup (Windows)

Requires **WhatsApp Desktop** (Microsoft Store version) with *Show preview* enabled.

```bash
pip install winsdk pyserial
```

1. Copy `config.example.json` to **`config.json`** and edit it with your contact names
   (exactly as they appear in WhatsApp) and light colors — or use the app's **Contacts** tab:
   ```bash
   python notifier_app.py
   ```
2. Run the bridge (first run pops a one-time Windows consent for notification access):
   ```bash
   python wa_bridge.py --watch
   ```
   - `--list` shows current notifications (to see how a contact's name appears).
   - The board is found automatically by its USB id (VID `0x303A`), so the COM number
     doesn't matter.

### Run it at login (optional)

Register a hidden scheduled task so the bridge always runs:

```powershell
$pyw = "$env:LOCALAPPDATA\Programs\Python\Python311\pythonw.exe"
$scr = "$PWD\wa_bridge.py"
$action  = New-ScheduledTaskAction -Execute $pyw -Argument "`"$scr`" --watch"
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -StartWhenAvailable
$settings.ExecutionTimeLimit = "PT0S"
Register-ScheduledTask -TaskName "WhatsApp T-Display Bridge" -Action $action -Trigger $trigger -Settings $settings -Force
```

> The bridge holds the serial port. Stop the task (`Stop-ScheduledTask -TaskName "WhatsApp
> T-Display Bridge"`) before reflashing or running `notify.py`.

### Tip: silence the desktop pop-ups but keep mirroring

Turn **off** WhatsApp's *banner* while keeping *Show in notification center* on (Windows
Settings → Notifications → WhatsApp). Toasts stop interrupting you, but the bridge still reads
them from the notification center and lights the board.

---

## Reminders — danger premonitions

Set a reminder on the PC; when its time comes, the bottom band shows the scheduled time and the
reminder text (e.g. `18:00  Take the potion`) and the moon gently bobs up and down on the Home
screen (the clock stays put). Nothing else is interrupted — it just **lingers until you hold both
buttons (~1.5 s)** to dismiss it. A reminder leaves no prayer light and is not stored (prayer
lights are for WhatsApp messages only).

The running bridge (`wa_bridge.py --watch`) fires due reminders automatically — no extra
process. If the board is unplugged when one comes due, it waits and surfaces on reconnect.

### The app (recommended)

Build a double-clickable Windows app once:

```bash
pip install pyinstaller
python build_app.py
```

That produces **`dist/Crimson Moon Notifier.exe`** — a themed window with two tabs: **Reminders**
(add/remove reminders) and **Contacts** (toggle WhatsApp contacts and pick their prayer-light
colors). The install folder is baked into the app, so you can move the `.exe` (Desktop, Start
menu, taskbar) and it will still write `reminders.json` and `config.json` to this folder, where
the bridge reads them. Prefer not to package? Run the same UI with `python notifier_app.py`.

### CLI (`remind.py`)

```bash
python remind.py add "Take the potion" --in 30m
python remind.py add "Ritual at dusk"  --at "18:00"
python remind.py add "Stand-up"         --at "09:30" --repeat weekdays --title "Work"
python remind.py list
python remind.py rm 3
python remind.py test "The fog thickens tonight"   # show a reminder on the board now (not stored)
```

- `--in` — a duration: `30m`, `2h`, `1h30m`, `1d`, or a bare number (minutes).
- `--at` — a wall-clock time: `2026-08-24 18:00`, `24/08 18:00`, or `18:00` (today, or tomorrow
  if already past).
- `--repeat` — `none` (default), `daily`, `weekdays`, or `weekly`.

Reminders live in `reminders.json` next to the bridge (git-ignored, like `config.json`); see
`reminders.example.json` for the shape. To keep the store somewhere else, point every piece at
it with the `CRIMSON_NOTIFIER_HOME` environment variable.

---

## Using the device

| Gesture | Action |
| --- | --- |
| short tap **KEY** | toggle Home ⇄ Notifications |
| short tap **BOOT** | step through stored notifications |
| long-press either (~0.65 s) | clear the notification you're viewing |
| hold **both** (~0.9 s) | clear **all** notifications (from any screen) |
| hold **both** (~1.5 s) during a reminder | dismiss the reminder |

Notifications are grouped by sender when browsing, so a message that arrives mid-spree from
someone else doesn't split a thread. Each stored notification owns one prayer light in its
contact's color; clearing a notification removes only its light. Long message bodies wrap and
auto-scroll.

---

## Serial protocol

One record per line, newline-terminated:

- `~SYNC <epoch_seconds_local>` — set the clock.
- `~ALARM <HH:MM>\x1f<title>\x1f<message>` — a due reminder (shows `<HH:MM>  <message>` in the
  band and bobs the moon; `HH:MM` is the scheduled time; newlines encoded as `\x1e`). Cleared
  only by holding both buttons.
- `<title>\x1f<colorRRGGBB>\x1f<message>` — a notification (message newlines encoded as
  `\x1e`; color may be empty). `<title>|<message>` is also accepted (no color).

Use `notify.py` to send test messages:

```bash
python notify.py --title "Marcia" --color 0080FF "line one\nline two"
```

---

## Notes & caveats

- The bundled serif fonts are **ASCII-only**, so accents are dropped (e.g. *Terça* → `Ter`).
- Duplicate suppression is by message **content**, so an identical message repeated while the
  previous one is still unread on the PC lights only once.
- No battery / Wi-Fi yet — the clock lives on the PC bridge. Wi-Fi NTP and standalone battery
  operation are natural next steps if you add a cell.

## License

MIT — see [LICENSE](LICENSE).
