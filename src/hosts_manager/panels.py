"""Pages of the main window other than the hosts table."""

from __future__ import annotations

import threading
import time
import tkinter as tk
from tkinter import ttk

from . import probe, resolver
from . import settings as settings_store
from .autocomplete import SuggestField
from .dropdown import SelectButton
from .hosts_core import HostsDocument, family, is_blocked, is_valid_ip, normalize_ip
from .scrolling import ScrollFrame


def _timed(label):
    """The timing that belongs beside a result row."""
    return {"TCP": "TCP", "TLS": "TLS", "HTTP": "Server"}.get(label)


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
        self.testing = False
        self.port = app.port_text
        self.ip = app.ip_text
        self.map_button = None
        self.timing = tk.StringVar(app.root)
        self.marked = []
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
        self.body = ttk.Frame(card, style="Surface.TFrame", padding=(px(16), px(10)))
        self.body.pack(fill="both", expand=True)
        ttk.Label(self.body, style="Hint.TLabel",
                  text="See where a domain points on this computer, then test the connection."
                  ).pack(anchor="w", pady=(0, px(8)))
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

        self.scroll = ScrollFrame(theme, self.body)
        self.scroll.frame.pack(fill="both", expand=True, pady=(px(8), 0))
        content = self.scroll.content
        headline = ttk.Label(content, textvariable=self.headline, style="Field.TLabel",
                             wraplength=px(700), justify="left")
        headline.pack(anchor="w")
        self.message_label = ttk.Label(content, textvariable=self.message, style="Warning.TLabel",
                                       wraplength=px(700), justify="left")
        self._show_when_filled(self.message, self.message_label, after=headline)
        cards = ttk.Frame(content, style="Surface.TFrame")
        cards.pack(fill="x")
        cards.columnconfigure((0, 1), weight=1, uniform="card")
        self.address_card = ttk.Frame(cards, style="Surface.TFrame")
        self.address_card.grid(row=0, column=0, sticky="nsew", padx=(0, px(6)))
        self.source_card = ttk.Frame(cards, style="Surface.TFrame")
        self.source_card.grid(row=0, column=1, sticky="nsew", padx=(px(6), 0))

        tester = ttk.Frame(content, style="Surface.TFrame")
        tester.pack(fill="x", pady=(px(10), 0))
        # The two fields share whatever width the labels and the button leave.
        tester.columnconfigure(1, weight=3)
        tester.columnconfigure(3, weight=2)
        ttk.Label(tester, text="IP", style="Field.TLabel").grid(row=0, column=0, padx=(0, px(8)))
        self.ip_field = SuggestField(
            theme, tester, self.ip, self._known_addresses, width=8, list_width=300)
        self.ip_field.frame.grid(row=0, column=1, sticky="new")
        self.ip_field.entry.bind("<Return>", lambda _event: self.test_connection(), add="+")
        ttk.Label(tester, text="Port", style="Field.TLabel").grid(row=0, column=2, padx=px(8))
        self.port_field = SuggestField(
            theme, tester, self.port, self._ports, width=8, list_width=320)
        self.port_field.frame.grid(row=0, column=3, sticky="new")
        self.port_field.entry.bind("<Return>", lambda _event: self._port_return())
        self.port_field.entry.bind(
            "<KP_Enter>", lambda _event: self._port_return())
        self.test_button = ttk.Button(tester, text="Test connection",
                                      style="DialogSecondary.TButton",
                                      command=self.test_connection)
        self.test_button.grid(row=0, column=4, padx=(px(8), px(12)))
        self.connection_card = ttk.Frame(content, style="Surface.TFrame")
        self.connection_card.pack(fill="x")
        self.timing_label = ttk.Label(content, textvariable=self.timing, style="Hint.TLabel",
                                      wraplength=px(700), justify="left")
        self._show_when_filled(self.timing, self.timing_label, after=self.connection_card,
                               pady=(px(6), 0))

        self._watch(self.ip, lambda: self._update_buttons(), self.body)
        self._watch(self.domain, lambda: self._domain_changed(), self.body)
        ttk.Label(content, style="Hint.TLabel",
                  text="Resolve fills in the first address. Choose another, or type your own "
                       "to try it before adding it to the hosts file.").pack(
            anchor="w", after=tester)

        record = app.lookup_record
        if record and record.pop("pending", False):
            record["source"] = [(record["label"], "Resolve again to see the DNS server.", None)]
        self._render()

    def _watch(self, variable, action, widget):
        """Run action when a variable changes, for as long as widget exists."""
        def update(*_):
            if widget.winfo_exists():
                action()

        trace = variable.trace_add("write", update)
        # Some variables outlive this panel, so their traces have to go with its widgets.
        widget.bind("<Destroy>", lambda event: event.widget is widget
                    and variable.trace_remove("write", trace), add="+")

    def _show_when_filled(self, variable, label, **place):
        """Keep an empty line from taking space."""
        def update():
            if variable.get():
                label.pack(anchor="w", **place)
            else:
                label.pack_forget()

        self._watch(variable, update, label)
        update()

    def retheme(self, theme):
        self.theme = theme
        self.field.dropdown.retheme(theme)
        self.field.button.configure(image=theme.chevron())
        self.timeout_select.retheme(theme)
        self.port_field.dropdown.retheme(theme)
        self.port_field.button.configure(image=theme.chevron())
        self.ip_field.dropdown.retheme(theme)
        self.ip_field.button.configure(image=theme.chevron())
        self.scroll.retheme(theme)
        self._render()

    def close_dropdowns(self):
        self.field.close()
        self.timeout_select.dropdown.hide()
        self.port_field.close()
        self.ip_field.close()

    def addresses(self):
        record = self.app.lookup_record
        return list(record["addresses"]) if record else []

    def _render(self):
        """Draw the stored result, or nothing when there is none."""
        for card in (self.address_card, self.source_card, self.connection_card):
            for child in card.winfo_children():
                child.destroy()
            # An emptied frame keeps its old height unless it is told to shrink.
            card.configure(height=1)
        self.copy_buttons, self.server_copy, self.boxes, self.marked = [], None, [], []
        self.map_button = None
        self.timing.set("")
        self._update_buttons()
        record = self.app.lookup_record
        if record:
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
        if self.app.connection_record:
            self._fill_connection(**self.app.connection_record)

    def _fill_connection(self, host, address, port, report, own):
        timings = report.timings
        rows = [
            (row.label, row.value,
             None, row.ok, f"{timings[key]} ms" if (key := _timed(row.label)) in timings else "")
            for row in report.rows
        ]
        title = f"Connection to {address} : {port}"
        if own:
            title += "   \u00b7   your address"
        self._fill(self.connection_card, title, rows, wrap=self.theme.px(480))
        record = self.app.lookup_record
        steps = []
        if not own and record and record.get("millis") is not None:
            steps.append(("DNS", record["millis"]))
        steps += list(timings.items())
        if timings:
            self.timing.set("Time:   " + "   |   ".join(f"{n} {ms} ms" for n, ms in steps))
        if own:
            self.map_button = ttk.Button(
                self.connection_card, text="Add to hosts", style="DialogPrimary.TButton",
                command=lambda: self.app.add_mapping(address, host))
            self.map_button.pack(anchor="e", pady=(self.theme.px(8), 0))

    def _fill(self, card, title, rows, wrap=None):
        colors, px = self.theme.colors, self.theme.px
        box = tk.Frame(card, background=colors["surface"], highlightthickness=1,
                       highlightbackground=colors["border"], highlightcolor=colors["border"],
                       padx=px(14), pady=px(10))
        box.pack(fill="both", expand=True, pady=(px(8), 0))
        self.boxes.append(box)
        ttk.Label(box, text=title, style="Field.TLabel").pack(anchor="w", pady=(0, px(4)))
        table = ttk.Frame(box, style="Surface.TFrame")
        table.pack(fill="x")
        table.columnconfigure(1, weight=1)
        buttons = []
        for number, (label, value, copy, *state) in enumerate(rows):
            ok, note = state or (True, "")
            ttk.Label(table, text=label, style="Hint.TLabel").grid(
                row=number, column=0, sticky="nw", padx=(0, px(12)), pady=px(1))
            text = ttk.Label(table, text=value if ok else f"\u2298  {value}",
                             style="Body.TLabel" if ok else "Error.TLabel",
                             wraplength=wrap or px(210), justify="left")
            text.grid(row=number, column=1, sticky="w", pady=px(1))
            if not ok:
                self.marked.append(text)
            if note:
                ttk.Label(table, text=note, style="Hint.TLabel").grid(
                    row=number, column=2, sticky="ne")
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

    def _resolved(self):
        """Addresses from the last lookup that can be connected to."""
        record = self.app.lookup_record
        return [a for a in record["addresses"] if not is_blocked(a)] if record else []

    def _update_buttons(self):
        working = self.busy or self.testing
        testable = bool(self.ip.get().strip() or self._resolved())
        self.resolve_button.state(["disabled" if working else "!disabled"])
        self.test_button.state(["!disabled" if testable and not working else "disabled"])

    def _domain_changed(self):
        """Keep a filled-in address only while the field still names the domain it came from."""
        filled = self.app.filled_ip
        if filled and self.ip.get() in (filled, ""):
            try:
                host = resolver.extract_host(self.domain.get())
            except resolver.LookupFailed:
                host = ""
            record = self.app.lookup_record
            self.ip.set(filled if record and record["host"] == host else "")
        self._update_buttons()

    def _fill_ip(self, address):
        """Put a looked-up address in the IP field, replacing whatever was there."""
        self.app.filled_ip = address
        self.ip.set(address)

    def _ports(self, query):
        needle = query.strip().lower()
        return [(str(port), name, None) for port, name in probe.PORTS
                if needle in str(port) or needle in name.lower()]

    def _port_return(self):
        """Enter picks the highlighted or first matching service; otherwise it starts the test."""
        field = self.port_field
        searching = not self.port.get().strip().isdigit()
        if field.is_open() and (field.dropdown.highlighted >= 0 or searching):
            field.choose(max(field.dropdown.highlighted, 0))
        else:
            field.close()
            self.test_connection()
        return "break"

    def _use_service_name(self):
        """Replace a typed service name with its number when only one port matches it."""
        typed = self.port.get().strip()
        if not typed or typed.isdigit():
            return
        matches = self._ports(typed)
        if len(matches) != 1:
            raise ValueError("Choose a service from the port list, or type a port number.")
        self.port.set(matches[0][0])

    def _known_addresses(self, query):
        needle = query.strip().lower()
        found = {a: "resolved" for a in self._resolved() if needle in a.lower()}
        for address in self.app.history.suggest_ips(needle):
            if not is_blocked(address):
                found.setdefault(address, "from history")
        return [(address, note, None) for address, note in list(found.items())[:50]]

    def _target(self):
        """(host, address, whether the user supplied it), or raise ValueError with the reason."""
        try:
            host = resolver.extract_host(self.domain.get())
        except resolver.LookupFailed as error:
            raise ValueError(str(error)) from error
        typed = self.ip.get().strip()
        resolved = self._resolved()
        record = self.app.lookup_record
        same_name = bool(record) and record["host"] == host
        if not typed:
            if not same_name or not resolved:
                raise ValueError("Resolve the name first, or enter an IP address.")
            return host, resolved[0], False
        if not is_valid_ip(typed):
            raise ValueError(f"'{typed}' is not a valid IP address.")
        if is_blocked(typed):
            raise ValueError(f"{typed} blocks a name, so there is nothing to connect to.")
        known = {normalize_ip(a) for a in resolved} if same_name else set()
        return host, typed, normalize_ip(typed) not in known

    def test_connection(self):
        if self.busy or self.testing:
            return
        self.port_field.close()
        self.ip_field.close()
        try:
            host, address, own = self._target()
            self._use_service_name()
            port = probe.parse_port(self.port.get())
        except ValueError as error:
            self.message.set(str(error))
            return
        self.app.connection_record = None
        self.message.set("")
        self._render()
        timeout, run = self.app.settings.timeout, self.app.probe
        self.testing = True
        self._update_buttons()
        self.timing.set(f"Testing port {port}\u2026")

        def task():
            return run(host, address, port, timeout)

        def done(report, error, finished):
            self.testing = False
            self.timing.set("")
            if finished and not error:
                self.app.connection_record = {
                    "host": host, "address": address, "port": port, "report": report,
                    "own": own}
                self._render()
            else:
                self.message.set(f"The connection test failed: {error}" if finished
                                 else "The connection test did not finish in time.")
                self._update_buttons()

        # Connecting, securing and asking each get the chosen timeout.
        self._background(task, timeout * 3 + 1, done)

    def resolve(self):
        if self.busy or self.detailing or self.testing:
            return
        self.field.close()
        self.app.lookup_record = None
        self.app.connection_record = None
        self.headline.set("")
        self.message.set("")
        if self.ip.get() == self.app.filled_ip:
            self._fill_ip("")
        self._render()
        try:
            host = resolver.extract_host(self.domain.get())
        except resolver.LookupFailed as error:
            self.message.set(str(error))
            return
        self.busy = True
        self._update_buttons()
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
            self._report(host, document, result, error, finished, timeout)
            self._update_buttons()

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
            "host": host,
            "millis": millis,
            "headline": host if millis is None else f"{host}   ·   {millis} ms",
            "note": note,
            "addresses": list(addresses),
            "label": label,
            "source": [(label, "No DNS server was needed." if local
                        else "Finding the DNS server…", None)],
            "pending": not local,
        }
        reachable = self._resolved()
        self._fill_ip(reachable[0] if reachable else "")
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
