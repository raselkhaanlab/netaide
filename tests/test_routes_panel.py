import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from netaide import app, browser_trust, ports, proxy_ca, proxy_service, system_ops
from netaide import routes_controller as rc


class FakeSystem:
    path = "/fake/hosts"

    def __init__(self, text):
        self.content = text
        self.error = None

    def read(self):
        return self.content

    def save(self, new_text, old_text):
        if self.error:
            raise self.error
        self.content = new_text

    def flush(self):
        pass


class FakeMessages:
    def __init__(self):
        self.shown = []
        self.titles = []
        self.answer = True

    def askyesno(self, title, text, **kwargs):
        self.titles.append(title)
        self.shown.append(text)
        return self.answer

    def showerror(self, title, text, **kwargs):
        self.titles.append(title)
        self.shown.append(text)

    showwarning = showerror

    def choose(self, title, text, **kwargs):
        return "keep"


class FakeService:
    https_port = 443

    def __init__(self, folder):
        self.layout = proxy_service.Layout(folder)
        self.is_running = False
        self.calls = []
        self.start_error = None

    def running(self):
        return self.is_running

    def start(self, routes):
        self.calls.append(("start", [r.host for r in routes]))
        if self.start_error:
            raise self.start_error
        self.is_running = True
        return 99

    def restart(self, routes):
        self.calls.append(("restart", [r.host for r in routes]))

    def stop(self):
        self.calls.append(("stop",))
        was = self.is_running
        self.is_running = False
        return was


class FakeAdmin:
    def __init__(self):
        self.calls = 0
        self.raises = None

    def install(self, certificate, fingerprint):
        self.calls += 1
        if self.raises:
            raise self.raises

    def remove(self, certificate, fingerprint):
        self.removals = getattr(self, "removals", 0) + 1
        if self.raises:
            raise self.raises


class FakeBrowser:
    def supported(self):
        return True

    def available(self):
        return True

    def status(self, certificate):
        return [(browser_trust.Store(Path("/p/abc.default"), "firefox"), self.trusted)]

    trusted = False

    def remove_all(self):
        self.trusted = False
        return [browser_trust.Result(browser_trust.Store(Path("/p/abc.default"), "firefox"), True)]

    def install(self, certificate):
        self.trusted = True
        return [browser_trust.Result(browser_trust.Store(Path("/p/abc.default"), "firefox"), True)]


class PanelTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.root.withdraw()
        self.addCleanup(self.destroy)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.service = FakeService(self.folder / "proxy")
        self.admin = FakeAdmin()
        self.browser = FakeBrowser()
        self.system_trusted = False
        caddy = self.folder / "caddy"
        caddy.write_bytes(self.elf())
        self.controller = rc.RoutesController(
            self.folder / "proxy", "linux", caddy=caddy, service=self.service,
            admin_trust=self.admin, browser=self.browser,
            trusted=lambda path, platform: self.system_trusted)
        self.system = FakeSystem("127.0.0.1 localhost\n")
        self.messages = FakeMessages()
        self.app = app.App(self.root, self.system, self.messages, routes=self.controller)
        self.opened = []
        self.app.open_address = self.opened.append

    def destroy(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    @staticmethod
    def elf():
        import platform
        import struct

        from netaide import executables
        arch = executables.PROCESSORS[platform.machine().lower()]
        head = bytearray(64)
        head[:6] = b"\x7fELF\x02\x01"
        struct.pack_into("<H", head, 18, {"amd64": 62, "arm64": 183}[arch])
        return bytes(head)

    def settle(self):
        deadline = time.time() + 5
        self.root.update()
        while (self.app.routes_busy or self.app.busy) and time.time() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.root.update()
        self.assertFalse(self.app.routes_busy or self.app.busy)

    def open_page(self):
        self.app.page.set("routes")
        self.settle()
        return self.app.routes_panel

    def rows(self, panel):
        return [tuple(panel.tree.set(i, c) for c in ("name", "port", "state"))
                for i in panel.tree.get_children()]

    def add(self, panel, host, port):
        panel.add()
        panel.dialog.host.set(host)
        panel.dialog.port.set(port)
        panel.dialog.save()
        self.settle()

    def pick(self, panel, host):
        item = next(i for i in panel.tree.get_children() if panel.tree.set(i, "name") == host)
        panel.tree.selection_set(item)
        self.root.update()

    def lines(self, panel):
        texts = []
        for row in panel.checklist.winfo_children():
            texts.append([child.cget("text") for child in row.winfo_children()])
        return texts


class TabTest(PanelTest):
    def test_the_tab_opens_empty_with_a_hint_and_only_add_is_available(self):
        panel = self.open_page()
        self.assertEqual(self.rows(panel), [])
        self.assertIn("No routes yet", panel.empty.cget("text"))
        self.assertTrue(panel.start_button.instate(["disabled"]))
        self.assertTrue(panel.buttons["add"].instate(["!disabled"]))
        for key in ("edit", "remove", "toggle", "open"):
            self.assertTrue(panel.buttons[key].instate(["disabled"]), key)
        self.assertEqual(panel.headline.get(), "The proxy is stopped.")
        self.assertIn("No certificate yet", self.lines(panel)[0][1])

    def test_the_shortcut_and_the_tab_reach_the_page(self):
        self.assertTrue(
            self.root.bind("<Control-Key-5>") or self.root.bind("<Command-Key-5>"))
        self.app.tabs["routes"].invoke()
        self.settle()
        self.assertEqual(self.app.page.get(), "routes")
        key = self.app.modifier
        self.assertIn(f"{key}1 to {key}5", [row[0] for row in self.shortcut_rows()])

    def shortcut_rows(self):
        with mock.patch.object(app.dialogs, "ShortcutsDialog") as dialog:
            self.app.show_shortcuts()
        return dialog.call_args.args[2]

    def test_a_missing_program_is_said_and_start_is_disabled(self):
        self.controller.caddy = None
        self.controller.add("a.localhost", 3000)
        panel = self.open_page()
        self.assertEqual(panel.headline.get(), rc.NO_PROGRAM)
        self.assertTrue(panel.start_button.instate(["disabled"]))
        self.assertTrue(panel.setup_button.instate(["!disabled"]))


class RouteEditingTest(PanelTest):
    def test_add_shows_the_route_saves_it_and_a_stopped_proxy_is_left_alone(self):
        panel = self.open_page()
        self.add(panel, "App.test", "3000")
        self.assertEqual(self.rows(self.app.routes_panel), [("app.test", "3000", "On")])
        self.assertEqual([(r.host, r.port) for r in self.controller.routes()],
                         [("app.test", 3000)])
        self.assertEqual(self.service.calls, [])
        self.assertEqual(self.app.status.get(), "Route saved.")
        self.assertTrue(self.app.routes_panel.start_button.instate(["!disabled"]))

    def test_a_bad_name_or_port_keeps_the_dialog_open_and_says_why(self):
        panel = self.open_page()
        for host, port, words in (("evil.example.com", "1", r"\.test or \.localhost"),
                                  ("a.test", "abc", "number"), ("b.test", "443", "itself")):
            with self.subTest(host=host):
                panel.add()
                panel.dialog.host.set(host)
                panel.dialog.port.set(port)
                panel.dialog.save()
                self.assertTrue(panel.dialog.window.winfo_exists())
                self.assertRegex(panel.dialog.error.get(), words)
                panel.dialog.close()
        self.assertEqual(self.controller.routes(), [])

    def test_a_name_that_has_a_route_is_refused(self):
        panel = self.open_page()
        self.add(panel, "a.test", "1")
        panel = self.app.routes_panel
        panel.add()
        panel.dialog.host.set("a.test")
        panel.dialog.port.set("2")
        panel.dialog.save()
        self.assertIn("already has a route", panel.dialog.error.get())
        panel.dialog.close()

    def test_edit_changes_the_port_and_the_name(self):
        panel = self.open_page()
        self.add(panel, "a.test", "1")
        panel = self.app.routes_panel
        self.pick(panel, "a.test")
        panel.edit()
        self.assertEqual((panel.dialog.host.get(), panel.dialog.port.get()), ("a.test", "1"))
        panel.dialog.host.set("b.localhost")
        panel.dialog.port.set("2")
        panel.dialog.save()
        self.settle()
        self.assertEqual(self.rows(self.app.routes_panel), [("b.localhost", "2", "On")])

    def test_remove_asks_first_and_mentions_the_hosts_line_for_test_names(self):
        panel = self.open_page()
        self.add(panel, "a.test", "1")
        panel = self.app.routes_panel
        self.pick(panel, "a.test")
        self.messages.answer = False
        panel.remove()
        self.assertEqual(len(self.controller.routes()), 1)
        self.assertIn("line in the hosts file stays", self.messages.shown[-1])
        self.messages.answer = True
        panel.remove()
        self.settle()
        self.assertEqual(self.controller.routes(), [])
        self.assertEqual(self.rows(self.app.routes_panel), [])

    def test_a_localhost_route_does_not_mention_the_hosts_file(self):
        panel = self.open_page()
        self.add(panel, "a.localhost", "1")
        panel = self.app.routes_panel
        self.pick(panel, "a.localhost")
        panel.remove()
        self.assertNotIn("hosts file", self.messages.shown[-1])

    def test_turning_a_route_off_and_on_changes_the_row_and_the_button(self):
        panel = self.open_page()
        self.add(panel, "a.test", "1")
        panel = self.app.routes_panel
        self.pick(panel, "a.test")
        self.assertEqual(panel.buttons["toggle"].cget("text"), "Turn off")
        panel.toggle()
        self.settle()
        panel = self.app.routes_panel
        self.assertEqual(self.rows(panel), [("a.test", "1", "Off")])
        self.assertEqual(panel.buttons["toggle"].cget("text"), "Turn on")
        self.assertTrue(panel.start_button.instate(["disabled"]))
        panel.toggle()
        self.settle()
        self.assertEqual(self.rows(self.app.routes_panel), [("a.test", "1", "On")])

    def test_a_running_proxy_restarts_on_a_change(self):
        panel = self.open_page()
        self.add(panel, "a.test", "1")
        self.service.is_running = True
        self.add(self.app.routes_panel, "b.test", "2")
        self.assertEqual(self.service.calls, [("restart", ["a.test", "b.test"])])
        self.assertEqual(self.app.status.get(), "Routes updated and the proxy restarted.")

    def test_the_selection_and_rows_survive_a_new_text_size(self):
        panel = self.open_page()
        self.add(panel, "a.test", "1")
        self.add(self.app.routes_panel, "b.test", "2")
        self.pick(self.app.routes_panel, "b.test")
        self.app.set_appearance(zoom=115)
        self.settle()
        panel = self.app.routes_panel
        self.assertEqual([row[0] for row in self.rows(panel)], ["a.test", "b.test"])
        self.assertEqual(panel._current().host, "b.test")


class StartStopTest(PanelTest):
    def prepare(self, host="app.test"):
        panel = self.open_page()
        self.add(panel, host, "3000")
        return self.app.routes_panel

    def test_start_asks_to_add_names_then_writes_them_once_and_starts(self):
        panel = self.prepare()
        panel.start()
        self.settle()
        self.assertIn("app.test", self.messages.shown[-1])
        self.assertEqual(self.messages.titles[-1], "Add names to the hosts file")
        self.assertEqual(self.system.content,
                         "127.0.0.1 localhost\n127.0.0.1\tapp.test\n::1\tapp.test\n")
        self.assertEqual(self.service.calls, [("start", ["app.test"])])
        panel = self.app.routes_panel
        self.assertEqual(panel.start_button.cget("text"), "Stop proxy")
        self.assertEqual(self.rows(panel), [("app.test", "3000", "Serving")])
        self.assertEqual(panel.headline.get(), "The proxy is running.")
        self.assertEqual(self.app.status.get(), "The proxy is running.")

    def test_saying_no_still_starts_the_proxy_and_leaves_the_hosts_file_alone(self):
        panel = self.prepare()
        self.messages.answer = False
        panel.start()
        self.settle()
        self.assertEqual(self.system.content, "127.0.0.1 localhost\n")
        self.assertEqual(self.service.calls, [("start", ["app.test"])])

    def test_names_that_are_already_there_are_not_asked_about(self):
        self.system.content = "127.0.0.1 localhost\n127.0.0.1 app.test\n::1 app.test\n"
        self.app.reload()
        panel = self.prepare()
        panel.start()
        self.settle()
        self.assertNotIn("Add names to the hosts file", self.messages.titles)
        self.assertEqual(self.service.calls, [("start", ["app.test"])])

    def test_a_localhost_route_never_touches_the_hosts_file(self):
        panel = self.prepare("app.localhost")
        panel.start()
        self.settle()
        self.assertEqual(self.system.content, "127.0.0.1 localhost\n")
        self.assertEqual(self.messages.titles, [])

    def test_a_cancelled_hosts_prompt_does_not_start_the_proxy(self):
        panel = self.prepare()
        self.system.error = system_ops.Cancelled("cancelled")
        panel.start()
        self.settle()
        self.assertEqual(self.service.calls, [])
        self.assertIn("cancelled", self.app.status.get().lower())

    def test_a_busy_port_names_the_program_and_points_to_the_ports_tab(self):
        panel = self.prepare("app.localhost")
        self.service.start_error = proxy_service.PortsBusy(
            [ports.Listener(443, "0.0.0.0", 4242, "nginx", "root")])
        panel.start()
        self.settle()
        text = self.messages.shown[-1]
        self.assertIn("Port 443: nginx (PID 4242, user root)", text)
        self.assertIn("Stop it on the Ports tab", text)
        self.assertEqual(self.messages.titles[-1], "Proxy not started")
        self.assertEqual(self.app.status.get(), "The proxy did not start.")
        panel = self.app.routes_panel
        self.assertIn("nginx", self.app.routes_note)
        self.assertEqual(panel.start_button.cget("text"), "Start proxy")

    def test_any_other_start_error_is_shown(self):
        panel = self.prepare("app.localhost")
        self.service.start_error = proxy_service.ProxyServiceError("Caddy said no")
        panel.start()
        self.settle()
        self.assertEqual(self.messages.shown[-1], "Caddy said no")
        self.assertEqual(self.app.status.get(), "The proxy did not start.")

    def test_stop_ends_the_proxy(self):
        panel = self.prepare("app.localhost")
        panel.start()
        self.settle()
        self.app.routes_panel.toggle_proxy()
        self.settle()
        self.assertEqual(self.service.calls[-1], ("stop",))
        self.assertEqual(self.app.status.get(), "The proxy is stopped.")
        self.assertEqual(self.app.routes_panel.start_button.cget("text"), "Start proxy")

    def test_open_in_browser_is_only_for_a_route_that_is_being_served(self):
        panel = self.prepare("app.localhost")
        self.pick(panel, "app.localhost")
        self.assertTrue(panel.buttons["open"].instate(["disabled"]))
        panel.start()
        self.settle()
        panel = self.app.routes_panel
        self.pick(panel, "app.localhost")
        self.assertTrue(panel.buttons["open"].instate(["!disabled"]))
        panel.open()
        self.assertEqual(self.opened, ["https://app.localhost/"])

    def test_another_https_port_is_part_of_the_address(self):
        self.service.https_port = 8443
        self.assertEqual(self.controller.url("a.test"), "https://a.test:8443/")

    def test_closing_the_window_stops_the_proxy(self):
        self.service.is_running = True
        self.root.destroy()
        self.assertEqual(self.service.calls, [("stop",)])

    def test_a_failing_stop_on_close_does_not_stop_the_window_closing(self):
        with mock.patch.object(self.service, "stop", side_effect=OSError("x")):
            self.app._stop_proxy(SimpleNamespace(widget=self.root))


class RemoveSetupTest(PanelTest):
    def test_the_button_asks_first_and_says_what_stays(self):
        panel = self.open_page()
        self.controller.set_up()
        self.messages.answer = False
        panel.remove_setup()
        self.settle()
        self.assertEqual(self.messages.titles[-1], "Remove proxy setup")
        for kept in ("Your routes stay", "hosts file", "administrator password"):
            self.assertIn(kept, self.messages.shown[-1])
        self.assertEqual(getattr(self.admin, "removals", 0), 0)
        self.assertTrue(proxy_ca.key_path(self.service.layout.ca).exists())

    def test_confirming_removes_the_setup_and_the_checklist_goes_back_to_not_done(self):
        panel = self.open_page()
        self.controller.set_up()
        self.controller.add("a.test", 1)
        panel.remove_setup()
        self.settle()
        self.assertEqual(self.admin.removals, 1)
        self.assertEqual(self.app.status.get(), "Proxy setup removed. Restart your browsers.")
        self.assertFalse(proxy_ca.key_path(self.service.layout.ca).exists())
        self.assertEqual([r.host for r in self.controller.routes()], ["a.test"])
        self.assertEqual(self.app.routes_status.certificate, "missing")

    def test_a_cancelled_password_keeps_everything_and_is_not_an_error(self):
        panel = self.open_page()
        self.controller.set_up()
        self.admin.raises = system_ops.Cancelled("Administrator prompt was cancelled.")
        panel.remove_setup()
        self.settle()
        self.assertEqual(self.app.status.get(),
                         "Administrator prompt cancelled. Nothing was removed.")
        self.assertEqual(self.messages.titles[-1], "Remove proxy setup")
        self.assertTrue(proxy_ca.key_path(self.service.layout.ca).exists())

    def test_a_failure_is_shown_with_its_reason(self):
        panel = self.open_page()
        self.controller.set_up()
        self.admin.raises = system_ops.SystemOpError("no tool to update")
        panel.remove_setup()
        self.settle()
        self.assertEqual(self.messages.titles[-1], "Remove not complete")
        self.assertIn("System trust: no tool to update", self.messages.shown[-1])

    def test_the_button_waits_while_something_else_is_running(self):
        panel = self.open_page()
        self.app.routes_busy = True
        panel._update_buttons()
        self.assertTrue(panel.buttons["teardown"].instate(["disabled"]))
        self.app.routes_busy = False
        panel._update_buttons()
        self.assertTrue(panel.buttons["teardown"].instate(["!disabled"]))


class SetUpTest(PanelTest):
    def test_set_up_does_every_step_and_the_checklist_turns_green(self):
        panel = self.open_page()
        panel.set_up()
        self.settle()
        self.assertEqual(self.admin.calls, 1)
        self.assertEqual(self.app.status.get(), "Set up. Close and reopen your browsers to use it.")
        self.system_trusted = True
        self.app.routes_panel.refresh()
        self.settle()
        marks = [(row[0], row[1]) for row in self.lines(self.app.routes_panel)]
        self.assertEqual([mark for mark, _text in marks], ["✓", "✓", "✓"])
        self.assertIn("Trusted in Chrome and Firefox.", [text for _mark, text in marks])

    def test_a_cancelled_password_is_not_an_error_and_the_browsers_are_still_done(self):
        self.admin.raises = system_ops.Cancelled("Administrator prompt was cancelled.")
        panel = self.open_page()
        panel.set_up()
        self.settle()
        self.assertTrue(self.browser.trusted)
        self.assertEqual(self.app.status.get(),
                         "Administrator prompt cancelled. The rest was set up.")
        self.assertEqual(self.messages.titles, [])
        self.assertIn("System trust", self.app.routes_note)

    def test_a_failed_step_is_shown_with_its_reason(self):
        self.admin.raises = system_ops.SystemOpError("no tool to update")
        panel = self.open_page()
        panel.set_up()
        self.settle()
        self.assertEqual(self.messages.titles[-1], "Set up not complete")
        self.assertIn("System trust: no tool to update", self.messages.shown[-1])
        self.assertEqual(self.app.status.get(), "The setup was not complete.")

    def test_untrusted_stores_and_hosts_gaps_are_listed(self):
        self.controller.set_up()
        self.browser.trusted = False
        self.controller.add("a.test", 1)
        self.controller.add("b.test", 2)
        self.system.content = "10.0.0.5 b.test\n"
        self.app.reload()
        panel = self.open_page()
        texts = [row[1] for row in self.lines(panel)]
        self.assertIn("Not trusted by this computer yet. Choose Set up.", texts)
        self.assertIn("Not trusted in Firefox (abc.default). Choose Set up.", texts)
        self.assertTrue(any("Points somewhere else in the hosts file: b.test" in t
                            for t in texts))

    def test_a_missing_hosts_name_says_it_is_added_on_start(self):
        self.controller.set_up()
        self.controller.add("a.test", 1)
        panel = self.open_page()
        self.assertTrue(any("Not in the hosts file yet: a.test" in row[1]
                            for row in self.lines(panel)))

    def test_reload_shortcut_reads_the_setup_again(self):
        self.open_page()
        self.controller.add("late.test", 1)
        self.app.reload_current()
        self.settle()
        self.assertEqual([row[0] for row in self.rows(self.app.routes_panel)], ["late.test"])
