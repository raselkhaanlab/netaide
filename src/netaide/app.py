from __future__ import annotations

import argparse
import sys
import tempfile
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk

from . import __version__ as VERSION
from . import (
    about,
    dialogs,
    dnsinfo,
    hosts_core,
    ports_admin,
    privileged,
    probe,
    resolver,
    routes_support,
    system_ops,
)
from . import history as history_store
from . import ports as port_tools
from . import profiles as profile_store
from . import settings as settings_store
from . import theme as palette
from .dropdown import SelectButton
from .panels import AddressPanel, LookupPanel
from .ports_panel import PortsPanel
from .profile_panel import ProfileDialog, ProfilePanel

STATUS_CHOICES = (("All", "all"), ("Blocked", "blocked"), ("Not blocked", "active"))
FAMILY_CHOICES = (("IPv4 and IPv6", "all"), ("IPv4 only", "4"), ("IPv6 only", "6"))
SYSTEM_CHECK_MS = 3000
ROW_LIMIT = 1000
PAGES = (
    ("Hosts", "hosts"), ("Domain tools", "domain"), ("Profiles", "profiles"), ("Ports", "ports"),
    ("Routes", "routes"),
)
THEME_CHOICES = (("System", "system"), ("Light", "light"), ("Dark", "dark"),
                 ("High contrast", "contrast"))
TONE_COLORS = {"idle": "muted", "busy": "warning", "success": "success", "error": "danger"}


