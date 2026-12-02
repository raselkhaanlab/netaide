"""The Routes page: local HTTPS names for the programs running on this computer."""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk

from . import proxy, proxy_service
from .dialogs import Dialog

COLUMNS = (
    ("name", "Name", 280, True),
    ("port", "Port", 90, False),
    ("state", "State", 120, False),
)
SECTION_NOTE = (
    "Reach a program on this computer by a name over HTTPS, for example https://app.test. "
    "Names end in .test or .localhost."
)


def holders_text(listeners):
    lines = []
    for found in listeners:
        who = found.name or "a program that is not visible without administrator rights"
        details = [f"PID {found.pid}"] if found.pid is not None else []
        if found.user:
            details.append(f"user {found.user}")
        lines.append(f"Port {found.port}: {who}" + (f" ({', '.join(details)})" if details else ""))
    return "\n".join(dict.fromkeys(lines))


class RouteDialog(Dialog):
    def __init__(self, theme, parent, original, submit):
        super().__init__(theme, parent, "Edit route" if original else "Add route")
        self._original = original
        self._submit = submit
        self.host = tk.StringVar(self.window, original.host if original else "")
        self.port = tk.StringVar(self.window, str(original.port) if original else "")
        self.error = tk.StringVar(self.window)
        ttk.Label(self.body, text="Open a program on this computer by a name over HTTPS.",
                  style="Hint.TLabel").pack(anchor="w", pady=(theme.px(6), 0))
        self.host_entry = self._field("Name", self.host, "for example app.test or app.localhost")
        self.port_entry = self._field("Port of your program", self.port, "for example 3000")
        ttk.Label(self.body, textvariable=self.error, style="Error.TLabel",
                  wraplength=theme.px(380), justify="left").pack(
            anchor="w", pady=(theme.px(6), 0))
        row = self.button_row()
        row.pack_configure(side="bottom")
        self.button(row, "Save changes" if original else "Add route", "Primary", self.save)
        self.button(row, "Cancel", "Secondary", self.close)
        self.window.bind("<Return>", lambda _event: self.save())
        for variable in (self.host, self.port):
            variable.trace_add("write", lambda *_: self.error.set(""))
        self.show(self.host_entry, size=(theme.px(460), 0))

    def _field(self, label, variable, hint):
        ttk.Label(self.body, text=label, style="Field.TLabel").pack(
            anchor="w", pady=(self.theme.px(10), self.theme.px(4)))
        entry = ttk.Entry(self.body, textvariable=variable, width=44, style="Combo.TEntry",
                          font=self.theme.body)
        entry.pack(fill="x")
        ttk.Label(self.body, text=hint, style="Hint.TLabel").pack(anchor="w")
        return entry

    def save(self):
        if self._submit(self._original, self.host.get(), self.port.get(), self.error.set):
            self.close()


