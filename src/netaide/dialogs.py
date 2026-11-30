from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from . import about
from .autocomplete import SuggestField
from .hosts_core import BLOCK_ADDRESSES, family, is_blocked
from .theme import load_image

ACTIONS = {"add": "added", "edit": "edited", "block": "blocked", "unblock": "unblocked"}
THEME_NOTES = {
    "system": "Follows your computer",
    "light": "Bright background",
    "dark": "Dim background",
    "contrast": "Strongest text and borders",
}


class Dialog:
    def __init__(self, theme, parent, title):
        self.theme = theme
        self.parent = parent
        self.window = tk.Toplevel(parent)
        self.window.withdraw()
        self.window.title(title)
        self.window.resizable(False, False)
        self.window.configure(background=theme.colors["surface"])
        if parent.winfo_viewable():
            self.window.transient(parent)
        self.body = self._new_body(title)
        self.body.pack(fill="both", expand=True)
        self.window.bind("<Escape>", lambda _event: self.close())
        self._previous_grab = None
        self._retry = None

    def _new_body(self, title):
        body = ttk.Frame(self.window, style="Surface.TFrame", padding=self.theme.px(24))
        ttk.Label(body, text=title, style="Heading.TLabel").pack(anchor="w")
        return body

    def button_row(self):
        row = ttk.Frame(self.body, style="Surface.TFrame")
        row.pack(fill="x", pady=(self.theme.px(20), 0))
        return row

    def button(self, row, text, kind, command):
        button = ttk.Button(row, text=text, style=f"Dialog{kind}.TButton", command=command)
        button.pack(side="right", padx=(self.theme.px(8), 0))
        return button

    def show(self, focus, size=None):
        window, parent = self.window, self.parent
        width, height = self._fit(size)
        if parent.winfo_viewable():
            x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
            y = parent.winfo_rooty() + (parent.winfo_height() - height) // 3
            window.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self._previous_grab = window.grab_current()
        window.deiconify()
        self._grab()
        focus.focus_set()

    def _fit(self, size):
        """Set the window size, leaving its position alone, and return it."""
        window = self.window
        window.update_idletasks()
        width, height = window.winfo_reqwidth(), window.winfo_reqheight()
        if size:
            # Never smaller than the content, so large text cannot cut controls off.
            width, height = max(size[0], width), max(size[1], height)
            window.geometry(f"{width}x{height}")
        return width, height

    def _grab(self, attempts=40):
        # Retried from a timer: waiting here, with wait_visibility() or update(), can hang on macOS.
        self._retry = None
        try:
            self.window.grab_set()
        except tk.TclError:
            if attempts and self.window.winfo_exists():
                self._retry = self.window.after(50, self._grab, attempts - 1)

    def close(self):
        previous = self._previous_grab
        if self._retry:
            self.window.after_cancel(self._retry)
        self.window.destroy()
        if previous is not None and previous.winfo_exists():
            previous.grab_set()


