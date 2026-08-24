"""Reminders UI for the T-Display-S3 notifier — set danger premonitions.

Add reminders that, at their due time, raise a full-screen crimson warning on
the board (dismissed only by holding both buttons). Writes reminders.json in
this folder; the running bridge fires what's due within ~2 s.

    python reminders_ui.py
"""
import tkinter as tk
from datetime import datetime
from tkinter import colorchooser

import reminders as R

BG = "#0b0e1a"; CARD = "#161d33"; FIELD = "#0e1424"
GOLD = "#e8c46e"; TEXT = "#dcd0b0"; DIM = "#8a8fb0"; CRIM = "#9a2634"


def resolve_when(s):
    """Accept a duration ('30m', '2h', '90') or a wall-clock time ('18:00')."""
    try:
        return R.parse_when(in_=s)
    except ValueError:
        return R.parse_when(at=s)


class App:
    def __init__(self, root):
        self.root = root
        root.title("Danger Premonitions — Reminders")
        root.configure(bg=BG)
        root.geometry("560x560")
        root.minsize(480, 420)
        self.color = R.DEFAULT_COLOR

        tk.Label(root, text="◉  Danger Premonitions", bg=BG, fg=GOLD,
                 font=("Georgia", 16, "bold")).pack(anchor="w", padx=18, pady=(16, 2))
        tk.Label(root, text="A reminder becomes a full-screen omen on the board when its time comes.",
                 bg=BG, fg=DIM, font=("Segoe UI", 9)).pack(anchor="w", padx=18, pady=(0, 10))

        # ---- new-reminder form ----
        form = tk.Frame(root, bg=CARD)
        form.pack(fill="x", padx=12, pady=(0, 8))

        self.text = self._field(form, "Text", 0)
        self.title = self._field(form, "Title", 1, default="Reminder")
        self.when = self._field(form, "When", 2)
        self.when.insert(0, "30m")
        tk.Label(form, text="e.g.  30m · 2h · 1h30m · 18:00 · 2026-08-24 18:00",
                 bg=CARD, fg=DIM, font=("Segoe UI", 8)).grid(
                     row=3, column=1, sticky="w", padx=8, pady=(0, 6))

        tk.Label(form, text="Repeat", bg=CARD, fg=TEXT,
                 font=("Segoe UI", 10)).grid(row=4, column=0, sticky="e", padx=(10, 6), pady=6)
        rowr = tk.Frame(form, bg=CARD)
        rowr.grid(row=4, column=1, sticky="w", padx=6, pady=6)
        self.repeat = tk.StringVar(value="none")
        om = tk.OptionMenu(rowr, self.repeat, *R.REPEATS)
        om.configure(bg=FIELD, fg=TEXT, activebackground=FIELD, activeforeground=GOLD,
                     relief="flat", highlightthickness=0, font=("Segoe UI", 10), width=10)
        om["menu"].configure(bg=FIELD, fg=TEXT, activebackground=CRIM)
        om.pack(side="left")
        self.swatch = tk.Button(rowr, text="  color  ", bg="#" + self.color, fg="#111",
                                relief="flat", bd=0, cursor="hand2", command=self.pick,
                                font=("Segoe UI", 9, "bold"))
        self.swatch.pack(side="left", padx=10)

        form.grid_columnconfigure(1, weight=1)

        bar = tk.Frame(root, bg=BG)
        bar.pack(fill="x", padx=16, pady=(0, 6))
        self._btn(bar, "✦  Arm premonition", self.add, "#7a1f2b", "#ffe6ea").pack(side="left")
        self.status = tk.Label(bar, text="", bg=BG, fg=DIM, font=("Segoe UI", 9))
        self.status.pack(side="left", padx=12)

        # ---- existing reminders ----
        tk.Label(root, text="Armed", bg=BG, fg=GOLD,
                 font=("Georgia", 12, "bold")).pack(anchor="w", padx=18, pady=(6, 2))
        self.list_frame = tk.Frame(root, bg=BG)
        self.list_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.refresh()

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

    def pick(self):
        res = colorchooser.askcolor(color="#" + self.color, parent=self.root,
                                    title="Pick an omen color")
        if res and res[1]:
            self.color = res[1][1:].upper()
            self.swatch.configure(bg=res[1])

    def add(self):
        text = self.text.get().strip()
        if not text:
            self.status.configure(text="give the premonition some text.")
            return
        try:
            when = resolve_when(self.when.get())
        except ValueError as e:
            self.status.configure(text=str(e))
            return
        R.add(text, when, title=self.title.get().strip() or "Reminder",
              color=self.color, repeat=self.repeat.get())
        self.status.configure(text=f"armed for {when.strftime('%d/%m %H:%M')} — bridge updates in ~2s.")
        self.text.delete(0, "end")
        self.refresh()

    def refresh(self):
        for w in self.list_frame.winfo_children():
            w.destroy()
        reminders = sorted(R.load(), key=lambda r: r.get("when", ""))
        if not reminders:
            tk.Label(self.list_frame, text="no premonitions armed", bg=BG, fg=DIM,
                     font=("Segoe UI", 10, "italic")).pack(anchor="w", padx=8, pady=8)
            return
        for r in reminders:
            self._row(r)

    def _row(self, r):
        f = tk.Frame(self.list_frame, bg=CARD)
        f.pack(fill="x", pady=3)
        tk.Frame(f, bg="#" + (r.get("color") or R.DEFAULT_COLOR), width=6).pack(
            side="left", fill="y")
        when = r.get("when", "").replace("T", " ")[:16]
        rep = r.get("repeat", "none")
        tag = "" if rep == "none" else f"  ↻ {rep}"
        done = "  ✓" if r.get("fired") else ""
        tk.Label(f, text=f"{when}{tag}{done}", bg=CARD, fg=GOLD,
                 font=("Consolas", 10)).pack(side="left", padx=(10, 8), pady=8)
        tk.Label(f, text=f"{r.get('title', 'Reminder')}: {r.get('text', '')}",
                 bg=CARD, fg=TEXT, font=("Segoe UI", 10), anchor="w").pack(
                     side="left", fill="x", expand=True)
        tk.Button(f, text="✕", command=lambda rid=r.get("id"): self.delete(rid),
                  bg=CARD, fg=CRIM, activebackground=CARD, activeforeground="#d9455a",
                  relief="flat", bd=0, font=("Segoe UI", 12, "bold"),
                  cursor="hand2").pack(side="left", padx=(4, 10))

    def delete(self, rid):
        R.remove(rid)
        self.refresh()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