class App:
    def __init__(self, root, system, messages=None, history=None, settings=None,
                 detect=lambda: None, recent=None, profiles=None, routes=None):
        self.root = root
        self.system = system
        self.history = history or history_store.History()
        self.profiles = profiles or profile_store.Store()
        self.profile_dialog = None
        self._profile_state = profile_store.read("")
        self.settings = settings or settings_store.Settings()
        self.detect = detect
        self.system_mode = detect() or "light"
        self.checking = False
        self.settings_dialog = None
        self.about_dialog = None
        self.lookup_record = None
        self.domain_text = tk.StringVar(root)
        self.port_text = tk.StringVar(root, "443")
        self.ip_text = tk.StringVar(root)
        self.filled_ip = ""
        self.connection_record = None
        self.last_dialog = None
        self.lookup_mode = tk.StringVar(root, "domain")
        self.address_text = tk.StringVar(root)
        self.address_port = tk.StringVar(root, "443")
        self.address_record = None
        self.page = tk.StringVar(root, "hosts")
        self.port_source = port_tools.Ports()
        self.port_admin_source = ports_admin.AdminPorts()
        self.port_admin = False
        self.port_settle = 1.0
        self.port_query = tk.StringVar(root)
        self.port_found = []
        self.port_selected = None
        self.port_error = ""
        self.port_busy = False
        self.routes_ctl = routes or routes_support.make_controller(
            Path(tempfile.gettempdir()) / "netaide-no-proxy-data")
        self.routes_status = None
        self.routes_busy = False
        self.routes_note = ""
        self.routes_selected = None
        self.recent = recent or history_store.RecentNames()
        self.resolve = resolver.lookup
        self.dns_origin = dnsinfo.origin
        self.dns_servers = dnsinfo.servers
        self.dns_name = dnsinfo.host_name
        self.probe = probe.check
        self.open_address = webbrowser.open
        self._timers = {}
        self._own_messages = messages is None
        self.messages = messages
        self.busy = False
        self.tone = "idle"
        self.text = ""
        self.document = hosts_core.HostsDocument("")
        self._shown = {}
        self._counted = None
        self.query = tk.StringVar(root)
        self.status = tk.StringVar(root, "Ready")
        self.profile_label = tk.StringVar(root)
        self.summary = tk.StringVar(root)
        self.selection_text = tk.StringVar(root)
        self.family_filter = tk.StringVar(root, "all")
        self.status_filter = tk.StringVar(root, "all")
        self.theme_choice = tk.StringVar(root, self.settings.theme)
        self.timeout_choice = tk.StringVar(root, str(self.settings.timeout))
        self._apply_theme()
        self._build()
        for variable in (self.query, self.family_filter, self.status_filter):
            variable.trace_add("write", lambda *_: self._show())
        self.page.trace_add("write", lambda *_: self._show_page())
        self.lookup_mode.trace_add("write", lambda *_: self._show_mode())
        self._bind_keys()
        self.reload()
        self.search_field.focus_set()
        root.bind("<FocusIn>", lambda event: event.widget is root and self.check_system(), add="+")
        root.bind("<Destroy>", self._stop_timers, add="+")
        root.bind("<Destroy>", self._stop_proxy, add="+")
        self._watch_system()

    def _later(self, name, delay, action):
        self._timers[name] = self.root.after(delay, action)

    def _stop_timers(self, event):
        if event.widget is not self.root:
            return
        for timer in self._timers.values():
            self.root.after_cancel(timer)

    def _stop_proxy(self, event):
        if event.widget is not self.root:
            return
        try:
            if self.routes_ctl:
                self.routes_ctl.stop()
        except Exception:
            pass

    def _watch_system(self):
        self.check_system()
        self._later("watch", SYSTEM_CHECK_MS, self._watch_system)

    def check_system(self):
        if self.checking or self.settings.theme != "system":
            return
        self.checking = True
        found = []
        # Detection starts a process on some systems, so it runs off the interface thread.
        worker = threading.Thread(target=lambda: found.append(self.detect()), daemon=True)
        worker.start()

        def poll():
            if worker.is_alive():
                self._later("check", 50, poll)
                return
            self.checking = False
            if found and found[0]:
                self.system_mode = found[0]
                self._follow_system()

        self._later("check", 20, poll)

    def _settings_open(self):
        return bool(self.settings_dialog and self.settings_dialog.window.winfo_exists())

    def _follow_system(self):
        # Only the settings window can be restyled while open; other dialogs make the change wait.
        owner = self.settings_dialog.window if self._settings_open() else self.root
        blocking = [w for w in owner.winfo_children() if isinstance(w, tk.Toplevel)]
        if owner is not self.root:
            blocking += [
                w for w in self.root.winfo_children()
                if isinstance(w, tk.Toplevel) and w is not owner
            ]
        if self.settings.theme == "system" and not blocking:
            if self.theme.name != self.system_mode:
                self._restyle()

    def _resolved(self, choice):
        return self.system_mode if choice == "system" else choice

    def _apply_theme(self):
        self.theme = palette.Theme(
            self.root, self._resolved(self.settings.theme), self.settings.zoom)
        if self._own_messages:
            self.messages = dialogs.Messages(self.theme)

    def set_appearance(self, theme=None, zoom=None):
        theme = theme or self.settings.theme
        zoom = zoom or self.settings.zoom
        if theme == "system" and self.settings.theme != "system":
            self.system_mode = self.detect() or self.system_mode
        if (theme, zoom) == (self.settings.theme, self.settings.zoom):
            return
        failure = None
        try:
            self.settings.save(theme, zoom)
        except OSError:
            failure = "The appearance setting could not be saved."
        self._restyle(failure)

    def _restyle(self, failure=None):
        """Apply the current appearance to the open windows without closing any of them.

        New colours only repaint the widgets. A new text size also changes spacing, so the
        content is built again and swapped in within the same windows.
        """
        resized = self.theme.zoom != self.settings.zoom
        selected = self._selected()
        page = self.page.get()
        on_domain = page == "domain"
        focused_table = self.root.focus_get() is self.tree
        self.theme_choice.set(self.settings.theme)
        self._apply_theme()
        if resized:
            self._build()
            self._show(selected)
            if on_domain:
                self._focus_tool()
            elif page == "ports":
                self.ports_panel.search.focus_set()
            elif page == "routes":
                self.routes_panel.tree.focus_set()
            else:
                (self.tree if focused_table else self.search_field).focus_set()
        else:
            self._repaint()
        if self._settings_open():
            self.settings_dialog.refresh(self.theme, resized)
        else:
            self.settings_dialog = None
        self._set_status(failure or self.status.get(), "error" if failure else self.tone)

    def _repaint(self):
        colors = self.theme.colors
        for divider in self.dividers:
            divider.configure(background=colors["border"])
        self._colour_rows()
        self.family_select.retheme(self.theme)
        self.lookup.retheme(self.theme)
        self.address.retheme(self.theme)
        self.profile_panel.retheme(self.theme)
        self.profile_panel.refresh()
        self.ports_panel.retheme(self.theme)
        self.routes_panel.retheme(self.theme)

    def _colour_rows(self):
        colors = self.theme.colors
        self.tree.tag_configure("stripe", background=colors["stripe"])
        self.tree.tag_configure("plain", background=colors["surface"])
        self.tree.tag_configure("blocked", foreground=colors["danger"])

    def open_settings(self):
        if not self._settings_open():
            self.settings_dialog = dialogs.SettingsDialog(
                self.theme, self.root, self, THEME_CHOICES)
        return self.settings_dialog

    def recent_add(self, name):
        try:
            self.recent.add(name)
        except OSError:
            self._set_status("Recent lookups could not be saved.", "error")

    def open_lookup(self):
        self.page.set("domain")
        self.lookup_mode.set("domain")
        self.lookup.field.entry.focus_set()
        return self.lookup

    def open_tools(self):
        self.page.set("domain")
        self._focus_tool()

    def _focus_tool(self):
        if self.lookup_mode.get() == "ip":
            self.address.ip_field.entry.focus_set()
        else:
            self.lookup.field.entry.focus_set()

    def _show_mode(self):
        mode = self.lookup_mode.get()
        on_switch = any(
            self.root.focus_get() is button
            for panel in (self.lookup, self.address)
            for button in panel.mode_buttons.values())
        self.lookup.close_dropdowns()
        self.address.close_dropdowns()
        for name, frame in self.modes.items():
            if name == mode:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
        if on_switch:
            # The pressed button is now hidden, so focus moves to its twin in the new view.
            panel = self.address if mode == "ip" else self.lookup
            panel.mode_buttons[mode].focus_set()

    def focus_search(self):
        self.page.set("hosts")
        self.search_field.focus_set()

    def _show_page(self):
        self.family_select.dropdown.hide()
        self.lookup.close_dropdowns()
        self.address.close_dropdowns()
        for name, page in self.pages.items():
            if name == self.page.get():
                page.pack(fill="both", expand=True)
            else:
                page.pack_forget()
        if self.page.get() == "ports":
            self.ports_panel.refresh()
        elif self.page.get() == "routes":
            self.routes_panel.refresh()

    def reload_current(self):
        if self.page.get() == "ports":
            self.ports_panel.refresh()
        elif self.page.get() == "routes":
            self.routes_panel.refresh()
        else:
            self.reload()

    def open_about(self):
        if self.about_dialog and self.about_dialog.window.winfo_exists():
            return self.about_dialog
        parent = self.settings_dialog.window if self._settings_open() else self.root
        self.about_dialog = dialogs.AboutDialog(
            self.theme, parent, lambda address: self.open_address(address))
        return self.about_dialog

    def zoom(self, step):
        steps = settings_store.ZOOMS
        index = steps.index(self.settings.zoom) + step
        self.set_appearance(zoom=steps[max(0, min(index, len(steps) - 1))])

    def _bind_keys(self):
        root = self.root
        modifier = "Command" if root.tk.call("tk", "windowingsystem") == "aqua" else "Control"
        self.modifier = "\u2318" if modifier == "Command" else "Ctrl+"
        actions = {
            f"{modifier}-f": self.focus_search,
            f"{modifier}-Key-1": lambda: self.page.set("hosts"),
            f"{modifier}-Key-2": self.open_tools,
            f"{modifier}-Key-3": lambda: self.page.set("profiles"),
            f"{modifier}-n": self.add_dialog,
            f"{modifier}-b": self.block_dialog,
            f"{modifier}-Key-4": lambda: self.page.set("ports"),
            f"{modifier}-Key-5": lambda: self.page.set("routes"),
            f"{modifier}-r": self.reload_current,
            f"{modifier}-F": self.flush,
            f"{modifier}-comma": self.open_settings,
            f"{modifier}-l": self.open_lookup,
            f"{modifier}-equal": lambda: self.zoom(1),
            f"{modifier}-plus": lambda: self.zoom(1),
            f"{modifier}-minus": lambda: self.zoom(-1),
            f"{modifier}-Key-0": lambda: self.set_appearance(zoom=settings_store.ZOOMS[0]),
            "F5": self.reload_current,
            "F1": self.show_shortcuts,
        }
        for sequence, action in actions.items():
            def run(_event, action=action):
                action()
                return "break"

            root.bind(f"<{sequence}>", run)

        def press(event):
            event.widget.invoke()
            # Without this the dialog's own Return binding would also run and save.
            return "break"

        for key in ("<Return>", "<KP_Enter>"):
            root.bind_class("TButton", key, press)
            root.bind_class("TRadiobutton", key, press)

        def select_all(event):
            event.widget.selection_range(0, "end")
            event.widget.icursor("end")
            return "break"

        # Tk gives this a line-start meaning on some systems. The capital covers Caps Lock.
        def select_all_text(event):
            event.widget.tag_add("sel", "1.0", "end-1c")
            return "break"

        for key in ("a", "A"):
            root.bind_class("TEntry", f"<{modifier}-{key}>", select_all)
            root.bind_class("Text", f"<{modifier}-{key}>", select_all_text)

    def show_shortcuts(self):
        key = self.modifier
        rows = (
            (f"{key}N", "Add an entry"), (f"{key}B", "Block a host"),
            (f"{key}F", "Search"), (f"{key}L", "Check what a domain resolves to"),
            (f"{key}1 to {key}5", "Switch tabs"),
            ("Enter", "Edit the selected row"),
            ("Delete", "Delete or unblock the selection"),
            (f"{key}R or F5", "Reload the file or the port list"),
            (f"{key}Shift+F", "Flush DNS"), (f"{key}+  and  {key}\u2212", "Change text size"),
            (f"{key}0", "Reset text size"), (f"{key},", "Open settings"),
            (f"{key}A", "Select all text in a field"),
            ("Tab and Shift+Tab", "Move between controls"),
            ("F1", "Show this list"),
        )
        parent = self.settings_dialog.window if self._settings_open() else self.root
        return dialogs.ShortcutsDialog(self.theme, parent, rows)

    def _fit_window(self):
        root, px = self.root, self.theme.px
        limit_w = root.winfo_screenwidth() - 80
        limit_h = root.winfo_screenheight() - 120
        root.minsize(min(px(760), limit_w), min(px(620), limit_h))
        self.initial_size = min(px(960), limit_w), min(px(780), limit_h)
        width = max(root.winfo_width(), self.initial_size[0])
        height = max(root.winfo_height(), self.initial_size[1])
        root.geometry(f"{min(width, limit_w)}x{min(height, limit_h)}")

    def _build(self):
        px = self.theme.px
        self.root.title("NetAide")
        previous = getattr(self, "view", None)
        self.view = ttk.Frame(self.root)
        self.buttons = {}
        self.chips = {}
        self.dividers = []
        self._fit_window()
        self._build_footer()
        body = ttk.Frame(self.view, padding=(px(24), px(16), px(24), px(12)))
        body.pack(fill="both", expand=True)
        self._build_heading(body)
        self._build_tabs(body)
        self.pages = {name: ttk.Frame(body) for _title, name in PAGES}
        hosts = self.pages["hosts"]
        self._build_search(hosts)
        self._build_filters(hosts)
        self._build_actions(hosts)
        self._build_table(hosts)
        self.modes = {name: ttk.Frame(self.pages["domain"]) for name in ("domain", "ip")}
        self.lookup = LookupPanel(self.theme, self.modes["domain"], self)
        self.address = AddressPanel(self.theme, self.modes["ip"], self)
        self.modes[self.lookup_mode.get()].pack(fill="both", expand=True)
        self.profile_panel = ProfilePanel(self.theme, self.pages["profiles"], self)
        self.profile_panel.refresh()
        self.ports_panel = PortsPanel(self.theme, self.pages["ports"], self)
        self.routes_panel = routes_support.make_panel(self.theme, self.pages["routes"], self)
        self.pages[self.page.get()].pack(fill="both", expand=True)
        # Swapped only once complete, with no redraw between, so the window never shows empty.
        if previous:
            previous.destroy()
        self.view.pack(fill="both", expand=True)

    def _button(self, parent, name, text, kind, command):
        button = ttk.Button(parent, text=text, style=f"{kind}.TButton", command=command)
        self.buttons[name] = button
        return button

    def _divider(self, parent, **pack):
        divider = tk.Frame(parent, height=1, width=1, background=self.theme.colors["border"])
        divider.pack(**pack)
        self.dividers.append(divider)

    def _build_heading(self, body):
        px = self.theme.px
        heading = ttk.Frame(body)
        heading.pack(fill="x")
        self._button(heading, "About", "About", "Secondary", self.open_about).pack(side="right")
        self._button(heading, "Settings", "Settings", "Secondary", self.open_settings).pack(
            side="right", padx=(0, px(8)))
        icon = Path(__file__).with_name("icon-64.png")
        if icon.exists():
            image = palette.load_image(self.root, icon)
            self._logo = image if self.theme.scale >= 1.5 else image.subsample(2)
            ttk.Label(heading, image=self._logo).pack(side="left", padx=(0, px(12)))
        titles = ttk.Frame(heading)
        titles.pack(side="left")
        ttk.Label(titles, text="NetAide", style="Title.TLabel").pack(anchor="w")
        path = self.system.path
        if len(path) > 40:
            path = "\u2026" + path[-39:]
        ttk.Label(titles, text=path, style="Muted.TLabel").pack(anchor="w")

    def _build_tabs(self, body):
        px = self.theme.px
        bar = ttk.Frame(body)
        bar.pack(fill="x", pady=(px(12), 0))
        self.tabs = {}
        for title, name in PAGES:
            tab = ttk.Radiobutton(bar, text=title, value=name, variable=self.page,
                                  style="Tab.TRadiobutton", takefocus=True)
            tab.pack(side="left", padx=(0, px(4)))
            self.tabs[name] = tab
        self._divider(body, fill="x", pady=(0, px(4)))

    def _build_search(self, body):
        px = self.theme.px
        toolbar = ttk.Frame(body)
        toolbar.pack(fill="x", pady=(px(10), 0))
        self._button(toolbar, "Add", "+  Add entry", "Primary", self.add_dialog).pack(
            side="right", padx=(px(8), 0))
        self._button(toolbar, "Block", "\u2298  Block host", "Danger", self.block_dialog).pack(
            side="right", padx=(px(8), 0))
        self._button(toolbar, "Reload", "Reload", "Secondary", self.reload).pack(
            side="right", padx=(px(8), 0))
        self.search_field = ttk.Entry(toolbar, textvariable=self.query,
                                      style="Search.TEntry", font=self.theme.body)
        self.search_field.pack(side="left", fill="x", expand=True)
        self.search_field.bind("<Escape>", lambda _event: self.query.set(""))
        self.search_field.bind("<Down>", lambda _event: self.tree.focus_set())
        self.placeholder = ttk.Label(self.search_field, text="Search by IP address or host name",
                                     style="Placeholder.TLabel", cursor="xterm")
        self.placeholder.bind("<Button-1>", lambda _event: self.search_field.focus_set())
        self.clear_button = ttk.Label(self.search_field, text="\u2715",
                                      style="Placeholder.TLabel", cursor="hand2")
        self.clear_button.bind("<Button-1>", lambda _event: self.query.set(""))

    def _build_filters(self, body):
        px = self.theme.px
        filters = ttk.Frame(body)
        filters.pack(fill="x", pady=(px(12), 0))
        for text, value in STATUS_CHOICES:
            chip = ttk.Radiobutton(filters, text=text, value=value, variable=self.status_filter,
                                   style="Segment.TRadiobutton", takefocus=True)
            chip.pack(side="left", padx=(0, px(6)))
            chip.label = text
            self.chips[value] = chip
        self.family_select = SelectButton(
            self.theme, filters, self.family_filter, FAMILY_CHOICES)
        self.family_select.frame.pack(side="right")

    def _build_actions(self, body):
        px = self.theme.px
        actions = ttk.Frame(body)
        actions.pack(side="bottom", fill="x", pady=(px(12), 0))
        ttk.Label(actions, textvariable=self.selection_text, style="Muted.TLabel").pack(side="left")
        self._button(actions, "Delete", "Delete", "Danger", self.delete_selected).pack(side="right")
        self._button(actions, "Edit", "Edit", "Secondary", self.edit_dialog).pack(
            side="right", padx=(0, px(8)))

    def _build_table(self, body):
        px = self.theme.px
        card = ttk.Frame(body, style="Card.TFrame", padding=px(8))
        card.pack(fill="both", expand=True, pady=(px(12), 0))
        card.columnconfigure(0, weight=1)
        card.rowconfigure(0, weight=1)
        self.card = card
        self.tree = ttk.Treeview(card, columns=("host", "ip", "type", "status"), show="headings",
                                 style="Hosts.Treeview", height=4)
        for column, title, width, stretch in (
            ("host", "Host name", 200, True),
            ("ip", "IP address", 160, True),
            ("type", "Type", 70, False),
            ("status", "Status", 120, False),
        ):
            self.tree.heading(column, text=title, anchor="w")
            self.tree.column(column, width=px(width), minwidth=px(60), stretch=stretch)
        self._colour_rows()
        scrollbar = ttk.Scrollbar(card, command=self.tree.yview,
                                  style="Slim.Vertical.TScrollbar")

        def scrolled(first, last):
            scrollbar.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                scrollbar.grid_remove()
            else:
                scrollbar.grid()

        self.tree.configure(yscrollcommand=scrolled)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.empty_label = ttk.Label(card, style="Empty.TLabel", justify="center")

        self.tree.bind("<Double-1>", self._double_click)
        self.tree.bind("<Return>", lambda _event: self.edit_dialog())
        self.tree.bind("<Delete>", lambda _event: self.delete_selected())
        self.tree.bind("<BackSpace>", lambda _event: self.delete_selected())
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self._selection_changed())
        self.tree.bind("<FocusIn>", lambda _event: self._table_focused(True))
        self.tree.bind("<FocusOut>", lambda _event: self._table_focused(False))

    def _table_focused(self, focused):
        self.card.state(["focus"] if focused else ["!focus"])
        items = self.tree.get_children()
        if focused and items and not self.tree.focus():
            self.tree.focus(items[0])
            if not self.tree.selection():
                self.tree.selection_set(items[0])

    def _build_footer(self):
        px = self.theme.px
        footer = ttk.Frame(self.view)
        footer.pack(side="bottom", fill="x")
        self._divider(footer, fill="x")
        row = ttk.Frame(footer, padding=(px(16), px(4)))
        row.pack(fill="x")
        self._button(row, "Flush DNS", "Flush DNS", "Footer", self.flush).pack(side="right")
        self.footer = ttk.Label(row, text=f"Developed by {about.AUTHOR}", style="Fine.TLabel")
        self.footer.pack(side="right", padx=(0, px(12)))
        self.dot = ttk.Label(row, text="\u25cf", style="Tone.TLabel")
        self.dot.pack(side="left", padx=(0, px(6)))
        ttk.Label(row, textvariable=self.status, style="Tone.TLabel").pack(side="left")
        ttk.Label(row, textvariable=self.summary, style="Muted.TLabel").pack(
            side="left", padx=(px(16), 0))
        ttk.Label(row, textvariable=self.profile_label, style="Muted.TLabel").pack(
            side="left", padx=(px(16), 0))
        self.dot.configure(foreground=self.theme.colors[TONE_COLORS[self.tone]])

    def _set_status(self, message, tone):
        self.tone = tone
        self.status.set(message)
        self.dot.configure(foreground=self.theme.colors[TONE_COLORS[tone]])

    def _count_choices(self, entries):
        if self._counted is None or self._counted[0] is not self.document:
            blocked = sum(hosts_core.is_blocked(e.ip) for e in entries)
            six = sum(hosts_core.family(e.ip) == 6 for e in entries)
            total = len(entries)
            self._counted = (
                self.document,
                {"all": total, "blocked": blocked, "active": total - blocked},
                {"all": total, "4": total - six, "6": six},
            )
        _, statuses, families = self._counted
        for value, chip in self.chips.items():
            chip.configure(text=f"{chip.label}  {statuses[value]}")
        self.family_select.update([str(families[value]) for _text, value in FAMILY_CHOICES])

    def _filtering(self):
        return self.family_filter.get() != "all" or self.status_filter.get() != "all"

    def empty_message(self):
        if self._shown:
            return ""
        if self.document.entries():
            query = self.query.get().strip()
            if self._filtering():
                return "No entries match the current search and filters"
            return f"No entries match \u201c{query}\u201d"
        return "No entries yet.\nUse \u201cAdd entry\u201d to create one."

    def rows(self):
        return [
            (self._shown[item].ip, self._shown[item].host)
            for item in self.tree.get_children()
        ]

    def _show(self, selected=None):
        if selected is None:
            selected = self._selected()
        self.tree.delete(*self.tree.get_children())
        entries = self.document.entries()
        matches = hosts_core.search(
            entries,
            self.query.get(),
            family={"4": 4, "6": 6}.get(self.family_filter.get()),
            blocked={"blocked": True, "active": False}.get(self.status_filter.get()),
        )
        self._shown = {}
        self._count_choices(entries)
        # Drawing every row of a large block list would stall each keystroke.
        for entry in matches[:ROW_LIMIT]:
            kind = f"IPv{hosts_core.family(entry.ip)}"
            blocked = hosts_core.is_blocked(entry.ip)
            state = "\u2298  Blocked" if blocked else "\u2713  Active"
            if self._in_profile(entry):
                state = f"{state[0]}  Profile: {self._profile_state.active}"
            item = self.tree.insert("", "end", values=(entry.host, entry.ip, kind, state))
            # Tk may turn numeric-looking cell values into numbers, so keep the originals.
            self._shown[item] = entry
        selected = set(selected)
        self.tree.selection_set(
            [item for item, entry in self._shown.items() if entry in selected])
        total = f"{len(entries)} {'entry' if len(entries) == 1 else 'entries'}"
        filtered = len(matches) != len(entries)
        summary = f"{len(matches)} of {total}" if filtered else total
        if len(matches) > ROW_LIMIT:
            summary = f"Showing first {ROW_LIMIT} of {summary}. Search to narrow."
        self.summary.set(summary)
        message = self.empty_message()
        if message:
            self.empty_label.configure(text=message)
            self.empty_label.place(relx=0.5, rely=0.55, anchor="center")
        else:
            self.empty_label.place_forget()
        if self.query.get():
            self.placeholder.place_forget()
            self.clear_button.place(relx=1.0, rely=0.5, anchor="e", x=-self.theme.px(10))
        else:
            self.clear_button.place_forget()
            self.placeholder.place(x=self.theme.px(14), rely=0.5, anchor="w")
        self._selection_changed()

    def _in_profile(self, entry):
        return entry.line in self._profile_state.lines

    def _selected(self):
        return [self._shown[item] for item in self.tree.selection()]

    def _selection_changed(self):
        selected = set(self.tree.selection())
        for index, item in enumerate(self.tree.get_children()):
            # Row tags override the selection colour on some Tk versions.
            tags = [] if item in selected else ["stripe" if index % 2 else "plain"]
            if hosts_core.is_blocked(self._shown[item].ip):
                tags.append("blocked")
            self.tree.item(item, tags=tags)
        self.selection_text.set(
            f"{len(selected)} selected" if selected else "Select a row to edit or delete it")
        unblocking = self._all_blocked(self._selected())
        self.buttons["Delete"].configure(text="Unblock" if unblocking else "Delete")
        self._update_buttons()

    def _update_buttons(self):
        selected = len(self.tree.selection())
        owned = any(self._in_profile(entry) for entry in self._selected())
        enabled = {"Edit": selected == 1 and not owned, "Delete": selected > 0 and not owned}
        for name, button in self.buttons.items():
            allowed = not self.busy and enabled.get(name, True)
            button.state(["!disabled"] if allowed else ["disabled"])

    def reload(self):
        if self.busy:
            return
        try:
            self.text = self.system.read()
        except OSError as error:
            self.messages.showerror("Cannot read hosts file", str(error), parent=self.root)
            self.text = ""
        self.document = hosts_core.HostsDocument(self.text)
        self._profile_state = profile_store.read(self.text)
        active = self._profile_state.active
        self.profile_label.set(f"Profile: {active}" if active else "")
        self._show()
        self.profile_panel.refresh()

    def _entry_dialog(self, title, originals=(), block=False, action=None):
        self.last_dialog = dialogs.EntryDialog(
            self.theme, self.root, title, originals, self.submit, self.history,
            self.document.matches, block, action)
        return self.last_dialog

    def add_mapping(self, ip, host):
        """Open the add form filled in, leaving the decision to save with the user."""
        dialog = self.add_dialog()
        if dialog:
            (dialog.ipv6 if hosts_core.family(ip) == 6 else dialog.ipv4).set(ip)
            dialog.host.set(host)

    def add_dialog(self):
        if not self.busy:
            return self._entry_dialog("Add entry")

    def block_dialog(self):
        if not self.busy:
            return self._entry_dialog("Block host", block=True, action="Block host")

    def edit_dialog(self):
        selected = self._selected()
        if not self.busy and len(selected) == 1 and not self._in_profile(selected[0]):
            return self._entry_dialog("Edit entry", self.document.related(selected[0]))

    def _double_click(self, event):
        if self.tree.identify_row(event.y):
            self.edit_dialog()

    def submit(self, ipv4, ipv6, host, originals=(), parent=None, report=None):
        if self.busy:
            return False
        parent = parent or self.root
        originals = list(originals)

        def refuse(message):
            if report:
                report(message)
            else:
                self.messages.showerror("Cannot save", message, parent=parent)
            return False

        try:
            pairs = hosts_core.build_pairs(ipv4, ipv6, host)
        except hosts_core.HostsError as error:
            return refuse(str(error))
        document = hosts_core.HostsDocument(self.text)
        plan = document.plan(pairs, originals)
        if originals and plan.exists:
            return refuse(self._already(plan.exists))
        if not originals and not plan.new and not plan.host_conflicts:
            return refuse(self._already(plan.exists))

        if any(self._in_profile(e) for e in [*plan.host_conflicts, *originals]):
            return refuse(self._owned_by_profile())
        removals = list(plan.host_conflicts)
        if removals and not self._confirm_override(pairs[0][1], removals, parent):
            return False
        shared = document.ip_conflicts(plan.new, originals, removals)
        if shared:
            choice = self._ask_shared_address(pairs[0][1], shared, parent)
            if choice is None:
                return False
            if choice == "replace":
                if any(self._in_profile(e) for e in shared):
                    return refuse(self._owned_by_profile())
                removals += shared

        document.apply(pairs, originals, removals)
        if document.text() != self.text:
            self._save(document, self._events(pairs, originals, removals))
        return True

    def _already(self, pairs):
        if all(hosts_core.is_blocked(ip) for ip, _ in pairs):
            return f"{pairs[0][1]} is already blocked."
        listed = ", ".join(f"{host} \u2192 {ip}" for ip, host in pairs)
        return f"This entry already exists: {listed}"

    def _listed(self, entries):
        lines = "\n".join(f"{e.ip}   {e.host}" for e in entries[:10])
        if len(entries) > 10:
            lines += f"\n... and {len(entries) - 10} more"
        return lines

    def _localhost_warning(self, entries):
        if any(e.host.lower() == "localhost" for e in entries):
            return "\n\nWarning: removing localhost can break your system and applications."
        return ""

    def _confirm_override(self, host, entries, parent):
        question = (
            f"{host} already exists:\n\n{self._listed(entries)}\n\n"
            "Override? The lines above will be replaced."
            + self._localhost_warning(entries)
        )
        return self.messages.askyesno(
            "Host already exists", question, parent=parent, confirm="Override", danger=True)

    def _ask_shared_address(self, host, entries, parent):
        question = (
            f"This IP address already exists:\n\n{self._listed(entries)}\n\n"
            f"Replace removes the lines above. Keep both adds {host} and leaves them."
            + self._localhost_warning(entries)
        )
        return self.messages.choose(
            "IP already exists", question, parent=parent,
            options=[("Keep both", "keep", "Primary"), ("Replace", "replace", "Danger")])

    def _events(self, pairs, originals, removals):
        wanted = {(hosts_core.normalize_ip(ip), host.lower()) for ip, host in pairs}
        events = [
            ("unblock", e.ip, e.host) for e in [*originals, *removals]
            if hosts_core.is_blocked(e.ip)
            and (hosts_core.normalize_ip(e.ip), e.host.lower()) not in wanted
        ]
        unchanged = {(e.ip, e.host) for e in originals}
        for ip, host in pairs:
            if (ip, host) in unchanged:
                continue
            if hosts_core.is_blocked(ip):
                action = "block"
            else:
                action = "edit" if originals else "add"
            events.append((action, ip, host))
        return events

    def _all_blocked(self, entries):
        return bool(entries) and all(hosts_core.is_blocked(e.ip) for e in entries)

    def delete_selected(self):
        selected = self._selected()
        if self.busy or not selected or any(self._in_profile(e) for e in selected):
            return
        unblocking = self._all_blocked(selected)
        doomed = {}
        for entry in selected:
            group = (
                self.document.related(entry) if hosts_core.is_blocked(entry.ip) else [entry]
            )
            doomed.update(dict.fromkeys(e for e in group if not self._in_profile(e)))
        doomed = list(doomed)
        if unblocking:
            count = len({e.host.lower() for e in doomed})
            noun = "host" if count == 1 else "hosts"
            verb, summary = "Unblock", f"This will unblock {count} {noun}:"
        else:
            noun = "entry" if len(doomed) == 1 else "entries"
            verb, summary = "Delete", f"This will remove {len(doomed)} {noun}:"
        question = f"{summary}\n\n{self._listed(doomed)}{self._localhost_warning(doomed)}"
        if not self.messages.askyesno(
            f"{verb} {noun}?", question, parent=self.root, confirm=verb, danger=not unblocking
        ):
            return
        document = hosts_core.HostsDocument(self.text)
        document.delete(doomed)
        self._save(document, [
            ("unblock", e.ip, e.host) for e in doomed if hosts_core.is_blocked(e.ip)
        ])

    def _save(self, document, events):
        self._save_text(document.text(), "Saved and DNS cache flushed.", events=events)

    def _save_text(self, new, success, saved=None, events=()):
        old = self.text
        self._run(
            "Saving and flushing DNS...",
            lambda: self.system.save(new, old),
            success,
            "The change was saved, but the DNS cache could not be flushed.",
            events,
            saved,
        )

    def _owned_by_profile(self):
        return (f"That entry belongs to the profile {self._profile_state.active}. "
                "Change it on the Profiles tab.")

    def show_error(self, title, message):
        self.messages.showerror(title, message, parent=self.root)

    def switch_profile(self, name):
        """Put the named profile into the hosts file, or none. False if nothing was started."""
        if self.busy:
            return False
        self.reload()
        saved = self.profiles.get(name) if name else ""
        try:
            if name and saved is None:
                raise profile_store.ProfileError(f"The profile {name} is not saved here.")
            change = profile_store.switch(self.text, name, saved)
        except profile_store.ProfileError as error:
            self.show_error("Cannot switch profile", str(error))
            return False
        if change.text == self.text:
            self.profile_panel.refresh()
            return True
        parts = [f"Switch to the profile {name}?" if name else "Switch the profile off?"]
        if name:
            parts.append(f"Hosts added: {profile_store.count(saved)}")
        for title, lines in (("Your lines that will be turned off:", change.disabled),
                             ("Lines that will be restored:", change.restored)):
            if lines:
                more = f"\n... and {len(lines) - 8} more" if len(lines) > 8 else ""
                parts.append(title + "\n" + "\n".join(lines[:8]) + more)
        if not self.messages.askyesno(
            "Profile", "\n\n".join(parts), parent=self.root, confirm="Switch"
        ):
            return False
        done = f"Profile {name} is active." if name else "No profile is active."
        self._save_text(change.text, done)
        return True

    def edit_profile(self, name):
        if self.busy:
            return None
        text = self.profiles.get(name) or "" if name else ""
        self.profile_dialog = ProfileDialog(
            self.theme, self.root, name, text, self._save_profile)
        return self.profile_dialog

    def _save_profile(self, name, text, previous):
        """Store a profile; returns the reason when it cannot be saved."""
        was_active = previous and previous == profile_store.read(self.text).active
        try:
            name = self.profiles.save(name, text, previous=previous)
        except (profile_store.ProfileError, OSError) as error:
            return str(error)
        if was_active:
            # After the editor has closed, so the question is not stacked on top of it.
            self.root.after_idle(self.switch_profile, name)
        self.profile_panel.refresh()
        return ""

    def delete_profile(self, name):
        if self.busy:
            return
        active = name == profile_store.read(self.text).active
        question = f"Delete the profile {name}?"
        if active:
            question += "\n\nIt is active, so it is switched off and your lines are restored."
        if not self.messages.askyesno(
            "Delete profile", question, parent=self.root, confirm="Delete", danger=True
        ):
            return

        def forget():
            try:
                self.profiles.delete(name)
            except OSError as error:
                self.show_error("Profile not deleted", str(error))
            self.profile_panel.refresh()

        if not active:
            forget()
            return
        try:
            change = profile_store.switch(self.text, None)
        except profile_store.ProfileError as error:
            self.show_error("Cannot switch profile", str(error))
            return
        self._save_text(change.text, f"Profile {name} was switched off and deleted.", forget)

    def flush(self):
        if not self.busy:
            self._run(
                "Flushing DNS...",
                self.system.flush,
                "DNS cache flushed.",
                "The DNS cache could not be flushed. No supported cache service may be running.",
            )

    def _run(self, progress, task, success, flush_failure, events=(), saved=None):
        self.busy = True
        self._update_buttons()
        self.profile_panel.refresh()
        self._set_status(progress, "busy")
        outcome = []

        def work():
            try:
                task()
                outcome.append(None)
            except Exception as error:
                outcome.append(error)

        worker = threading.Thread(target=work, daemon=True)
        worker.start()

        def poll():
            if worker.is_alive():
                self.root.after(100, poll)
                return
            self.busy = False
            self.reload()
            error = outcome[0]
            self._finish(error, success, flush_failure)
            if error is None or isinstance(error, system_ops.FlushFailed):
                self._remember(events)
                if saved:
                    saved()

        self.root.after(50, poll)

    def _remember(self, events):
        if not events:
            return
        try:
            self.history.record(events)
        except OSError:
            self._set_status(
                f"{self.status.get()} History could not be written.", self.tone)

    def _finish(self, error, success, flush_failure):
        if error is None:
            self._set_status(success, "success")
        elif isinstance(error, system_ops.Cancelled):
            self._set_status("Administrator prompt cancelled. Nothing was changed.", "idle")
        elif isinstance(error, system_ops.FlushFailed):
            self._set_status(flush_failure, "error")
            self.messages.showwarning("DNS flush failed", flush_failure, parent=self.root)
        else:
            self._set_status("The operation failed.", "error")
            self.messages.showerror("Operation failed", str(error), parent=self.root)


