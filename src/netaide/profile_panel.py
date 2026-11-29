"""The Profiles page and the profile editor."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from . import profiles
from .dialogs import Dialog
from .scrolling import ScrollFrame


def _short(name, limit=20):
    return name if len(name) <= limit else f"{name[:limit - 1].rstrip()}\u2026"


def _entries(number):
    return f"{number} {'entry' if number == 1 else 'entries'}"


class ProfilePanel:
    """Choose which profile is in the hosts file, and manage the saved ones.

    The active profile is always read from the hosts file, never remembered separately.
    """

    def __init__(self, theme, parent, app):
        self.theme = theme
        self.app = app
        self.window = app.root
        self.choice = tk.StringVar(self.window)
        self.warning = tk.StringVar(self.window)
        self.rows, self.actions = {}, {}
        px = theme.px

        card = ttk.Frame(parent, style="Card.TFrame", padding=px(8))
        card.pack(fill="both", expand=True)
        self.body = ttk.Frame(card, style="Surface.TFrame", padding=(px(16), px(10)))
        self.body.pack(fill="both", expand=True)
        top = ttk.Frame(self.body, style="Surface.TFrame")
        top.pack(fill="x")
        self.new_button = ttk.Button(top, text="+  New profile", style="DialogPrimary.TButton",
                                     command=self.new)
        self.new_button.pack(side="right")
        ttk.Label(top, style="Hint.TLabel", wraplength=px(520), justify="left",
                  text="Switch a saved set of hosts in or out. Your own lines stay as they are; "
                       "lines naming the same host are turned off while a profile is active."
                  ).pack(side="left")
        self.warning_label = ttk.Label(self.body, textvariable=self.warning,
                                       style="Warning.TLabel", wraplength=px(700),
                                       justify="left")
        self.warning_row = ttk.Frame(self.body, style="Surface.TFrame")
        self.scroll = ScrollFrame(theme, self.body)
        self.scroll.frame.pack(fill="both", expand=True, pady=(px(12), 0))

    def retheme(self, theme):
        self.theme = theme
        self.scroll.retheme(theme)

    def refresh(self):
        """Draw the rows from the saved profiles and the hosts file."""
        state = profiles.read(self.app.text)
        saved = self.app.profiles
        active = state.active or ""
        changed = False
        if active and saved.get(active) is not None:
            try:
                changed = profiles.modified(self.app.text, saved.get(active))
            except profiles.ProfileError:
                changed = True
        self.choice.set(active)
        self._draw_rows(active, changed, state.broken)
        self._draw_warning(state, changed)

    def _draw_rows(self, active, changed, broken):
        px = self.theme.px
        for child in self.scroll.content.winfo_children():
            child.destroy()
        self.rows = {}
        working = self.app.busy
        for name in [None, *self.app.profiles.names()]:
            frame = ttk.Frame(self.scroll.content, style="Surface.TFrame")
            frame.pack(fill="x", pady=px(3), padx=(0, px(12)))
            row = {"frame": frame}
            if name is not None:
                for key, title, command in (
                    ("delete", "Delete", self.delete), ("duplicate", "Duplicate", self.duplicate),
                    ("edit", "Edit", self.edit),
                ):
                    button = ttk.Button(
                        frame, text=title, style="DialogSecondary.TButton",
                        command=lambda command=command, name=name: command(name))
                    button.pack(side="right", padx=(px(6), 0))
                    row[key] = button
            row["choose"] = ttk.Radiobutton(
                frame, text=_short(name or "None"), value=name or "", variable=self.choice,
                style="Option.TRadiobutton", takefocus=True, width=20,
                command=lambda name=name: self.choose(name))
            row["choose"].pack(side="left")
            if name is not None:
                try:
                    detail = _entries(profiles.count(self.app.profiles.get(name)))
                except profiles.ProfileError:
                    detail = "Has an error"
                about = ttk.Frame(frame, style="Surface.TFrame")
                about.pack(side="left", padx=px(10))
                ttk.Label(about, text=detail, style="Hint.TLabel").pack(anchor="w")
                if name == active:
                    ttk.Label(about, text="!  Modified" if changed else "✓  Active",
                              style="Warning.TLabel" if changed else "Field.TLabel").pack(
                        anchor="w")
            for key, button in row.items():
                if key != "frame":
                    blocked = working or (broken and key == "choose")
                    button.state(["disabled" if blocked else "!disabled"])
            self.rows[name] = row
        self.new_button.state(["disabled" if working else "!disabled"])

    def _draw_warning(self, state, changed):
        for child in self.warning_row.winfo_children():
            child.destroy()
        self.warning_label.pack_forget()
        self.warning_row.pack_forget()
        self.actions = {}
        offers = []
        if state.broken:
            text = ("The profile markers in the hosts file are damaged, so profiles cannot be "
                    f"switched. Fix the lines starting with '{profiles.BEGIN}' and "
                    f"'{profiles.END}', then press Reload.")
        elif state.active and self.app.profiles.get(state.active) is None:
            text = f"The hosts file holds a profile called {state.active} that is not saved here."
            offers = [("keep", "Save it", self.keep), ("remove", "Remove it", self.remove)]
        elif changed:
            text = f"The hosts file lines differ from the saved profile {state.active}."
            offers = [("apply", "Apply saved profile",
                       lambda: self.app.switch_profile(state.active)),
                      ("keep", "Keep file's lines", self.keep)]
        elif state.leftover:
            text = "Some lines are still turned off from an earlier profile."
            offers = [("restore", "Restore them", self.remove)]
        else:
            text = ""
        self.warning.set(text)
        if not text:
            return
        px = self.theme.px
        self.warning_label.pack(anchor="w", pady=(px(10), 0), before=self.scroll.frame)
        self.warning_row.pack(fill="x", before=self.scroll.frame)
        for key, title, command in offers:
            button = ttk.Button(self.warning_row, text=title, style="DialogSecondary.TButton",
                                command=command)
            button.pack(side="left", padx=(0, px(8)), pady=(px(6), 0))
            button.state(["disabled" if self.app.busy else "!disabled"])
            self.actions[key] = button

    def choose(self, name):
        if not self.app.switch_profile(name):
            self.refresh()

    def keep(self):
        """Save the block as it is in the hosts file under its profile name."""
        name = profiles.read(self.app.text).active
        try:
            previous = name if self.app.profiles.get(name) is not None else None
            self.app.profiles.save(name, profiles.block_text(self.app.text), previous=previous)
        except (profiles.ProfileError, OSError) as error:
            self.app.show_error("Profile not saved", str(error))
        self.refresh()

    def remove(self):
        self.app.switch_profile(None)

    def new(self):
        self.app.edit_profile(None)

    def edit(self, name):
        self.app.edit_profile(name)

    def duplicate(self, name):
        try:
            self.app.profiles.duplicate(name)
        except (profiles.ProfileError, OSError) as error:
            self.app.show_error("Profile not copied", str(error))
        self.refresh()

    def delete(self, name):
        self.app.delete_profile(name)


class ProfileDialog(Dialog):
    def __init__(self, theme, parent, name, text, submit):
        super().__init__(theme, parent, "Edit profile" if name else "New profile")
        self._previous = name
        self._submit = submit
        self.name = tk.StringVar(self.window, name or "")
        self.error = tk.StringVar(self.window)
        px, colors = theme.px, theme.colors
        ttk.Label(self.body, text="Name", style="Field.TLabel").pack(
            anchor="w", pady=(px(12), px(4)))
        self.name_field = ttk.Entry(self.body, textvariable=self.name, style="Form.TEntry",
                                    font=theme.body)
        self.name_field.pack(fill="x")
        ttk.Label(self.body, text="Hosts", style="Field.TLabel").pack(
            anchor="w", pady=(px(12), 0))
        ttk.Label(self.body, text="One per line: IP address, then one or more host names.",
                  style="Hint.TLabel").pack(anchor="w", pady=(0, px(4)))
        row = self.button_row()
        row.pack_configure(side="bottom")
        self.button(row, "Save profile", "Primary", self.save)
        self.cancel_button = self.button(row, "Cancel", "Secondary", self.close)
        ttk.Label(self.body, textvariable=self.error, style="Error.TLabel",
                  wraplength=px(520), justify="left").pack(side="bottom", anchor="w")
        self.editor = ttk.Frame(self.body, style="Editor.TFrame", padding=px(4))
        self.editor.pack(fill="both", expand=True)
        family = tkfont.nametofont("TkFixedFont", root=self.window).actual("family")
        self.text = tk.Text(
            self.editor, height=10, width=56, wrap="none", undo=True,
            font=(family, theme.body[1]),
            background=colors["surface"], foreground=colors["text"], borderwidth=0,
            insertbackground=colors["text"], selectbackground=colors["selection"],
            selectforeground=colors["text"], padx=px(8), pady=px(5), highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(
            self.editor, command=self.text.yview, style="Slim.Vertical.TScrollbar")
        self.text.configure(yscrollcommand=self._scrolled)
        self.text.pack(side="left", fill="both", expand=True)
        self.text.bind("<FocusIn>", lambda _event: self.editor.state(["focus"]))
        self.text.bind("<FocusOut>", lambda _event: self.editor.state(["!focus"]))
        # Tab moves on, so the editor never traps keyboard users.
        self.text.bind("<Tab>", lambda event: self._move(event.widget.tk_focusNext()))
        self.text.bind("<Shift-Tab>", lambda event: self._move(event.widget.tk_focusPrev()))
        if self.window.tk.call("tk", "windowingsystem") == "x11":
            self.text.bind(
                "<ISO_Left_Tab>", lambda event: self._move(event.widget.tk_focusPrev()))
        self.set_text(text)
        self.show(self.name_field if not name else self.text, (px(600), px(520)))

    def _scrolled(self, first, last):
        self.scrollbar.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.scrollbar.pack_forget()
        else:
            self.scrollbar.pack(side="right", fill="y", before=self.text)

    def _move(self, widget):
        widget.focus_set()
        return "break"

    def set_text(self, text):
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.text.edit_reset()

    def get_text(self):
        return self.text.get("1.0", "end-1c")

    def save(self):
        text = self.get_text()
        if text and not text.endswith("\n"):
            text += "\n"
        problem = self._submit(self.name.get(), text, self._previous)
        if problem:
            self.error.set(problem)
        else:
            self.close()
