"""Pages of the main window other than the hosts table."""

from __future__ import annotations

import threading
import time
import tkinter as tk
from tkinter import ttk

from . import resolver
from . import settings as settings_store
from .autocomplete import SuggestField
from .dropdown import SelectButton
from .hosts_core import HostsDocument, family


class LookupPanel:
    """Show which addresses a domain resolves to on this computer, and who answered.

    The last result lives on the app, so a new text size can rebuild the panel without losing it.
    """

    ROWS = 6

    def __init__(self, theme, parent, app):
        self.theme = theme
        self.app = app
        self.window = app.root
        self.busy = False
        self.detailing = False
        self.domain = app.domain_text
        self.headline = tk.StringVar(self.window)
        self.message = tk.StringVar(self.window)
        self.timeout_choice = tk.StringVar(self.window, str(app.settings.timeout))
        self.copy_buttons = []
        self.server_copy = None
        self.boxes = []
        px = theme.px

        card = ttk.Frame(parent, style="Card.TFrame", padding=px(8))
        card.pack(fill="both", expand=True)
        self.body = ttk.Frame(card, style="Surface.TFrame", padding=(px(16), px(12)))
        self.body.pack(fill="both", expand=True)
        ttk.Label(self.body, text="Check domain", style="Heading.TLabel").pack(anchor="w")
        ttk.Label(self.body, text="See the IP address this computer uses for a domain.",
                  style="Hint.TLabel").pack(anchor="w", pady=(px(2), px(12)))
        line = ttk.Frame(self.body, style="Surface.TFrame")
        line.pack(fill="x")
        self.resolve_button = ttk.Button(line, text="Resolve", style="DialogPrimary.TButton",
                                         command=self.resolve)
        self.resolve_button.pack(side="right", padx=(px(8), 0))
        self.field = SuggestField(theme, line, self.domain, self._suggestions)
        self.field.frame.pack(side="left", fill="x", expand=True)
        # Runs after the field's own handler, which stops here when a suggestion is accepted.
        self.field.entry.bind("<Return>", lambda _event: self.resolve(), add="+")

        foot = ttk.Frame(self.body, style="Surface.TFrame")
        foot.pack(side="bottom", fill="x", pady=(px(12), 0))
        choices = tuple((f"{s} s", str(s)) for s in settings_store.TIMEOUTS)
        self.timeout_select = SelectButton(
            theme, foot, self.timeout_choice, choices, in_dialog=True)
        self.timeout_select.frame.pack(side="right")
        self.timeout_select.update([""] * len(choices))
        ttk.Label(foot, text="Timeout", style="Hint.TLabel").pack(side="right", padx=px(8))
        ttk.Label(
            foot, style="Hint.TLabel", wraplength=px(480), justify="left",
            text="A browser can get a different answer if it uses Secure DNS, its own cache "
                 "or a proxy.").pack(side="left")
        self.timeout_choice.trace_add("write", lambda *_: self._timeout_changed())

        ttk.Label(self.body, textvariable=self.headline, style="Field.TLabel",
                  wraplength=px(700), justify="left").pack(anchor="w", pady=(px(14), 0))
        cards = ttk.Frame(self.body, style="Surface.TFrame")
        cards.pack(fill="x")
        cards.columnconfigure((0, 1), weight=1, uniform="card")
        self.address_card = ttk.Frame(cards, style="Surface.TFrame")
        self.address_card.grid(row=0, column=0, sticky="nsew", padx=(0, px(6)))
        self.source_card = ttk.Frame(cards, style="Surface.TFrame")
        self.source_card.grid(row=0, column=1, sticky="nsew", padx=(px(6), 0))
        ttk.Label(self.body, textvariable=self.message, style="Warning.TLabel",
                  wraplength=px(700), justify="left").pack(anchor="w", pady=(px(8), 0))

        record = app.lookup_record
        if record and record.pop("pending", False):
            record["source"] = [(record["label"], "Resolve again to see the DNS server.", None)]
        self._render()

    def retheme(self, theme):
        self.theme = theme
        self.field.dropdown.retheme(theme)
        self.field.button.configure(image=theme.chevron())
        self.timeout_select.retheme(theme)
        self._render()

    def close_dropdowns(self):
        self.field.close()
        self.timeout_select.dropdown.hide()

    def addresses(self):
        record = self.app.lookup_record
        return list(record["addresses"]) if record else []

    def _render(self):
        """Draw the stored result, or nothing when there is none."""
        for card in (self.address_card, self.source_card):
            for child in card.winfo_children():
                child.destroy()
            # An emptied frame keeps its old height unless it is told to shrink.
            card.configure(height=1)
        self.copy_buttons, self.server_copy, self.boxes = [], None, []
        record = self.app.lookup_record
        if not record:
            return
        self.headline.set(record["headline"])
        self.message.set(record["note"])
        addresses = record["addresses"]
        if addresses:
            rows = [(f"IPv{family(a)}", a, a) for a in addresses[: self.ROWS]]
            if len(addresses) > self.ROWS:
                rows.append(("", f"and {len(addresses) - self.ROWS} more", None))
            buttons = self._fill(self.address_card, "IP address", rows)
            self.copy_buttons = [b for b in buttons if b]
        buttons = self._fill(self.source_card, "Answered by", record["source"])
        self.server_copy = next((b for b in buttons if b), None)

    def _fill(self, card, title, rows):
        colors, px = self.theme.colors, self.theme.px
        box = tk.Frame(card, background=colors["surface"], highlightthickness=1,
                       highlightbackground=colors["border"], highlightcolor=colors["border"],
                       padx=px(14), pady=px(10))
        box.pack(fill="both", expand=True, pady=(px(10), 0))
        self.boxes.append(box)
        ttk.Label(box, text=title, style="Field.TLabel").pack(anchor="w", pady=(0, px(4)))
        table = ttk.Frame(box, style="Surface.TFrame")
        table.pack(fill="x")
        table.columnconfigure(1, weight=1)
        buttons = []
        for number, (label, value, copy) in enumerate(rows):
            ttk.Label(table, text=label, style="Hint.TLabel").grid(
                row=number, column=0, sticky="nw", padx=(0, px(12)), pady=px(1))
            ttk.Label(table, text=value, style="Body.TLabel", wraplength=px(210),
                      justify="left").grid(row=number, column=1, sticky="w", pady=px(1))
            button = None
            if copy is not None:
                button = ttk.Button(table, text="Copy", style="DialogLink.TButton",
                                    command=lambda text=copy: self._copy(text))
                button.grid(row=number, column=2, sticky="e")
            buttons.append(button)
        return buttons

    def _suggestions(self, query):
        needle = query.strip().lower()
        known = [r.host for r in self.app.history.suggest_hosts(needle, unique_hosts=True)]
        names = dict.fromkeys([*self.app.recent.suggest(needle), *known])
        return [(name, "", None) for name in list(names)[:50]]

    def _timeout_changed(self):
        seconds = int(self.timeout_choice.get())
        self.timeout_select.update([""] * len(settings_store.TIMEOUTS))
        try:
            self.app.settings.save_timeout(seconds)
        except OSError:
            self.message.set("The timeout could not be saved.")

    def _copy(self, text):
        self.window.clipboard_clear()
        self.window.clipboard_append(text)
        self.message.set(f"Copied {text}")

    def _background(self, task, timeout, done):
        """Run task off the interface thread; call done(result, error, finished) in time."""
        outcome = []
        started = time.monotonic()
        widget = self.body

        def work():
            try:
                outcome.append((task(), None))
            except Exception as error:
                outcome.append((None, error))

        # The thread is left behind if the system call outlasts the timeout.
        worker = threading.Thread(target=work, daemon=True)
        worker.start()

        def poll():
            if not widget.winfo_exists():
                return
            if worker.is_alive() and time.monotonic() - started < timeout:
                self.window.after(50, poll)
                return
            result, error = outcome[0] if outcome else (None, None)
            done(result, error, bool(outcome))

        self.window.after(20, poll)

    def _hosts_document(self):
        try:
            return HostsDocument(self.app.system.read())
        except OSError:
            return HostsDocument("")

    def resolve(self):
        if self.busy or self.detailing:
            return
        self.field.close()
        self.app.lookup_record = None
        self._render()
        self.headline.set("")
        self.message.set("")
        try:
            host = resolver.extract_host(self.domain.get())
        except resolver.LookupFailed as error:
            self.message.set(str(error))
            return
        self.busy = True
        self.resolve_button.state(["disabled"])
        self.headline.set(f"Looking up {host}…")
        timeout = self.app.settings.timeout
        document = self._hosts_document()
        listed = any(e.host.lower() == host for e in document.entries())
        resolve, origin = self.app.resolve, self.app.dns_origin

        def task():
            # Asked first, because looking the name up fills the cache it reports on.
            came_from = ("", "") if listed else origin(host, timeout / 2)
            asked = time.monotonic()
            found = resolve(host)
            return found, came_from, round((time.monotonic() - asked) * 1000)

        def done(result, error, finished):
            self.busy = False
            self.resolve_button.state(["!disabled"])
            self._report(host, document, result, error, finished, timeout)

        self._background(task, timeout, done)

    def _report(self, host, document, result, error, finished, timeout):
        self.headline.set(host)
        if not finished:
            self.message.set(
                f"No answer within {timeout} seconds. The DNS server may be unreachable. "
                "You can choose a longer timeout below.")
            return
        addresses, came_from, millis = ([], ("", ""), None) if error else result
        label, note = resolver.source(document, host, addresses)
        if error and label != "Blocked":
            self.message.set(str(error))
            return
        self.app.recent_add(host)
        if not addresses:
            note = "The hosts file blocks this name, so the system returns no address."
        local = label in ("Hosts file", "Blocked")
        self.app.lookup_record = {
            "headline": host if millis is None else f"{host}   ·   {millis} ms",
            "note": note,
            "addresses": list(addresses),
            "label": label,
            "source": [(label, "No DNS server was needed." if local
                        else "Finding the DNS server…", None)],
            "pending": not local,
        }
        self._render()
        if not local:
            self._find_server(host, came_from, timeout)

    def _find_server(self, host, came_from, timeout):
        interface, origin = came_from
        record = self.app.lookup_record
        self.detailing = True
        servers, name = self.app.dns_servers, self.app.dns_name

        def task():
            started = time.monotonic()
            found = servers(host, interface, timeout)
            left = max(timeout - (time.monotonic() - started), 0.1)
            title = name(found.addresses[0], min(left, timeout) * 0.8) if found.addresses else ""
            return found, title

        def done(result, error, finished):
            self.detailing = False
            record.pop("pending", None)
            record["source"] = self._server_rows(record["label"], origin, result, error, finished)
            self._render()

        self._background(task, timeout, done)

    def _server_rows(self, label, origin, result, error, finished):
        if not finished:
            return [(label, "The system did not answer in time.", None)]
        if error or not result[0].addresses:
            return [(label, "The DNS server could not be read from the system.", None)]
        found, name = result
        first, others = found.addresses[0], found.addresses[1:]
        rows = [("DNS server", name or "No host name", None), ("Address", first, first)]
        if label != "DNS":
            rows.append(("Also used", "Hosts file", None))
        network = "  ·  ".join(part for part in (found.interface, origin) if part)
        if network:
            rows.append(("Network", network, None))
        if others:
            rows.append(("Also set up", "\n".join(others[:3]), None))
        return rows