class EntryDialog(Dialog):
    def __init__(self, theme, parent, title, originals, submit, history, matches,
                 block=False, action=None):
        super().__init__(theme, parent, title)
        self._originals = list(originals)
        self._submit = submit
        self._history = history
        self._matches = matches
        locked = block or any(is_blocked(e.ip) for e in self._originals)
        first = {4: "", 6: ""}
        for entry in reversed(self._originals):
            first[family(entry.ip)] = entry.ip
        if locked:
            first = BLOCK_ADDRESSES
        self.ipv4 = tk.StringVar(self.window, first[4])
        self.ipv6 = tk.StringVar(self.window, first[6])
        self.host = tk.StringVar(
            self.window, self._originals[0].host if self._originals else "")
        self.error = tk.StringVar(self.window)
        self.hint = tk.StringVar(self.window)
        if not locked:
            ttk.Label(self.body, text="Enter an IPv4 address, an IPv6 address, or both.",
                      style="Hint.TLabel").pack(anchor="w", pady=(theme.px(6), 0))
        self.ipv4_field = self._field("IPv4 address", self.ipv4, self._ip_items(4),
                                      enabled=not locked)
        self.ipv6_field = self._field("IPv6 address", self.ipv6, self._ip_items(6),
                                      enabled=not locked)
        self.host_field = self._field("Host name", self.host, self._host_items,
                                      on_choose=self._host_chosen)
        for variable, style in ((self.hint, "Warning.TLabel"), (self.error, "Error.TLabel")):
            label = ttk.Label(self.body, textvariable=variable, style=style,
                              wraplength=theme.px(380), justify="left")
            label.pack(anchor="w", pady=(theme.px(6), 0))
        row = self.button_row()
        row.pack_configure(side="bottom")
        action = action or ("Save changes" if self._originals else "Add entry")
        self.button(row, action, "Primary", self.save)
        self.cancel_button = self.button(row, "Cancel", "Secondary", self.close)
        self.window.bind("<Return>", lambda _event: self.save())
        self._changed()
        self.window.update_idletasks()
        size = theme.px(560), self.window.winfo_reqheight() + self._room_for_suggestions()
        self.show((self.host_field if locked else self.ipv4_field).entry, size=size)

    def _room_for_suggestions(self):
        """Extra height so the last field's list opens downwards at full size."""
        packed = self.body.pack_slaves()
        below = packed[packed.index(self.host_field.frame) + 1:]
        spare = sum(widget.winfo_reqheight() for widget in below)
        dropdown = self.host_field.dropdown
        # The list's rows and border, with the gap above and below it.
        wanted = dropdown.MAX_ROWS * dropdown.row_height + 2 + 2 * self.theme.px(4)
        return max(self.theme.px(150), wanted - spare)

    def _field(self, label, variable, fetch, on_choose=None, enabled=True):
        ttk.Label(self.body, text=label, style="Field.TLabel").pack(
            anchor="w", pady=(self.theme.px(10), self.theme.px(4)))
        field = SuggestField(self.theme, self.body, variable, fetch, on_choose, enabled)
        field.frame.pack(fill="x")
        variable.trace_add("write", lambda *_: self._changed())
        return field

    def _changed(self):
        if not hasattr(self, "host"):
            return
        self.error.set("")
        same_host, same_ip = self._matches(
            self.ipv4.get(), self.ipv6.get(), self.host.get(), self._originals)
        lines = []
        for title, found in (("Host already exists", same_host), ("IP already exists", same_ip)):
            if found:
                listed = ", ".join(f"{e.host} \u2192 {e.ip}" for e in found[:3])
                more = f" and {len(found) - 3} more" if len(found) > 3 else ""
                lines.append(f"{title}: {listed}{more}")
        self.hint.set("\n".join(lines))

    def _ip_items(self, version):
        def fetch(query):
            found = self._history.suggest_ips(query, family=version)
            return [(ip, "", None) for ip in found]

        return fetch

    def _host_items(self, query):
        items = []
        for record in self._history.suggest_hosts(query, unique_hosts=True):
            addresses = ", ".join(ip for _, ip in sorted(self._history.addresses(record).items()))
            action = ACTIONS.get(record.action, record.action)
            items.append((record.host, f"{addresses}  \u00b7  {action}", record))
        return items

    def _host_chosen(self, record):
        if self.ipv4.get().strip() or self.ipv6.get().strip():
            return
        addresses = self._history.addresses(record)
        self.ipv4.set(addresses.get(4, ""))
        self.ipv6.set(addresses.get(6, ""))

    def save(self):
        if self._submit(self.ipv4.get(), self.ipv6.get(), self.host.get(), self._originals,
                        self.window, self.error.set):
            self.close()


class MessageDialog(Dialog):
    def __init__(self, theme, parent, title, message, buttons):
        super().__init__(theme, parent, title)
        self.result = None
        ttk.Label(self.body, text=message, style="Body.TLabel", justify="left",
                  wraplength=theme.px(400)).pack(anchor="w", pady=(theme.px(12), 0))
        row = self.button_row()
        created = [
            self.button(row, text, kind, lambda value=value: self._choose(value))
            for text, kind, value in buttons
        ]
        self.show(created[-1])

    def _choose(self, value):
        self.result = value
        self.close()


