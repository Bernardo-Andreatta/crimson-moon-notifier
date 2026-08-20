"""Settings UI for the T-Display-S3 notifier.

Toggle which WhatsApp contacts are allowed, and pick each one's prayer-light
color. Writes config.json in this folder; the running bridge reloads it within
a couple of seconds -- no restart needed.

    python settings_ui.py
"""
import json
import os
import tkinter as tk
from tkinter import colorchooser

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "config.json")

DEFAULTS = [
    {"name": "Luisa",  "enabled": True, "color": "FF4D6D"},
    {"name": "Marcia", "enabled": True, "color": "4DA6FF"},
    {"name": "Isa <3", "enabled": True, "color": "FF80C0"},
    {"name": "Marcos", "enabled": True, "color": "66E0A3"},
    {"name": "LXCVS",  "enabled": True, "color": "C08CFF"},
]

BG = "#0b0e1a"; CARD = "#161d33"; FIELD = "#0e1424"
GOLD = "#e8c46e"; TEXT = "#dcd0b0"; DIM = "#8a8fb0"; CRIM = "#9a2634"


def load_contacts():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            c = json.load(f).get("contacts", [])
            return c if c else [dict(d) for d in DEFAULTS]
    except Exception:
        return [dict(d) for d in DEFAULTS]


class App:
    def __init__(self, root):
        self.root = root
        root.title("Prayer Lights — Contacts")
        root.configure(bg=BG)
        root.geometry("540x480")
        root.minsize(460, 360)

        tk.Label(root, text="◉  Allowed Contacts", bg=BG, fg=GOLD,
                 font=("Georgia", 16, "bold")).pack(anchor="w", padx=18, pady=(16, 2))
        tk.Label(root, text="Toggle who lights a prayer light, and choose its color.",
                 bg=BG, fg=DIM, font=("Segoe UI", 9)).pack(anchor="w", padx=18, pady=(0, 10))

        self.list_frame = tk.Frame(root, bg=BG)
        self.list_frame.pack(fill="both", expand=True, padx=12)

        self.rows = []
        for c in load_contacts():
            self.add_row(c)

        bar = tk.Frame(root, bg=BG)
        bar.pack(fill="x", padx=16, pady=12)
        self._btn(bar, "+  Add contact", self.add_blank, GOLD, BG).pack(side="left")
        self._btn(bar, "Save", self.save, "#1f6f43", "#dff5e8").pack(side="right")
        self.status = tk.Label(root, text="", bg=BG, fg=DIM, font=("Segoe UI", 9))
        self.status.pack(anchor="w", padx=18, pady=(0, 10))

    def _btn(self, parent, text, cmd, bg, fg):
        return tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg,
                         activebackground=bg, activeforeground=fg, relief="flat",
                         font=("Segoe UI", 10, "bold"), padx=14, pady=6, cursor="hand2",
                         bd=0, highlightthickness=0)

    def add_blank(self):
        self.add_row({"name": "", "enabled": True, "color": "FFD24D"})

    def add_row(self, c):
        row = {"color": (c.get("color") or "FFFFFF").replace("#", "").upper()}
        f = tk.Frame(self.list_frame, bg=CARD)
        f.pack(fill="x", pady=4)

        row["enabled"] = tk.BooleanVar(value=c.get("enabled", True))
        tk.Checkbutton(f, variable=row["enabled"], bg=CARD, activebackground=CARD,
                       selectcolor=FIELD, bd=0, highlightthickness=0).pack(side="left", padx=(10, 4), pady=8)

        row["name"] = tk.StringVar(value=c.get("name", ""))
        tk.Entry(f, textvariable=row["name"], bg=FIELD, fg=TEXT, insertbackground=GOLD,
                 relief="flat", font=("Segoe UI", 11), bd=6,
                 highlightthickness=1, highlightbackground="#26304d",
                 highlightcolor=GOLD).pack(side="left", fill="x", expand=True, padx=6)

        row["swatch"] = tk.Button(f, text="  ", bg="#" + row["color"], width=4, relief="flat",
                                  bd=0, cursor="hand2", command=lambda: self.pick(row))
        row["swatch"].pack(side="left", padx=6)

        tk.Button(f, text="✕", command=lambda: self.remove(row, f), bg=CARD, fg=CRIM,
                  activebackground=CARD, activeforeground="#d9455a", relief="flat", bd=0,
                  font=("Segoe UI", 12, "bold"), cursor="hand2").pack(side="left", padx=(4, 10))

        self.rows.append(row)

    def pick(self, row):
        res = colorchooser.askcolor(color="#" + row["color"], parent=self.root,
                                    title="Pick a prayer-light color")
        if res and res[1]:
            row["color"] = res[1][1:].upper()
            row["swatch"].configure(bg=res[1])

    def remove(self, row, frame):
        frame.destroy()
        if row in self.rows:
            self.rows.remove(row)

    def save(self):
        contacts = []
        for r in self.rows:
            name = r["name"].get().strip()
            if not name:
                continue
            contacts.append({"name": name, "enabled": bool(r["enabled"].get()), "color": r["color"]})
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump({"contacts": contacts}, f, indent=2, ensure_ascii=False)
        self.status.configure(text=f"Saved {len(contacts)} contact(s) — the bridge updates within ~2s.")


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
