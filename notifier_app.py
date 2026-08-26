"""Crimson Moon Notifier — one app for reminders and WhatsApp prayer lights.

Two tabs:
  - Reminders  : add danger-premonition reminders (text, time, repeat).
  - Contacts   : choose which WhatsApp contacts light a prayer light, and each
                 one's color.

Writes reminders.json and config.json in the install folder; the running bridge
picks both up within ~2 s (a saved contact list also flashes a preview on the
board). Run with `python notifier_app.py`, or build a double-clickable exe with
`python build_app.py`.
"""
import json
import os
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import colorchooser

import reminders as R

CONFIG = R.home_path("config.json")

BG = "#0b0e1a"; CARD = "#161d33"; FIELD = "#0e1424"
GOLD = "#e8c46e"; TEXT = "#dcd0b0"; DIM = "#8a8fb0"; CRIM = "#9a2634"

DEFAULT_CONTACTS = [
    {"name": "Luisa",  "enabled": True, "color": "FF4D6D"},
    {"name": "Marcia", "enabled": True, "color": "4DA6FF"},
    {"name": "Isa <3", "enabled": True, "color": "FF80C0"},
    {"name": "Marcos", "enabled": True, "color": "66E0A3"},
]


# ---------- contact config I/O ----------
def load_contacts():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            c = json.load(f).get("contacts", [])
            return c if c else [dict(d) for d in DEFAULT_CONTACTS]
    except Exception:
        return [dict(d) for d in DEFAULT_CONTACTS]