class SettingsDialog(Dialog):
    SHARE_OF_MAIN_WINDOW = 0.9
    TITLE = "Settings"

    def __init__(self, theme, parent, app, theme_choices):
        super().__init__(theme, parent, self.TITLE)
        self.app = app
        self._choices = theme_choices
        self._populate()
        self.show(self.controls.get(app.theme_choice.get(), self.controls["close"]), self._size())

    def refresh(self, theme, resized):
        """Take on a new appearance inside the same window, so it neither moves nor flashes."""
        self.theme = theme
        self.window.configure(background=theme.colors["surface"])
        if not resized:
            self.controls["system"].configure(text=self._label("system", "System"))
            return
        focused = self.window.focus_get()
        focus = next((name for name, widget in self.controls.items() if widget is focused), None)
        previous = self.body
        self.body = self._new_body(self.TITLE)
        self._populate()
        previous.destroy()
        self.body.pack(fill="both", expand=True)
        self._fit(self._size())
        if focus:
            self.controls[focus].focus_set()

    def _size(self):
        share = self.SHARE_OF_MAIN_WINDOW
        return tuple(round(side * share) for side in self.app.initial_size)

    def _label(self, value, text):
        if value == "system":
            text = f"System   \u00b7   {self.app.system_mode.title()}"
        return f"{text}\n{THEME_NOTES[value]}"

    def _populate(self):
        app, px = self.app, self.theme.px
        self.controls = {}
        row = self.button_row()
        row.pack_configure(side="bottom")
        self.controls["close"] = self.button(row, "Close", "Primary", self.close)
        shortcuts = ttk.Button(row, text="Keyboard shortcuts", style="DialogSecondary.TButton",
                               command=app.show_shortcuts)
        shortcuts.pack(side="left")
        self.controls["shortcuts"] = shortcuts
        about_button = ttk.Button(row, text="About", style="DialogSecondary.TButton",
                                  command=app.open_about)
        about_button.pack(side="left", padx=(px(8), 0))
        self.controls["about"] = about_button

        self._heading("Appearance", "Choose how NetAide looks.")
        options = ttk.Frame(self.body, style="Surface.TFrame")
        options.pack(fill="x")
        options.columnconfigure((0, 1), weight=1, uniform="option")
        for index, (text, value) in enumerate(self._choices):
            radio = ttk.Radiobutton(
                options, text=self._label(value, text), value=value,
                variable=app.theme_choice, style="Option.TRadiobutton", takefocus=True,
                # Deferred because restyling may replace the button that is still being clicked.
                command=lambda value=value: app.root.after_idle(app.set_appearance, value),
            )
            column = index % 2
            radio.grid(row=index // 2, column=column, sticky="nsew", pady=px(5),
                       padx=(0, px(5)) if column == 0 else (px(5), 0))
            self.controls[value] = radio

        self._heading("Text size", "Makes text and controls larger across the app.")
        size = ttk.Frame(self.body, style="Surface.TFrame")
        size.pack(anchor="w")
        for column, name, text, step in ((0, "smaller", "A\u2212", -1), (2, "bigger", "A+", 1)):
            button = ttk.Button(
                size, text=text, width=5, style="DialogSecondary.TButton",
                command=lambda step=step: app.root.after_idle(app.zoom, step))
            button.grid(row=0, column=column)
            self.controls[name] = button
        self.size_label = ttk.Label(size, text=f"Text {app.settings.zoom}%", style="Body.TLabel",
                                    anchor="center", width=14)
        self.size_label.grid(row=0, column=1)

    def _heading(self, text, note):
        ttk.Label(self.body, text=text, style="Field.TLabel").pack(
            anchor="w", pady=(self.theme.px(22), self.theme.px(2)))
        ttk.Label(self.body, text=note, style="Hint.TLabel").pack(
            anchor="w", pady=(0, self.theme.px(8)))