class RoutesPanel:
    """What is shown lives on the app, so it survives the page being built again."""

    def __init__(self, theme, parent, app):
        self.theme = theme
        self.app = app
        self.window = app.root
        self.headline = tk.StringVar(self.window)
        self.note = tk.StringVar(self.window)
        self._shown = {}
        self.dialog = None
        px = theme.px

        top = ttk.Frame(parent)
        top.pack(fill="x", pady=(px(10), 0))
        self.start_button = ttk.Button(
            top, text="Start proxy", style="Primary.TButton", command=self.toggle_proxy)
        self.start_button.pack(side="right", padx=(px(8), 0))
        self.setup_button = ttk.Button(
            top, text="Set up", style="Secondary.TButton", command=self.set_up)
        self.setup_button.pack(side="right", padx=(px(8), 0))
        ttk.Label(top, textvariable=self.headline, style="Tone.TLabel", width=1).pack(
            side="left", fill="x", expand=True)

        self.checklist = ttk.Frame(parent)
        self.checklist.pack(fill="x", pady=(px(8), 0))
        self.note_label = ttk.Label(parent, textvariable=self.note, style="Muted.TLabel",
                                    wraplength=px(700), justify="left")
        self._build_buttons(parent)
        self._build_table(parent)
        self.show()

    def _build_buttons(self, parent):
        px = self.theme.px
        row = ttk.Frame(parent)
        row.pack(side="bottom", fill="x", pady=(px(10), 0))
        self.buttons = {}
        for key, text, kind, command, side in (
            ("add", "Add route", "Primary", self.add, "left"),
            ("edit", "Edit", "Secondary", self.edit, "left"),
            ("remove", "Remove", "Danger", self.remove, "left"),
            ("toggle", "Turn off", "Secondary", self.toggle, "left"),
            ("open", "Open in browser", "Link", self.open, "right"),
            ("teardown", "Remove proxy setup", "Link", self.remove_setup, "right"),
        ):
            button = ttk.Button(row, text=text, style=f"{kind}.TButton", command=command)
            button.pack(side=side, padx=(px(8), 0) if side == "right" else (0, px(8)))
            self.buttons[key] = button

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
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.empty = ttk.Label(self.card, style="Empty.TLabel", justify="center")
        self._colour_rows()
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self._selected())
        self.tree.bind("<Double-Button-1>", lambda _event: self.edit())
        self.tree.bind("<Return>", lambda _event: self.edit())
        for key in ("<Delete>", "<BackSpace>"):
            self.tree.bind(key, lambda _event: self.remove())
        self.tree.bind("<FocusIn>", lambda _event: self.card.state(["focus"]))
        self.tree.bind("<FocusOut>", lambda _event: self.card.state(["!focus"]))

    def _colour_rows(self):
        colors = self.theme.colors
        self.tree.tag_configure("stripe", background=colors["stripe"])
        self.tree.tag_configure("plain", background=colors["surface"])

    def retheme(self, theme):
        self.theme = theme
        self._colour_rows()

    def _lines(self, status):
        """(ok, text) for each thing that must be in place, in the order it matters."""
        lines = []
        if status.certificate == "missing":
            lines.append((False, "No certificate yet. Choose Set up."))
        elif status.certificate == "problem":
            lines.append((False, status.certificate_problem))
        else:
            lines.append((True, "Certificate made, valid only for .test and .localhost."))
            lines.append((status.system_trusted,
                          "Trusted by this computer." if status.system_trusted
                          else "Not trusted by this computer yet. Choose Set up."))
            if not status.browsers_supported:
                lines.append((True, "Your browsers use the computer's list."))
            elif not status.browsers_tool:
                lines.append((False, "Chrome and Firefox need the NSS tools to trust it "
                                     "(Debian and Ubuntu: libnss3-tools)."))
            elif not status.browsers:
                lines.append((None, "No Chrome or Firefox profile was found."))
            elif status.browsers_trusted:
                lines.append((True, "Trusted in Chrome and Firefox."))
            else:
                left = ", ".join(label for label, trusted in status.browsers if not trusted)
                lines.append((False, f"Not trusted in {left}. Choose Set up."))
        if status.hosts_conflicts:
            lines.append((False, "Points somewhere else in the hosts file: "
                                 f"{', '.join(status.hosts_conflicts)}. Fix it on the Hosts tab."))
        elif status.hosts_missing:
            lines.append((False, f"Not in the hosts file yet: {', '.join(status.hosts_missing)}. "
                                 "They are added when you start the proxy."))
        return lines

    def _draw_checklist(self, status):
        px = self.theme.px
        for child in self.checklist.winfo_children():
            child.destroy()
        for ok, text in self._lines(status):
            row = ttk.Frame(self.checklist)
            row.pack(fill="x", anchor="w")
            mark = "✓" if ok else ("–" if ok is None else "!")
            ttk.Label(row, text=mark, width=2,
                      style="Field.TLabel" if ok else "Warning.TLabel").pack(
                side="left", padx=(0, px(4)))
            ttk.Label(row, text=text, style="Muted.TLabel", wraplength=px(680),
                      justify="left").pack(side="left")

    def show(self):
        app = self.app
        status = app.routes_status
        routes = list(status.routes) if status else app.routes_ctl.routes()
        running = bool(status and status.running)
        if status is None:
            self.headline.set("Reading the proxy setup...")
        elif status.program_problem:
            self.headline.set(status.program_problem)
        elif running:
            self.headline.set("The proxy is running.")
        else:
            self.headline.set("The proxy is stopped.")
        for child in self.checklist.winfo_children():
            child.destroy()
        if status:
            self._draw_checklist(status)
        self.tree.delete(*self.tree.get_children())
        self._shown = {}
        chosen = None
        for route in routes:
            state = "Off" if not route.enabled else ("Serving" if running else "On")
            item = self.tree.insert("", "end", values=(route.host, route.port, state))
            self._shown[item] = route
            if route.host == app.routes_selected:
                chosen = item
        if chosen:
            self.tree.selection_set(chosen)
            self.tree.focus(chosen)
        if routes:
            self.empty.place_forget()
        else:
            self.empty.configure(text="No routes yet.\nChoose Add route to reach a program "
                                      "by a name such as app.test.")
            self.empty.place(relx=0.5, rely=0.55, anchor="center")
        self.note.set(app.routes_note or ("" if routes else SECTION_NOTE))
        if self.note.get():
            self.note_label.pack(anchor="w", pady=(self.theme.px(8), 0), before=self.card)
        else:
            self.note_label.pack_forget()
        self._selected(remember=bool(chosen))

    def _current(self):
        chosen = self.tree.selection()
        return self._shown.get(chosen[0]) if chosen else None

    def _selected(self, remember=True):
        chosen = set(self.tree.selection())
        for index, item in enumerate(self.tree.get_children()):
            self.tree.item(item, tags=[] if item in chosen
                           else ["stripe" if index % 2 else "plain"])
        route = self._current()
        if route and remember:
            self.app.routes_selected = route.host
        self._update_buttons()

    def _update_buttons(self):
        app = self.app
        status = app.routes_status
        route = self._current()
        working = app.routes_busy or app.busy
        running = bool(status and status.running)
        any_on = any(r.enabled for r in (status.routes if status else app.routes_ctl.routes()))
        blocked = bool(status and status.program_problem)
        self.start_button.configure(text="Stop proxy" if running else "Start proxy")
        self.start_button.state(["disabled" if working or status is None
                                 or (not running and (not any_on or blocked)) else "!disabled"])
        self.setup_button.state(["disabled" if working else "!disabled"])
        self.buttons["add"].state(["disabled" if working else "!disabled"])
        self.buttons["teardown"].state(["disabled" if working else "!disabled"])
        for key in ("edit", "remove", "toggle"):
            self.buttons[key].state(["disabled" if working or not route else "!disabled"])
        self.buttons["open"].state(["disabled" if not route or not route.enabled or not running
                                    else "!disabled"])
        self.buttons["toggle"].configure(
            text="Turn on" if route and not route.enabled else "Turn off")

    def _background(self, task, done):
        """Run task off the interface thread, then give done its result and error."""
        app = self.app
        app.routes_busy = True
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
            app.routes_busy = False
            done(*outcome[0])

        self._update_buttons()
        app.root.after(20, poll)

    def refresh(self):
        if self.app.routes_busy:
            return
        text = self.app.text
        self._background(lambda: self.app.routes_ctl.status(text), self._refreshed)

    def _refreshed(self, status, error):
        app = self.app
        if error:
            app.routes_note = f"The proxy setup could not be read: {error}"
        else:
            app.routes_status = status
        app.routes_panel.show()

    def _after(self, message, tone):
        """Show what happened, then read the setup again."""
        app = self.app
        app._set_status(message, tone)
        app.routes_panel.refresh()

    def _changed(self):
        """A route changed: a running proxy follows it, then the page is read again."""
        app = self.app
        app.routes_note = ""
        self._background(app.routes_ctl.apply, self._applied)

    def _applied(self, restarted, error):
        app = self.app
        if error:
            app.routes_note = f"The proxy did not take the change: {error}"
            self._after("The proxy did not take the change.", "error")
        elif restarted:
            self._after("Routes updated and the proxy restarted.", "success")
        else:
            self._after("Route saved.", "success")

    def add(self):
        if self.app.routes_busy or self.app.busy:
            return
        self.dialog = RouteDialog(self.theme, self.window, None, self._save)

    def edit(self):
        route = self._current()
        if route and not (self.app.routes_busy or self.app.busy):
            self.dialog = RouteDialog(self.theme, self.window, route, self._save)

    def _save(self, original, host, port, report):
        ctl = self.app.routes_ctl
        try:
            if original:
                route = ctl.update(original.host, host, port, original.enabled)
            else:
                route = ctl.add(host, port)
        except proxy.ProxyError as error:
            report(str(error))
            return False
        self.app.routes_selected = route.host
        self._changed()
        return True

    def remove(self):
        route = self._current()
        app = self.app
        if not route or app.routes_busy or app.busy:
            return
        text = f"Remove the route for {route.host}?"
        if route.host.endswith(".test"):
            text += ("\n\nIts line in the hosts file stays. Remove it on the Hosts tab if you "
                     "no longer need it.")
        if app.messages.askyesno("Remove route", text, parent=self.window, confirm="Remove",
                                 danger=True):
            app.routes_ctl.remove(route.host)
            app.routes_selected = None
            self._changed()

    def toggle(self):
        route = self._current()
        if route and not (self.app.routes_busy or self.app.busy):
            self.app.routes_ctl.set_enabled(route.host, not route.enabled)
            self._changed()

    def open(self):
        route = self._current()
        if route:
            self.app.open_address(self.app.routes_ctl.url(route.host))

    def toggle_proxy(self):
        status = self.app.routes_status
        if status and status.running:
            self.stop()
        else:
            self.start()

    def start(self):
        app = self.app
        if app.routes_busy or app.busy or app.routes_ctl.running():
            return
        app.routes_note = ""
        plan = app.routes_ctl.hosts_plan(app.text)
        if plan.changed:
            names = "\n".join(plan.added)
            question = ("These names are not in the hosts file yet:\n\n"
                        f"{names}\n\nAdd them, for 127.0.0.1 and ::1? Your administrator "
                        "password is asked once.")
            if app.messages.askyesno("Add names to the hosts file", question,
                                     parent=self.window, confirm="Add"):
                app._save_text(plan.text, "Names added to the hosts file.", saved=self._launch)
                return
        self._launch()

    def _launch(self):
        self.app._set_status("Starting the proxy...", "busy")
        self._background(self.app.routes_ctl.start, self._started)

    def _started(self, _pid, error):
        app = self.app
        if isinstance(error, proxy_service.PortsBusy):
            app.routes_note = ("The proxy could not start because another program uses a port "
                               "it needs:\n" + holders_text(error.listeners)
                               + "\nStop it on the Ports tab, then start the proxy again.")
            self._after("The proxy did not start.", "error")
            app.messages.showerror("Proxy not started", app.routes_note, parent=app.root)
        elif error:
            app.routes_note = str(error)
            self._after("The proxy did not start.", "error")
            app.messages.showerror("Proxy not started", str(error), parent=app.root)
        else:
            self._after("The proxy is running.", "success")

    def stop(self):
        app = self.app
        if app.routes_busy or app.busy:
            return
        app._set_status("Stopping the proxy...", "busy")
        self._background(app.routes_ctl.stop, self._stopped)

    def _stopped(self, _stopped, error):
        if error:
            self.app.routes_note = str(error)
            self._after("The proxy could not be stopped.", "error")
        else:
            self._after("The proxy is stopped.", "success")

    def set_up(self):
        app = self.app
        if app.routes_busy or app.busy:
            return
        app.routes_note = ""
        app._set_status("Setting up. Your administrator password may be asked...", "busy")
        self._background(app.routes_ctl.set_up, self._set_up_done)

    def _set_up_done(self, steps, error):
        app = self.app
        if error:
            app.routes_note = str(error)
            self._after("The setup failed.", "error")
            return
        failed = [step for step in steps if not step.ok]
        if not failed:
            self._after("Set up. Close and reopen your browsers to use it.", "success")
            return
        lines = [f"{step.name}: {step.message or 'failed'}" for step in failed]
        app.routes_note = "\n".join(lines)
        if all(step.cancelled for step in failed):
            self._after("Administrator prompt cancelled. The rest was set up.", "idle")
        else:
            self._after("The setup was not complete.", "error")
            app.messages.showerror("Set up not complete", app.routes_note, parent=app.root)

    def remove_setup(self):
        app = self.app
        if app.routes_busy or app.busy:
            return
        text = ("Remove the proxy setup?\n\nThis stops the proxy, takes NetAide's certificate out "
                "of this computer and your browsers, and deletes the certificate and its key. "
                "Your routes stay, and so do the lines NetAide added to the hosts file: remove "
                "those on the Hosts tab.\n\nYour administrator password may be asked.")
        if not app.messages.askyesno("Remove proxy setup", text, parent=self.window,
                                     confirm="Remove setup", danger=True):
            return
        app.routes_note = ""
        app._set_status("Removing the setup. Your administrator password may be asked...", "busy")
        self._background(app.routes_ctl.remove_setup, self._setup_removed)

    def _setup_removed(self, steps, error):
        app = self.app
        if error:
            app.routes_note = str(error)
            self._after("The setup could not be removed.", "error")
            return
        failed = [step for step in steps if not step.ok]
        if not failed:
            self._after("Proxy setup removed. Restart your browsers.", "success")
            return
        app.routes_note = "\n".join(f"{step.name}: {step.message or 'failed'}" for step in failed)
        if all(step.cancelled for step in failed):
            self._after("Administrator prompt cancelled. Nothing was removed.", "idle")
        else:
            self._after("The setup was not removed completely.", "error")
            app.messages.showerror("Remove not complete", app.routes_note, parent=app.root)