class App:
    def __init__(self, root):
        self.root = root
        root.title("Crimson Moon Notifier")
        root.configure(bg=BG)
        root.geometry("580x620")
        root.minsize(500, 460)

        tk.Label(root, text="◉  Crimson Moon Notifier", bg=BG, fg=GOLD,
                 font=("Georgia", 16, "bold")).pack(anchor="w", padx=18, pady=(14, 8))

        # ---- tab bar ----
        bar = tk.Frame(root, bg=BG)
        bar.pack(fill="x", padx=14)
        self.tabs = {}
        self.tab_btns = {}
        for key, label in (("reminders", "Reminders"), ("contacts", "Contacts")):
            b = tk.Button(bar, text=label, command=lambda k=key: self.show(k),
                          bg=CARD, fg=TEXT, activebackground=CARD, activeforeground=GOLD,
                          relief="flat", bd=0, font=("Segoe UI", 11, "bold"),
                          padx=18, pady=8, cursor="hand2", highlightthickness=0)
            b.pack(side="left", padx=(0, 4))
            self.tab_btns[key] = b

        self.body = tk.Frame(root, bg=BG)
        self.body.pack(fill="both", expand=True)

        self.tabs["reminders"] = tk.Frame(self.body, bg=BG)
        self.tabs["contacts"] = tk.Frame(self.body, bg=BG)
        self._build_reminders(self.tabs["reminders"])
        self._build_contacts(self.tabs["contacts"])
        self.show("reminders")

    def show(self, key):
        for k, f in self.tabs.items():
            f.pack_forget()
            self.tab_btns[k].configure(fg=(GOLD if k == key else DIM),
                                       bg=(FIELD if k == key else CARD))
        self.tabs[key].pack(fill="both", expand=True)
        if key == "contacts":
            self._refresh_contacts()
        else:
            self._refresh_reminders()

    # ===================== Reminders tab =====================
    def _build_reminders(self, root):
        tk.Label(root, text="When its time comes, the moon bobs and the reminder shows on the board.",
                 bg=BG, fg=DIM, font=("Segoe UI", 9)).pack(anchor="w", padx=18, pady=(12, 8))

        form = tk.Frame(root, bg=CARD)
        form.pack(fill="x", padx=12, pady=(0, 8))
        self.r_text = self._field(form, "Text", 0)
        self.r_title = self._field(form, "Title", 1, default="Reminder")

        # --- date + time picker (defaults to 30 min from now) ---
        tk.Label(form, text="When", bg=CARD, fg=TEXT,
                 font=("Segoe UI", 10)).grid(row=2, column=0, sticky="e", padx=(10, 6), pady=6)
        when = tk.Frame(form, bg=CARD)
        when.grid(row=2, column=1, sticky="w", padx=6, pady=6)
        d = datetime.now() + timedelta(minutes=30)
        self.sp_day = self._spin(when, 1, 31, d.day, pad=True)
        tk.Label(when, text="/", bg=CARD, fg=DIM).pack(side="left", padx=1)
        self.sp_mon = self._spin(when, 1, 12, d.month, pad=True)
        tk.Label(when, text="/", bg=CARD, fg=DIM).pack(side="left", padx=1)
        self.sp_year = self._spin(when, d.year, d.year + 5, d.year, width=5)
        tk.Label(when, text="  at  ", bg=CARD, fg=DIM).pack(side="left")
        self.sp_hour = self._spin(when, 0, 23, d.hour, wrap=True, pad=True)
        tk.Label(when, text=":", bg=CARD, fg=GOLD, font=("Segoe UI", 12, "bold")).pack(side="left")
        self.sp_min = self._spin(when, 0, 59, d.minute, wrap=True, pad=True)
        self.r_weekday = tk.Label(when, text="", bg=CARD, fg=GOLD, font=("Segoe UI", 10, "bold"))
        self.r_weekday.pack(side="left", padx=(12, 0))
        for sp in (self.sp_day, self.sp_mon, self.sp_year, self.sp_hour, self.sp_min):
            sp.configure(command=self._update_weekday)
            sp.bind("<KeyRelease>", lambda e: self._update_weekday())
        self._update_weekday()

        tk.Label(form, text="Repeat", bg=CARD, fg=TEXT,
                 font=("Segoe UI", 10)).grid(row=3, column=0, sticky="e", padx=(10, 6), pady=6)
        self.r_repeat = tk.StringVar(value="none")
        om = tk.OptionMenu(form, self.r_repeat, *R.REPEATS)
        om.configure(bg=FIELD, fg=TEXT, activebackground=FIELD, activeforeground=GOLD,
                     relief="flat", highlightthickness=0, font=("Segoe UI", 10), width=10)
        om["menu"].configure(bg=FIELD, fg=TEXT, activebackground=CRIM)
        om.grid(row=3, column=1, sticky="w", padx=6, pady=6)
        form.grid_columnconfigure(1, weight=1)

        row = tk.Frame(root, bg=BG)
        row.pack(fill="x", padx=16, pady=(0, 6))
        self._btn(row, "✦  Arm reminder", self._add_reminder, "#7a1f2b", "#ffe6ea").pack(side="left")
        self.r_status = tk.Label(row, text="", bg=BG, fg=DIM, font=("Segoe UI", 9))
        self.r_status.pack(side="left", padx=12)

        tk.Label(root, text="Armed", bg=BG, fg=GOLD,
                 font=("Georgia", 12, "bold")).pack(anchor="w", padx=18, pady=(6, 2))
        self.r_list = tk.Frame(root, bg=BG)
        self.r_list.pack(fill="both", expand=True, padx=12, pady=(0, 12))

    def _picked_dt(self):
        """The datetime chosen in the picker, or None if invalid."""
        try:
            return datetime(int(self.sp_year.get()), int(self.sp_mon.get()),
                            int(self.sp_day.get()), int(self.sp_hour.get()),
                            int(self.sp_min.get()))
        except (ValueError, TypeError):
            return None

    def _update_weekday(self):
        dt = self._picked_dt()
        self.r_weekday.configure(text=dt.strftime("%a") if dt else "—")

    def _add_reminder(self):
        text = self.r_text.get().strip()
        if not text:
            self.r_status.configure(text="give the reminder some text.")
            return
        when = self._picked_dt()
        if when is None:
            self.r_status.configure(text="that date/time isn't valid.")
            return
        R.add(text, when, title=self.r_title.get().strip() or "Reminder",
              repeat=self.r_repeat.get())
        self.r_status.configure(text=f"armed for {when.strftime('%a %d/%m %H:%M')} — bridge updates in ~2s.")
        self.r_text.delete(0, "end")
        self._refresh_reminders()

    def _refresh_reminders(self):
        for w in self.r_list.winfo_children():
            w.destroy()
        reminders = sorted(R.load(), key=lambda r: r.get("when", ""))
        if not reminders:
            tk.Label(self.r_list, text="no reminders armed", bg=BG, fg=DIM,
                     font=("Segoe UI", 10, "italic")).pack(anchor="w", padx=8, pady=8)
            return
        for r in reminders:
            f = tk.Frame(self.r_list, bg=CARD)
            f.pack(fill="x", pady=3)
            when = r.get("when", "").replace("T", " ")[:16]
            rep = r.get("repeat", "none")
            tag = "" if rep == "none" else f"  ↻ {rep}"
            done = "  ✓" if r.get("fired") else ""
            tk.Label(f, text=f"{when}{tag}{done}", bg=CARD, fg=GOLD,
                     font=("Consolas", 10)).pack(side="left", padx=(10, 8), pady=8)
            tk.Label(f, text=f"{r.get('title', 'Reminder')}: {r.get('text', '')}",
                     bg=CARD, fg=TEXT, font=("Segoe UI", 10), anchor="w").pack(
                         side="left", fill="x", expand=True)
            tk.Button(f, text="✕", command=lambda rid=r.get("id"): self._del_reminder(rid),
                      bg=CARD, fg=CRIM, activebackground=CARD, activeforeground="#d9455a",
                      relief="flat", bd=0, font=("Segoe UI", 12, "bold"),
                      cursor="hand2").pack(side="left", padx=(4, 10))

    def _del_reminder(self, rid):
        R.remove(rid)
        self._refresh_reminders()

    # ===================== Contacts tab =====================
    def _build_contacts(self, root):
        tk.Label(root, text="Toggle who lights a prayer light around the moon, and choose its color.",
                 bg=BG, fg=DIM, font=("Segoe UI", 9)).pack(anchor="w", padx=18, pady=(12, 8))

        self.c_list = tk.Frame(root, bg=BG)
        self.c_list.pack(fill="both", expand=True, padx=12)
        self.c_rows = []

        bar = tk.Frame(root, bg=BG)
        bar.pack(fill="x", padx=16, pady=12)
        self._btn(bar, "+  Add contact", self._add_contact_blank, GOLD, BG).pack(side="left")
        self._btn(bar, "Save", self._save_contacts, "#1f6f43", "#dff5e8").pack(side="right")
        self.c_status = tk.Label(root, text="", bg=BG, fg=DIM, font=("Segoe UI", 9))
        self.c_status.pack(anchor="w", padx=18, pady=(0, 10))

    def _refresh_contacts(self):
        if self.c_rows:                    # build once; keep edits between tab switches
            return
        for c in load_contacts():
            self._add_contact_row(c)

    def _add_contact_blank(self):
        self._add_contact_row({"name": "", "enabled": True, "color": "FFD24D"})

    def _add_contact_row(self, c):
        row = {"color": (c.get("color") or "FFFFFF").replace("#", "").upper()}
        f = tk.Frame(self.c_list, bg=CARD)
        f.pack(fill="x", pady=4)
        row["enabled"] = tk.BooleanVar(value=c.get("enabled", True))
        tk.Checkbutton(f, variable=row["enabled"], bg=CARD, activebackground=CARD,
                       selectcolor=FIELD, bd=0, highlightthickness=0).pack(side="left", padx=(10, 4), pady=8)
        row["name"] = tk.StringVar(value=c.get("name", ""))
        tk.Entry(f, textvariable=row["name"], bg=FIELD, fg=TEXT, insertbackground=GOLD,
                 relief="flat", font=("Segoe UI", 11), bd=6, highlightthickness=1,
                 highlightbackground="#26304d", highlightcolor=GOLD).pack(
                     side="left", fill="x", expand=True, padx=6)
        row["swatch"] = tk.Button(f, text="  ", bg="#" + row["color"], width=4, relief="flat",
                                  bd=0, cursor="hand2", command=lambda: self._pick(row))
        row["swatch"].pack(side="left", padx=6)
        tk.Button(f, text="✕", command=lambda: self._remove_contact(row, f), bg=CARD, fg=CRIM,
                  activebackground=CARD, activeforeground="#d9455a", relief="flat", bd=0,
                  font=("Segoe UI", 12, "bold"), cursor="hand2").pack(side="left", padx=(4, 10))
        self.c_rows.append(row)

    def _pick(self, row):
        res = colorchooser.askcolor(color="#" + row["color"], parent=self.root,
                                    title="Pick a prayer-light color")
        if res and res[1]:
            row["color"] = res[1][1:].upper()
            row["swatch"].configure(bg=res[1])

    def _remove_contact(self, row, frame):
        frame.destroy()
        if row in self.c_rows:
            self.c_rows.remove(row)

    def _save_contacts(self):
        contacts = []
        for r in self.c_rows:
            name = r["name"].get().strip()
            if not name:
                continue
            contacts.append({"name": name, "enabled": bool(r["enabled"].get()), "color": r["color"]})
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump({"contacts": contacts}, f, indent=2, ensure_ascii=False)
        self.c_status.configure(text=f"Saved {len(contacts)} contact(s) — the bridge updates within ~2s.")

    # ---------- shared widgets ----------
    def _spin(self, parent, frm, to, value, width=3, wrap=False, pad=False):
        kw = dict(from_=frm, to=to, width=width, wrap=wrap, justify="center",
                  bg=FIELD, fg=TEXT, insertbackground=GOLD, buttonbackground=CARD,
                  relief="flat", highlightthickness=1, highlightbackground="#26304d",
                  highlightcolor=GOLD, font=("Segoe UI", 11))
        if pad:
            kw["format"] = "%02.0f"
        sp = tk.Spinbox(parent, **kw)
        sp.delete(0, "end")
        sp.insert(0, ("%02d" % value) if pad else str(value))
        sp.pack(side="left")
        return sp

    def _field(self, parent, label, row, default=""):
        tk.Label(parent, text=label, bg=CARD, fg=TEXT,
                 font=("Segoe UI", 10)).grid(row=row, column=0, sticky="e", padx=(10, 6), pady=6)
        e = tk.Entry(parent, bg=FIELD, fg=TEXT, insertbackground=GOLD, relief="flat",
                     font=("Segoe UI", 11), bd=6, highlightthickness=1,
                     highlightbackground="#26304d", highlightcolor=GOLD)
        e.grid(row=row, column=1, sticky="we", padx=6, pady=6)
        if default:
            e.insert(0, default)
        return e

    def _btn(self, parent, text, cmd, bg, fg):
        return tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg,
                         activebackground=bg, activeforeground=fg, relief="flat",
                         font=("Segoe UI", 10, "bold"), padx=14, pady=6, cursor="hand2",
                         bd=0, highlightthickness=0)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