class AboutDialog(Dialog):
    def __init__(self, theme, parent, open_address):
        super().__init__(theme, parent, f"About {about.NAME}")
        self._open_address = open_address
        self.note = tk.StringVar(self.window)
        self.links = {}
        px = theme.px
        for child in self.body.winfo_children():
            child.destroy()

        header = ttk.Frame(self.body, style="Surface.TFrame")
        header.pack(fill="x")
        icon = Path(__file__).with_name("icon-64.png")
        if icon.exists():
            self._icon = load_image(self.window, icon)
            ttk.Label(header, image=self._icon, style="Body.TLabel").pack(
                side="left", padx=(0, px(16)))
        titles = ttk.Frame(header, style="Surface.TFrame")
        titles.pack(side="left", fill="x")
        ttk.Label(titles, text=about.NAME, style="Heading.TLabel").pack(anchor="w")
        ttk.Label(titles, text=f"Version {about.VERSION}", style="Hint.TLabel").pack(anchor="w")
        ttk.Label(self.body, text=about.SUMMARY, style="Body.TLabel", justify="left",
                  wraplength=px(420)).pack(anchor="w", pady=(px(14), 0))

        self._divider()
        ttk.Label(self.body, text="Developer", style="Hint.TLabel").pack(anchor="w")
        ttk.Label(self.body, text=about.AUTHOR, style="Field.TLabel").pack(
            anchor="w", pady=(0, px(8)))
        table = ttk.Frame(self.body, style="Surface.TFrame")
        table.pack(fill="x")
        rows = [
            ("email", "Email", about.EMAIL, f"mailto:{about.EMAIL}"),
            ("github", "GitHub", about.short(about.GITHUB), about.GITHUB),
            ("linkedin", "LinkedIn", about.short(about.LINKEDIN), about.LINKEDIN),
            ("source", "Source code", about.short(about.SOURCE), about.SOURCE),
            ("issues", "Support", "Report a problem", about.ISSUES),
        ]
        for number, (name, label, text, address) in enumerate(r for r in rows if r[3]):
            ttk.Label(table, text=label, style="Hint.TLabel").grid(
                row=number, column=0, sticky="w", padx=(0, px(16)), pady=px(1))
            link = ttk.Button(table, text=text, style="DialogLink.TButton",
                              command=lambda address=address: self._visit(address))
            link.grid(row=number, column=1, sticky="w")
            self.links[name] = link
            if name == "email":
                self.copy_email = ttk.Button(
                    table, text="Copy", style="DialogLink.TButton",
                    command=lambda: self._copy(about.EMAIL, "Email address copied."))
                self.copy_email.grid(row=number, column=2, sticky="w", padx=(px(8), 0))

        ttk.Label(self.body, textvariable=self.note, style="Hint.TLabel",
                  wraplength=px(420), justify="left").pack(anchor="w", pady=(px(8), 0))
        self._divider()
        row = ttk.Frame(self.body, style="Surface.TFrame")
        row.pack(fill="x")
        close = self.button(row, "Close", "Primary", self.close)
        ttk.Label(row, text=f"\u00a9 {about.YEAR} {about.AUTHOR}  \u00b7  {about.LICENSE}",
                  style="Hint.TLabel").pack(side="left")
        self.show(close, (px(480), 0))

    def _divider(self):
        tk.Frame(self.body, height=1, background=self.theme.colors["border"]).pack(
            fill="x", pady=self.theme.px(14))

    def _copy(self, text, message):
        self.window.clipboard_clear()
        self.window.clipboard_append(text)
        self.note.set(message)

    def _visit(self, address):
        self.note.set("")
        outcome = []

        def work():
            try:
                outcome.append(bool(self._open_address(address)))
            except Exception:
                outcome.append(False)

        # Starting a browser can take a while, so it runs off the interface thread.
        worker = threading.Thread(target=work, daemon=True)
        worker.start()

        def poll():
            if not self.window.winfo_exists():
                return
            if worker.is_alive():
                self.window.after(50, poll)
            elif not outcome[0]:
                self._copy(address.removeprefix("mailto:"),
                           "Could not open it, so the address was copied.")

        self.window.after(20, poll)


class ShortcutsDialog(Dialog):
    def __init__(self, theme, parent, rows):
        super().__init__(theme, parent, "Keyboard shortcuts")
        table = ttk.Frame(self.body, style="Surface.TFrame")
        table.pack(fill="x", pady=(theme.px(12), 0))
        for index, (keys, action) in enumerate(rows):
            ttk.Label(table, text=keys, style="Field.TLabel").grid(
                row=index, column=0, sticky="w", pady=theme.px(3), padx=(0, theme.px(24)))
            ttk.Label(table, text=action, style="Body.TLabel").grid(
                row=index, column=1, sticky="w")
        close = self.button(self.button_row(), "Close", "Primary", self.close)
        self.show(close)


class Messages:
    def __init__(self, theme):
        self.theme = theme

    def _wait(self, parent, title, text, buttons):
        dialog = MessageDialog(self.theme, parent, title, text, buttons)
        parent.wait_window(dialog.window)
        return dialog.result

    def askyesno(self, title, text, parent, confirm="Yes", danger=False):
        kind = "Destroy" if danger else "Primary"
        return self._wait(parent, title, text,
                          [(confirm, kind, True), ("Cancel", "Secondary", False)])

    def choose(self, title, text, parent, options):
        buttons = [(label, kind, value) for label, value, kind in options]
        buttons.append(("Cancel", "Secondary", None))
        return self._wait(parent, title, text, buttons)

    def showerror(self, title, text, parent):
        self._wait(parent, title, text, [("Close", "Primary", True)])

    showwarning = showerror