def set_window_icon(root, platform=sys.platform):
    # macOS takes the icon from the app bundle; a window icon would replace it with a smaller one.
    if platform == "darwin":
        return
    folder = Path(__file__).parent
    paths = [folder / f"icon-{size}.png" for size in (128, 64)]
    if all(path.exists() for path in paths):
        root._icons = [palette.load_image(root, path) for path in paths]
        root.iconphoto(True, *root._icons)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == [system_ops.HELPER_FLAG]:
        sys.exit(privileged.main(argv[1:]))
    if argv[:1] == [ports_admin.HELPER_FLAG]:
        sys.exit(port_tools.main(argv[1:]))
    if argv[:1] == [routes_support.TRUST_FLAG]:
        sys.exit(routes_support.run_trust_helper(argv[1:]))
    parser = argparse.ArgumentParser(description="Manage the hosts file and test connections.")
    parser.add_argument("--hosts-file", help="use another file instead of the system hosts file")
    parser.add_argument("--version", action="version", version=f"NetAide {VERSION}")
    arguments = parser.parse_args(argv)
    if sys.platform == "win32":
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    root = tk.Tk(className="netaide" if sys.platform.startswith("linux") else "Tk")
    set_window_icon(root)
    data = history_store.default_path().parent
    history_store.adopt_former_data(data)
    App(root, system_ops.System(arguments.hosts_file),
        history=history_store.History(data / "history.json"),
        settings=settings_store.Settings(data / "settings.json"),
        detect=settings_store.system_theme,
        recent=history_store.RecentNames(data / "lookups.json"),
        profiles=profile_store.Store(data / "profiles.json"),
        routes=routes_support.make_controller(routes_support.folder_of(data)))
    root.mainloop()


if __name__ == "__main__":
    main()
