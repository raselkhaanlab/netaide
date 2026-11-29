"""The Ports page: what listens on this computer, and stopping your own processes."""

from __future__ import annotations

import threading
import time
from tkinter import StringVar, ttk

from . import ports, system_ops

COLUMNS = (
    ("port", "Port", 70, False),
    ("address", "Address", 170, True),
    ("process", "Process", 150, True),
    ("pid", "PID", 80, False),
    ("user", "User", 100, False),
)


def _short(text, limit=90):
    return text if len(text) <= limit else text[:limit - 1] + "\u2026"


class PortsPanel:
    """The list and what is selected live on the app, so they survive a rebuild."""

    def __init__(self, theme, parent, app):
        self.theme = theme
        self.app = app
        self.window = app.root
        self.note = StringVar(self.window)
        self.command = StringVar(self.window)
        self.folder = StringVar(self.window)
        self.advice = StringVar(self.window)
        self._shown = {}
        self._command = ""
        px = theme.px

        toolbar = ttk.Frame(parent)
        toolbar.pack(fill="x", pady=(px(10), 0))
        self.refresh_button = ttk.Button(
            toolbar, text="Refresh", style="Secondary.TButton", command=self.refresh)
        self.admin_button = ttk.Button(
            toolbar, text="Show all (admin)", style="Secondary.TButton", command=self.show_all)
        self.admin_button.pack(side="right", padx=(px(8), 0))
        self.refresh_button.pack(side="right", padx=(px(8), 0))
        self.search = ttk.Entry(
            toolbar, textvariable=app.port_query, style="Search.TEntry", font=theme.body)
        self.search.pack(side="left", fill="x", expand=True)
        self.search.bind("<Escape>", lambda _event: app.port_query.set(""))
        self.search.bind("<Down>", lambda _event: self.tree.focus_set())
        self.placeholder = ttk.Label(
            self.search, text="Search by port, process or command",
            style="Placeholder.TLabel", cursor="xterm")
        self.placeholder.bind("<Button-1>", lambda _event: self.search.focus_set())
        self.note_label = ttk.Label(
            parent, textvariable=self.note, style="Muted.TLabel", wraplength=px(700),
            justify="left")

        self._build_details(parent)
        self._build_table(parent)
        trace = app.port_query.trace_add("write", lambda *_args: self.show())
        self.search.bind(
            "<Destroy>", lambda _event: app.port_query.trace_remove("write", trace))
        self.show()

    def _build_details(self, parent):
        px = self.theme.px
        details = ttk.Frame(parent)
        details.pack(side="bottom", fill="x", pady=(px(10), 0))
        self.stop_button = ttk.Button(
            details, text="Stop process", style="Danger.TButton", command=self.stop)
        self.stop_button.pack(side="right", anchor="n", padx=(px(12), 0))
        text = ttk.Frame(details)
        text.pack(side="left", fill="x", expand=True)
        text.columnconfigure(1, weight=1)
        for row, (title, variable) in enumerate(
            (("Command", self.command), ("Folder", self.folder))
        ):
            ttk.Label(text, text=title, style="Muted.TLabel").grid(
                row=row, column=0, sticky="nw", padx=(0, px(12)))
            ttk.Label(text, textvariable=variable, style="Tone.TLabel", width=1).grid(
                row=row, column=1, sticky="ew")
        self.advice_label = ttk.Label(
            text, textvariable=self.advice, style="Muted.TLabel", wraplength=px(520),
            justify="left")
        self.advice_label.grid(row=2, column=0, columnspan=2, sticky="w", pady=(px(4), 0))
        self.copy_button = ttk.Button(
            text, text="Copy command", style="Link.TButton", command=self.copy)
        self.copy_button.grid(row=3, column=0, columnspan=2, sticky="w")
        self.copy_button.grid_remove()

    def _build_table(self, parent):
        px = self.theme.px
        self.card = ttk.Frame(parent, style="Card.TFrame", padding=px(8))
        self.card.pack(fill="both", expand=True, pady=(px(10), 0))
        self.card.columnconfigure(0, weight=1)
        self.card.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(
            self.card, columns=[c[0] for c in COLUMNS], show="headings",
            style="Hosts.Treeview", height=3, selectmode="browse")
        for column, title, width, stretch in COLUMNS:
            self.tree.heading(column, text=title, anchor="w")
            self.tree.column(column, width=px(width), minwidth=px(60), stretch=stretch)
        scrollbar = ttk.Scrollbar(
            self.card, command=self.tree.yview, style="Slim.Vertical.TScrollbar")

        def scrolled(first, last):
            scrollbar.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                scrollbar.grid_remove()
            else:
                scrollbar.grid()

        self.tree.configure(yscrollcommand=scrolled)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.empty = ttk.Label(self.card, style="Empty.TLabel", justify="center")
        self._colour_rows()
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self._selected())
        self.tree.bind("<<StopProcess>>", lambda _event: self.stop())
        for key in ("<Delete>", "<BackSpace>"):
            self.tree.bind(key, lambda _event: self.stop())
        self.tree.bind("<FocusIn>", lambda _event: self._focused(True))
        self.tree.bind("<FocusOut>", lambda _event: self._focused(False))

    def _focused(self, focused):
        self.card.state(["focus"] if focused else ["!focus"])
        items = self.tree.get_children()
        if focused and items and not self.tree.focus():
            self.tree.focus(items[0])
            if not self.tree.selection():
                self.tree.selection_set(items[0])

    def _colour_rows(self):
        colors = self.theme.colors
        self.tree.tag_configure("stripe", background=colors["stripe"])
        self.tree.tag_configure("plain", background=colors["surface"])

    def retheme(self, theme):
        self.theme = theme
        self._colour_rows()

    def _matches(self, listener, query):
        if query.isdigit():
            return query in str(listener.port) or query == str(listener.pid)
        words = (listener.name or "unknown", listener.command, listener.user, listener.address)
        return any(query in word.lower() for word in words)

    def show(self):
        query = self.app.port_query.get().strip().lower()
        self.tree.delete(*self.tree.get_children())
        self._shown = {}
        chosen = None
        matches = [f for f in self.app.port_found if not query or self._matches(f, query)]
        for listener in matches:
            item = self.tree.insert("", "end", values=(
                listener.port, listener.address, listener.name or "Unknown",
                "-" if listener.pid is None else listener.pid,
                "You" if listener.mine else listener.user or "-"))
            self._shown[item] = listener
            if (listener.port, listener.pid) == self.app.port_selected:
                chosen = item
        if chosen:
            self.tree.selection_set(chosen)
            self.tree.focus(chosen)
            self.tree.see(chosen)
        self._set_note(query)
        if matches:
            self.empty.place_forget()
        else:
            if self.app.port_busy:
                message = "Looking for listening ports..."
            elif query:
                message = "No listening port matches the search"
            else:
                message = "No listening ports found"
            self.empty.configure(text=message)
            self.empty.place(relx=0.5, rely=0.55, anchor="center")
        if query:
            self.placeholder.place_forget()
        else:
            self.placeholder.place(x=self.theme.px(14), rely=0.5, anchor="w")
        self._selected(remember=bool(chosen))

    def _set_note(self, query):
        """Answer the question behind a port number: is that port free?"""
        app = self.app
        text = app.port_error
        port = int(query) if query.isdigit() and len(query) <= 5 else 0
        listed = any(f.port == port for f in app.port_found)
        if not text and 0 < port <= 65535 and not listed and not app.port_busy:
            if app.port_source.in_use(port):
                text = (f"Port {port} is in use, but its process is not visible without "
                        "administrator rights. Choose Show all (admin).")
            elif any(query in str(f.port) for f in app.port_found):
                text = f"Port {port} is free. The list shows ports containing {port}."
            else:
                text = f"Nothing is listening on port {port}. It is free to use."
        if not text and app.port_admin:
            text = ("Read with administrator rights, as it was at that moment. Refresh returns "
                    "to the normal view.")
        self.note.set(text)
        if text:
            self.note_label.pack(anchor="w", pady=(self.theme.px(8), 0), before=self.card)
        else:
            self.note_label.pack_forget()

    def _current(self):
        chosen = self.tree.selection()
        return self._shown.get(chosen[0]) if chosen else None

    def _way_to_stop(self, listener):
        """"user", "admin", or None when it cannot be stopped from here."""
        source = self.app.port_source
        if not source.refusal(listener):
            return "user"
        if not listener.mine and not source.refusal(listener, admin=True):
            return "admin"
        return None

    def _selected(self, remember=True):
        chosen = set(self.tree.selection())
        for index, item in enumerate(self.tree.get_children()):
            tags = [] if item in chosen else ["stripe" if index % 2 else "plain"]
            self.tree.item(item, tags=tags)
        listener = self._current()
        if listener and remember:
            self.app.port_selected = (listener.port, listener.pid)
        source = self.app.port_source
        way, advice, self._command = None, "", ""
        if listener:
            way = self._way_to_stop(listener)
            other = source.remedy(listener)
            if other:
                self._command = other[1]
                advice = f"{other[0]}\n{other[1]}"
            elif way == "admin":
                advice = "It belongs to another user or the system. Your password is asked."
            elif way is None:
                advice = source.refusal(listener)
                if listener.pid is None:
                    advice += " Choose Show all (admin)."
            else:
                advice = source.warning(listener)
        self.command.set(_short(listener.command) if listener and listener.command else "-")
        self.folder.set(_short(listener.folder) if listener and listener.folder else "-")
        self.advice.set(advice if listener else "Select a port to see which program holds it.")
        if self._command:
            self.copy_button.grid()
        else:
            self.copy_button.grid_remove()
        busy = self.app.port_busy
        self.stop_button.configure(text="Stop (admin)" if way == "admin" else "Stop process")
        self.stop_button.state(["disabled" if busy or way is None else "!disabled"])
        for button in (self.refresh_button, self.admin_button):
            button.state(["disabled" if busy else "!disabled"])

    def copy(self):
        self.window.clipboard_clear()
        self.window.clipboard_append(self._command)
        self.app._set_status("Command copied.", "success")

    def _background(self, task, done):
        """Run task off the interface thread, then give done its result and error."""
        app = self.app
        app.port_busy = True
        outcome = []

        def work():
            try:
                outcome.append((task(), None))
            except Exception as error:
                outcome.append((None, error))

        worker = threading.Thread(target=work, daemon=True)
        worker.start()

        def poll():
            if worker.is_alive():
                app.root.after(50, poll)
                return
            app.port_busy = False
            done(*outcome[0])

        self._selected(remember=False)
        app.root.after(20, poll)

    def refresh(self):
        if self.app.port_busy:
            return
        self._background(self.app.port_source.listeners, self._listed)
        self.show()

    def _listed(self, found, error):
        app = self.app
        app.port_error = f"The ports could not be read: {error}" if error else ""
        if not error:
            app.port_found, app.port_admin = found, False
        # The page may have been rebuilt while the list was read.
        app.ports_panel.show()

    def show_all(self):
        if self.app.port_busy:
            return
        self.app._set_status("Waiting for administrator rights...", "busy")
        self._background(self.app.port_admin_source.listeners, self._listed_all)

    def _listed_all(self, found, error):
        app = self.app
        if isinstance(error, system_ops.Cancelled):
            app._set_status("Administrator prompt cancelled.", "idle")
        elif error:
            app._set_status("The ports could not be read as administrator.", "error")
            app.show_error("Ports not read", str(error))
        else:
            app.port_found, app.port_admin, app.port_error = found, True, ""
            app._set_status("All ports read.", "success")
        app.ports_panel.show()

    def stop(self):
        listener = self._current()
        source = self.app.port_source
        if self.app.port_busy or not listener:
            return
        way = self._way_to_stop(listener)
        if way is None:
            return
        held = sorted({f.port for f in self.app.port_found if f.pid == listener.pid})
        parts = [
            f"Stop {listener.name} (PID {listener.pid})?",
            f"It listens on port {', '.join(str(port) for port in held)}.",
        ]
        if listener.command:
            parts.append(_short(listener.command, 200))
        if source.warning(listener):
            parts.append(source.warning(listener))
        if way == "admin":
            parts.append(f"It belongs to {listener.user or 'another user'}. Your administrator "
                         "password is asked.")
        if self.window.tk.call("tk", "windowingsystem") == "win32":
            parts.append("Windows ends it at once, without a chance to save.")
        if self.app.messages.askyesno(
            "Stop process", "\n\n".join(parts), parent=self.window, confirm="Stop",
            danger=True,
        ):
            self._end(listener, held, way, force=False)

    def _end(self, listener, held, way, force):
        source, settle = self.app.port_source, self.app.port_settle
        administrator = self.app.port_admin_source

        def task():
            if way == "admin":
                return administrator.stop(listener, force=force, settle=settle)
            result = source.stop(listener, force=force)
            if result == ports.STOPPED:
                # Long enough for a supervisor to start the program again.
                time.sleep(settle)
            return result, source.listeners()

        self.app._set_status(f"Stopping {listener.name}...", "busy")
        self._background(
            task, lambda value, error: self._ended(listener, held, way, value, error))

    def _ended(self, listener, held, way, value, error):
        app = self.app
        if isinstance(error, system_ops.Cancelled):
            app._set_status("Administrator prompt cancelled. Nothing was stopped.", "idle")
            app.ports_panel.show()
            return
        if error:
            app._set_status(f"{listener.name} was not stopped.", "error")
            app.show_error("Process not stopped", str(error))
            app.ports_panel.refresh()
            return
        result, app.port_found = value
        app.port_admin = way == "admin"
        app.ports_panel.show()
        if result == ports.RUNNING:
            if app.messages.askyesno(
                "Still running",
                f"{listener.name} did not stop. Force stop it? Unsaved work in it is lost.",
                parent=app.root, confirm="Force stop", danger=True,
            ):
                app.ports_panel._end(listener, held, way, force=True)
            else:
                app._set_status(f"{listener.name} is still running.", "idle")
            return
        taken = [f for f in app.port_found if f.port in held]
        if taken:
            again = taken[0]
            app._set_status(
                f"Port {again.port} is still in use by {again.name or 'another process'}; "
                "something may have restarted it.", "error")
        else:
            noun = "Port" if len(held) == 1 else "Ports"
            verb = "is" if len(held) == 1 else "are"
            app._set_status(
                f"Stopped {listener.name}. {noun} {', '.join(map(str, held))} {verb} free.",
                "success")
