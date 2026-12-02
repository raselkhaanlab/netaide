import sys
import threading
import time
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from netaide import about, app, dnsinfo, dropdown, ports, probe, profiles, resolver, system_ops


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


class FakeSystem:
    path = "/fake/hosts"

    def __init__(self, text):
        self.content = text
        self.error = None
        self.flushes = 0

    def read(self):
        return self.content

    def save(self, new_text, old_text):
        if self.error and not isinstance(self.error, system_ops.FlushFailed):
            raise self.error
        self.content = new_text
        if self.error:
            raise self.error

    def flush(self):
        if self.error:
            raise self.error
        self.flushes += 1


class FakeMessages:
    def __init__(self):
        self.shown = []
        self.answer = True
        self.choice = "keep"

    def askyesno(self, title, text, **kwargs):
        self.shown.append(text)
        return self.answer

    def choose(self, title, text, **kwargs):
        self.shown.append(text)
        return self.choice

    def showerror(self, title, text, **kwargs):
        self.shown.append(text)

    showwarning = showerror


class FakePorts:
    def __init__(self):
        self.found = [
            ports.Listener(3000, "127.0.0.1", 41, "node", "me", "node server.js", "/srv/web",
                           1.0, True),
            ports.Listener(3001, "127.0.0.1", 41, "node", "me", "node server.js", "/srv/web",
                           1.0, True),
            ports.Listener(5432, "127.0.0.1", None),
            ports.Listener(8080, "0.0.0.0, ::", 77, "java", "me", "java -jar api.jar",
                           "/srv/api", 2.0, True),
        ]
        self.busy_ports = set()
        self.stops, self.results, self.error, self.respawn = [], [], None, False
        self.list_error = None

    def listeners(self):
        if self.list_error:
            raise self.list_error
        return list(self.found)

    def in_use(self, port):
        return port in self.busy_ports

    def refusal(self, listener, admin=False):
        if listener.pid is None:
            return "Administrator rights are needed."
        if self.remedy(listener):
            return "Not from here."
        return "" if admin or listener.mine else "Administrator rights are needed."

    def remedy(self, listener, admin=False):
        if listener.name == "docker-proxy":
            return "Stop the container instead.", "docker ps --filter publish=3306"
        return None

    def warning(self, listener):
        return ""

    def stop(self, listener, force=False):
        self.stops.append((listener.pid, force))
        if self.error:
            raise self.error
        result = self.results.pop(0) if self.results else ports.STOPPED
        if result == ports.STOPPED and not self.respawn:
            self.found = [f for f in self.found if f.pid != listener.pid]
        return result


class FakeAdmin:
    def __init__(self):
        self.found = [
            ports.Listener(3306, "0.0.0.0", 90, "docker-proxy", "root", "docker-proxy", "", 3.0),
            ports.Listener(5432, "127.0.0.1", 91, "postgres", "postgres", "postgres -D data",
                           "/var/lib", 4.0),
        ]
        self.calls, self.results, self.error = [], [], None

    def listeners(self):
        self.calls.append("list")
        if self.error:
            raise self.error
        return list(self.found)

    def stop(self, listener, force=False, settle=0):
        self.calls.append(("stop", listener.pid, force))
        if self.error:
            raise self.error
        result = self.results.pop(0) if self.results else ports.STOPPED
        if result == ports.STOPPED:
            self.found = [f for f in self.found if f.pid != listener.pid]
        return result, list(self.found)


class AppTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.system = FakeSystem("127.0.0.1 localhost\n10.0.0.5 api.test\n")
        self.messages = FakeMessages()
        self.app = app.App(self.root, self.system, self.messages)
        self.app.dns_origin = lambda host, timeout: ("wlan0", "from network")
        self.app.dns_servers = lambda host, interface, timeout: dnsinfo.Servers(
            ["192.0.2.53", "2001:db8::53"], interface)
        self.app.dns_name = lambda address, timeout: "dns.example.test"

    def wait(self):
        deadline = time.time() + 5
        while self.app.busy and time.time() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertFalse(self.app.busy)

    def load(self, text):
        self.system.content = text
        self.app.reload()

    def submit(self, ipv4="", ipv6="", host="", originals=()):
        saved = self.app.submit(ipv4, ipv6, host, originals)
        self.wait()
        return saved

    def originals(self, index):
        return self.app.document.related(self.app.document.entries()[index])

    def select(self, host):
        for item in self.app.tree.get_children():
            if self.app.tree.set(item, "host") == host:
                self.app.tree.selection_add(item)
        self.app._selection_changed()

    def log(self):
        return [(r.action, r.ip, r.host) for r in self.app.history.suggest_hosts("")]

    def test_lists_and_searches(self):
        self.assertEqual(
            self.app.rows(), [("127.0.0.1", "localhost"), ("10.0.0.5", "api.test")]
        )
        self.app.query.set("0.0.5")
        self.assertEqual(self.app.rows(), [("10.0.0.5", "api.test")])
        self.app.query.set("LOCAL")
        self.assertEqual(self.app.rows(), [("127.0.0.1", "localhost")])

    def test_type_and_status_columns(self):
        self.load("1.1.1.1 a\n:: ads\n")
        cells = [
            (self.app.tree.set(i, "type"), self.app.tree.set(i, "status"))
            for i in self.app.tree.get_children()
        ]
        self.assertEqual(
            cells, [("IPv4", "\u2713  Active"), ("IPv6", "\u2298  Blocked")])

    def test_filters(self):
        self.load("1.1.1.1 a\n::2 b\n0.0.0.0 ads\n:: ads\n")
        self.app.family_filter.set("6")
        self.assertEqual(self.app.rows(), [("::2", "b"), ("::", "ads")])
        self.app.status_filter.set("blocked")
        self.assertEqual(self.app.rows(), [("::", "ads")])
        self.assertEqual(self.app.summary.get(), "1 of 4 entries")
        self.app.family_filter.set("all")
        self.app.status_filter.set("active")
        self.assertEqual(len(self.app.rows()), 2)

    def test_filter_choices_show_counts(self):
        self.load("1.1.1.1 a\n::2 b\n0.0.0.0 ads\n:: ads\n")
        labels = {key: chip.cget("text") for key, chip in self.app.chips.items()}
        self.assertEqual(
            labels, {"all": "All  4", "blocked": "Blocked  2", "active": "Not blocked  2"})
        self.app.family_select.open()
        self.assertEqual(
            self.app.family_select.dropdown.rows,
            [("IPv4 and IPv6", "4"), ("IPv4 only", "2"), ("IPv6 only", "2")])

    def test_family_dropdown_filters_and_shows_choice(self):
        select = self.app.family_select
        select.open()
        self.assertEqual(select.dropdown.highlighted, 0)
        select.move(1)
        select.move(1)
        self.assertEqual(select.accept(), "break")
        self.assertFalse(select.dropdown.is_open())
        self.assertEqual(self.app.family_filter.get(), "6")
        self.assertIn("IPv6 only", select.button.cget("text"))
        self.assertEqual(self.app.rows(), [])

    def many(self, count=40):
        self.app.history.record(
            [("add", f"10.0.0.{i}", f"host{i}.example.test") for i in range(count)])

    def geometry(self, dialog, field):
        self.root.update()
        panel, window = field.dropdown.panel, dialog.window
        top = panel.winfo_rooty() - window.winfo_rooty()
        return top, panel.winfo_height(), panel.winfo_width(), window.winfo_height()

    def test_long_dropdown_floats_without_growing_the_window(self):
        self.many()
        dialog = self.app.add_dialog()
        for field in (dialog.ipv4_field, dialog.host_field):
            with self.subTest(field=field):
                self.root.update()
                before = dialog.window.winfo_width(), dialog.window.winfo_height()
                field.open("")
                top, height, width, window_height = self.geometry(dialog, field)
                self.assertEqual(
                    (dialog.window.winfo_width(), dialog.window.winfo_height()), before)
                self.assertGreaterEqual(top, 0)
                self.assertLessEqual(top + height, window_height)
                self.assertEqual(width, field.entry.winfo_width())
                self.assertLessEqual(
                    height, field.dropdown.MAX_ROWS * field.dropdown.row_height + 12)
                self.assertTrue(field.dropdown.scrollable())
                field.close()
        dialog.close()

    def test_dropdown_opens_below_its_field_with_all_rows(self):
        self.many()
        for opener in (self.app.add_dialog, self.app.block_dialog):
            dialog = opener()
            # Windows reports a new window's height only after it has handled its events.
            self.root.update()
            field = dialog.host_field
            field.open("")
            top, height, _, _ = self.geometry(dialog, field)
            entry_bottom = (field.entry.winfo_rooty() - dialog.window.winfo_rooty()
                            + field.entry.winfo_height())
            self.assertGreater(top, entry_bottom)
            self.assertGreaterEqual(height, field.dropdown.MAX_ROWS * field.dropdown.row_height)
            dialog.close()

    def test_filter_dropdown_lines_up_with_its_button(self):
        self.root.deiconify()
        self.root.update()
        select = self.app.family_select
        select.open()
        self.root.update()
        panel, button = select.dropdown.panel, select.button
        self.assertEqual(
            panel.winfo_rootx() + panel.winfo_width(),
            button.winfo_rootx() + button.winfo_width())

    def test_dialog_keeps_room_for_the_whole_list_below_the_last_field(self):
        self.many()
        # A longer list stands in for a system whose smaller controls leave less spare height.
        with mock.patch.object(dropdown.DropdownList, "MAX_ROWS", 8):
            for opener in (self.app.add_dialog, self.app.block_dialog):
                dialog = opener()
                self.root.update()
                field = dialog.host_field
                field.open("")
                top, height, _, _ = self.geometry(dialog, field)
                self.assertGreater(
                    top, field.entry.winfo_rooty() - dialog.window.winfo_rooty())
                self.assertGreaterEqual(height, 8 * field.dropdown.row_height)
                dialog.close()

    def test_dropdown_text_is_as_large_as_the_rest_at_any_display_density(self):
        # Windows keeps the scaling for windows made later, so it has to be put back.
        original = self.root.tk.call("tk", "scaling")
        self.addCleanup(self.root.tk.call, "tk", "scaling", original)
        for density in (96, 102, 110, 144):
            with self.subTest(density=density):
                self.root.tk.call("tk", "scaling", density / 72)
                self.app.set_appearance(zoom=115)
                self.app.set_appearance(zoom=100)
                dropdown = self.app.family_select.dropdown
                text = "IPv4 and IPv6 service.example.test"
                for font, spec in ((dropdown.font, self.app.theme.body),
                                   (dropdown.detail_font, self.app.theme.small)):
                    expected = int(self.root.tk.call("font", "measure", spec, text))
                    self.assertEqual(font.measure(text), expected)

    def test_short_list_is_only_as_tall_as_its_rows(self):
        self.many(2)
        dialog = self.app.add_dialog()
        dialog.host_field.open("")
        _, height, _, _ = self.geometry(dialog, dialog.host_field)
        self.assertLess(height, 3 * dialog.host_field.dropdown.row_height)
        self.assertFalse(dialog.host_field.dropdown.scrollable())
        dialog.close()

    def test_keyboard_scrolls_highlight_into_view(self):
        self.many()
        dialog = self.app.add_dialog()
        field = dialog.host_field
        field.open("")
        self.root.update()
        field.move(-1)
        self.root.update()
        self.assertEqual(field.dropdown.highlighted, 39)
        self.assertGreater(field.dropdown.canvas.yview()[0], 0.5)
        dialog.close()

    def test_mouse_wheel_scrolls_the_list(self):
        self.many()
        dialog = self.app.add_dialog()
        field = dialog.host_field
        field.open("")
        self.root.update()
        field.dropdown.canvas.event_generate("<Button-5>", x=5, y=5)
        self.root.update()
        self.assertGreater(field.dropdown.canvas.yview()[0], 0)
        dialog.close()

    def test_clicking_elsewhere_closes_dropdown(self):
        self.many(3)
        dialog = self.app.add_dialog()
        dialog.host_field.open("")
        self.root.update()
        dialog.body.event_generate("<Button-1>", x=2, y=2)
        self.root.update()
        self.assertFalse(dialog.host_field.is_open())
        dialog.close()

    def test_only_one_dropdown_is_open(self):
        self.many(3)
        dialog = self.app.add_dialog()
        dialog.ipv4_field.open("")
        dialog.host_field.toggle()
        self.assertFalse(dialog.ipv4_field.is_open())
        self.assertTrue(dialog.host_field.is_open())
        dialog.close()

    def test_appearance_controls_live_only_in_settings(self):
        def texts(widget):
            for child in widget.winfo_children():
                if "text" in child.keys():
                    yield str(child.cget("text"))
                yield from texts(child)

        main = " ".join(texts(self.root))
        self.assertNotIn("High contrast", main)
        self.assertNotIn("A+", main)
        dialog = self.app.open_settings()
        inside = " ".join(texts(dialog.window))
        for expected in ("System", "Light", "Dark", "High contrast", "A+", "Text 100%",
                         "Keyboard shortcuts"):
            self.assertIn(expected, inside)
        dialog.close()

    @unittest.skipIf(sys.platform == "darwin", "Tk update() never returns here on macOS CI")
    def test_open_dropdown_survives_a_rebuild(self):
        self.app.family_select.open()
        self.app.set_appearance(theme="dark")
        errors = []
        self.root.report_callback_exception = lambda *details: errors.append(details)
        self.root.update()
        self.app.search_field.event_generate("<Button-1>", x=2, y=2)
        self.root.update()
        self.assertEqual(errors, [])
        self.assertFalse(self.app.family_select.dropdown.is_open())

    def test_settings_window_is_ninety_percent_of_the_main_window(self):
        for zoom in (100, 130):
            with self.subTest(zoom=zoom):
                self.app.set_appearance(zoom=zoom) if zoom != 100 else None
                dialog = self.app.open_settings()
                self.root.update()
                width, height = self.app.initial_size
                share = round(width * 0.9), round(height * 0.9)
                # Content wins over the share, for large fonts or a small screen.
                needed = dialog.window.winfo_reqwidth(), dialog.window.winfo_reqheight()
                self.assertEqual(
                    (dialog.window.winfo_width(), dialog.window.winfo_height()),
                    tuple(map(max, share, needed)))
                dialog.close()

    def test_dialog_opens_without_waiting_for_a_visibility_event(self):
        with mock.patch.object(
                tk.Toplevel, "wait_visibility", side_effect=AssertionError("can block")):
            dialog = self.app.add_dialog()
        deadline = time.time() + 5
        while dialog.window.grab_current() is not dialog.window and time.time() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(dialog.window.winfo_viewable())
        self.assertIs(dialog.window.grab_current(), dialog.window)
        dialog.close()

    def test_dialog_never_blocks_if_the_window_is_not_reported_visible(self):
        with mock.patch.object(tk.Toplevel, "winfo_viewable", return_value=0), \
                mock.patch.object(tk.Toplevel, "wait_visibility",
                                  side_effect=AssertionError("can block")), \
                mock.patch.object(tk.Toplevel, "grab_set",
                                  side_effect=tk.TclError("grab failed")):
            started = time.monotonic()
            dialog = self.app.add_dialog()
        self.assertLess(time.monotonic() - started, 5)
        self.assertTrue(dialog.window.winfo_exists())
        dialog.close()

    def test_settings_window_opens_once(self):
        first = self.app.open_settings()
        self.assertIs(self.app.open_settings(), first)
        first.close()
        self.assertIsNot(self.app.open_settings(), first)

    def test_settings_stays_open_while_appearance_changes(self):
        self.app.open_settings()
        self.app.set_appearance(theme="dark")
        self.app.zoom(1)
        dialog = self.app.settings_dialog
        self.assertTrue(dialog.window.winfo_exists())
        self.assertEqual((self.app.theme.name, self.app.settings.zoom), ("dark", 115))
        dialog.close()
        self.app.set_appearance(theme="light")
        self.assertIsNone(self.app.settings_dialog)

    def test_system_change_applies_behind_open_settings(self):
        self.with_system("light")
        self.app.open_settings()
        self.follow("dark")
        self.assertEqual(self.app.theme.name, "dark")
        self.assertTrue(self.app.settings_dialog.window.winfo_exists())

    def test_system_change_waits_for_shortcuts_over_settings(self):
        self.with_system("light")
        self.app.open_settings()
        shortcuts = self.app.show_shortcuts()
        self.follow("dark")
        self.assertEqual(self.app.theme.name, "light")
        shortcuts.close()
        self.follow("dark")
        self.assertEqual(self.app.theme.name, "dark")

    def test_theme_change_keeps_search_filter_selection_and_status(self):
        self.app.query.set("api")
        self.app.status_filter.set("active")
        self.select("api.test")
        self.app.flush()
        self.wait()
        self.app.set_appearance(theme="dark")
        self.assertEqual(self.app.theme.name, "dark")
        self.assertEqual(self.app.rows(), [("10.0.0.5", "api.test")])
        self.assertEqual(len(self.app.tree.selection()), 1)
        self.assertIn("flushed", self.app.status.get())
        self.assertEqual(self.app.settings.theme, "dark")

    def test_every_theme_and_zoom_can_be_revisited(self):
        for name in ("dark", "contrast", "light", "dark"):
            for zoom in (150, 100):
                self.app.set_appearance(theme=name, zoom=zoom)
                self.assertEqual(len(self.app.rows()), 2)
        dialog = self.app.add_dialog()
        dialog.close()

    def settle(self):
        deadline = time.time() + 5
        while self.app.checking and time.time() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertFalse(self.app.checking)

    def follow(self, mode):
        self.settle()
        self.system_mode = mode
        self.app.check_system()
        self.settle()

    def with_system(self, mode):
        self.system_mode = mode
        self.app.detect = lambda: self.system_mode
        self.app.set_appearance(theme="dark")
        self.app.set_appearance(theme="system")

    def test_system_is_the_default_and_matches_the_desktop(self):
        for child in self.root.winfo_children():
            child.destroy()
        self.app = app.App(self.root, self.system, self.messages, detect=lambda: "dark")
        self.assertEqual((self.app.settings.theme, self.app.theme.name), ("system", "dark"))
        self.assertEqual(self.app.theme_choice.get(), "system")

    def test_system_choice_stays_in_sync(self):
        self.with_system("light")
        self.assertEqual(self.app.theme.name, "light")
        self.app.query.set("api")
        self.follow("dark")
        self.assertEqual(self.app.theme.name, "dark")
        self.assertEqual(self.app.settings.theme, "system")
        self.assertEqual(self.app.rows(), [("10.0.0.5", "api.test")])
        self.follow("light")
        self.assertEqual(self.app.theme.name, "light")

    def test_own_choice_overrides_the_system(self):
        self.with_system("light")
        self.app.set_appearance(theme="contrast")
        self.follow("dark")
        self.assertEqual(self.app.theme.name, "contrast")
        self.app.set_appearance(theme="system")
        self.assertEqual(self.app.theme.name, "dark")

    def test_zoom_keeps_following_the_system(self):
        self.with_system("dark")
        self.app.zoom(1)
        self.assertEqual((self.app.settings.theme, self.app.theme.name), ("system", "dark"))

    def test_failed_detection_keeps_the_current_look(self):
        self.with_system("dark")
        self.follow(None)
        self.assertEqual(self.app.theme.name, "dark")

    def test_system_change_waits_until_dialog_closes(self):
        self.with_system("light")
        dialog = self.app.add_dialog()
        dialog.host.set("typed.test")
        self.follow("dark")
        self.assertTrue(dialog.window.winfo_exists())
        self.assertEqual(self.app.theme.name, "light")
        dialog.close()
        self.follow("dark")
        self.assertEqual(self.app.theme.name, "dark")

    def shown_settings(self):
        dialog = self.app.open_settings()
        self.root.update()
        dialog.window.geometry("+200+150")
        deadline = time.time() + 1
        while time.time() < deadline:
            self.root.update()
            time.sleep(0.02)
        return dialog, (dialog.window.winfo_rootx(), dialog.window.winfo_rooty())

    def test_settings_window_never_moves_or_reopens(self):
        dialog, position = self.shown_settings()
        window = dialog.window
        for change in ({"theme": "dark"}, {"theme": "light"}, {"zoom": 115}, {"zoom": 100},
                       {"theme": "contrast"}):
            with self.subTest(change=change):
                self.app.set_appearance(**change)
                self.root.update()
                self.assertIs(self.app.settings_dialog.window, window)
                self.assertEqual((window.winfo_rootx(), window.winfo_rooty()), position)

    def test_theme_change_recolours_without_rebuilding(self):
        self.app.set_appearance(theme="light")
        tree, search, footer = self.app.tree, self.app.search_field, self.app.footer
        settings = self.app.open_settings()
        body = settings.body
        self.app.set_appearance(theme="dark")
        self.assertIs(self.app.tree, tree)
        self.assertIs(self.app.search_field, search)
        self.assertIs(self.app.footer, footer)
        self.assertIs(settings.body, body)
        dark = app.palette.PALETTES["dark"]
        self.assertEqual(str(tree.tag_configure("plain", "background")), dark["surface"])
        self.assertEqual(str(settings.window.cget("background")), dark["surface"])
        self.assertEqual(str(self.root.cget("background")), dark["background"])
        self.assertEqual(str(self.app.family_select.dropdown.canvas.cget("background")),
                         dark["surface"])
        self.assertEqual({str(d.cget("background")) for d in self.app.dividers},
                         {dark["border"]})
        settings.close()

    def test_zoom_replaces_content_and_leaves_one_main_view(self):
        old = self.app.view
        self.app.set_appearance(zoom=130)
        self.assertIsNot(self.app.view, old)
        self.assertFalse(old.winfo_exists())
        children = self.root.winfo_children()
        self.assertEqual([w for w in children if isinstance(w, ttk.Frame)], [self.app.view])
        panels = [w for w in children if type(w) is tk.Frame]
        lookup, address = self.app.lookup, self.app.address
        current = (self.app.family_select, lookup.field, lookup.timeout_select, lookup.port_field,
                   lookup.ip_field, address.timeout_select, address.port_field, address.ip_field)
        self.assertCountEqual(panels, [control.dropdown.panel for control in current])

    def test_settings_keeps_keyboard_focus_on_the_pressed_control(self):
        dialog, _ = self.shown_settings()
        dialog.controls["bigger"].focus_force()
        self.root.update()
        self.app.zoom(1)
        self.root.update()
        self.assertIs(dialog.window.focus_get(), dialog.controls["bigger"])
        self.assertIn("Text 115%", dialog.size_label.cget("text"))

    def test_settings_shows_the_current_system_mode(self):
        self.with_system("light")
        dialog = self.app.open_settings()
        self.follow("dark")
        self.assertIn("Dark", dialog.controls["system"].cget("text"))

    def test_text_zoom_steps_and_stops_at_limits(self):
        start = self.app.theme.body[1]
        for _ in range(10):
            self.app.zoom(1)
        self.assertEqual(self.app.settings.zoom, 150)
        self.assertGreater(self.app.theme.body[1], start)
        for _ in range(10):
            self.app.zoom(-1)
        self.assertEqual(self.app.settings.zoom, 100)

    def test_keyboard_shortcuts_are_bound(self):
        aqua = self.root.tk.call("tk", "windowingsystem") == "aqua"
        modifier = "Command" if aqua else "Control"
        for key in ("f", "n", "b", "comma", "minus", "equal", "Key-0"):
            with self.subTest(key=key):
                self.assertTrue(self.root.bind(f"<{modifier}-{key}>"))
        self.assertTrue(self.root.bind("<F5>"))
        self.assertTrue(self.root.bind("<F1>"))

    def test_enter_on_dialog_cancel_does_not_save(self):
        dialog = self.app.add_dialog()
        dialog.ipv4.set("1.2.3.4")
        dialog.host.set("a.test")
        self.root.update()
        dialog.cancel_button.focus_force()
        self.root.update()
        dialog.cancel_button.event_generate("<Return>")
        self.root.update()
        self.assertFalse(dialog.window.winfo_exists())
        self.wait()
        self.assertEqual(len(self.app.rows()), 2)

    def test_tabbing_into_table_focuses_first_row(self):
        self.app._table_focused(True)
        self.assertEqual(self.app.tree.focus(), self.app.tree.get_children()[0])

    def test_filtered_empty_state(self):
        self.app.status_filter.set("blocked")
        self.assertIn("filters", self.app.empty_message())

    def test_add_both_families(self):
        self.assertTrue(self.submit("1.2.3.4", "::7", "new.test"))
        self.assertIn(("1.2.3.4", "new.test"), self.app.rows())
        self.assertIn(("::7", "new.test"), self.app.rows())
        self.assertEqual(len(self.log()), 2)

    def test_invalid_input_is_reported_and_not_saved(self):
        before = self.system.content
        self.assertFalse(self.submit("", "", "new.test"))
        self.assertEqual(self.system.content, before)
        self.assertIn("IPv4 or an IPv6", self.messages.shown[-1])

    def test_exact_duplicate_says_already_exists(self):
        self.assertFalse(self.submit("10.0.0.5", "", "API.test"))
        self.assertIn("already exists", self.messages.shown[-1])

    def test_existing_host_override_declined(self):
        self.messages.answer = False
        self.assertFalse(self.submit("1.2.3.4", "", "api.test"))
        self.assertIn("Override", self.messages.shown[-1])
        self.assertIn("10.0.0.5", self.messages.shown[-1])
        self.assertEqual(len(self.app.rows()), 2)

    def test_existing_host_override_accepted(self):
        self.assertTrue(self.submit("1.2.3.4", "", "api.test"))
        self.assertEqual(
            self.app.rows(), [("127.0.0.1", "localhost"), ("1.2.3.4", "api.test")])

    def test_existing_ip_keep_both(self):
        self.assertTrue(self.submit("10.0.0.5", "", "web.test"))
        self.assertIn("api.test", self.messages.shown[-1])
        self.assertEqual(len(self.app.rows()), 3)

    def test_existing_ip_replace(self):
        self.messages.choice = "replace"
        self.assertTrue(self.submit("10.0.0.5", "", "web.test"))
        self.assertEqual(
            self.app.rows(), [("127.0.0.1", "localhost"), ("10.0.0.5", "web.test")])

    def test_existing_ip_cancel(self):
        self.messages.choice = None
        self.assertFalse(self.submit("10.0.0.5", "", "web.test"))
        self.assertEqual(len(self.app.rows()), 2)

    def test_replacing_localhost_is_warned(self):
        self.messages.choice = None
        self.submit("127.0.0.1", "", "web.test")
        self.assertIn("localhost can break", self.messages.shown[-1])

    def test_no_ip_prompt_for_an_address_that_is_not_being_added(self):
        self.load("1.1.1.1 a\n1.1.1.1 b\n")
        self.assertTrue(self.submit("1.1.1.1", "::5", "a"))
        self.assertEqual(self.messages.shown, [])
        self.assertEqual(len(self.app.rows()), 3)

    def test_edit_adds_second_family_without_prompt(self):
        self.assertTrue(self.submit("10.0.0.5", "::5", "api.test", self.originals(1)))
        self.assertIn(("::5", "api.test"), self.app.rows())
        self.assertEqual(self.messages.shown, [])

    def test_edit_to_existing_pair_says_already_exists(self):
        self.load("1.1.1.1 a\n1.1.1.1 b\n")
        self.assertFalse(self.submit("1.1.1.1", "", "b", self.originals(0)))
        self.assertIn("already exists", self.messages.shown[-1])

    def test_edit_to_existing_host_asks_to_override(self):
        self.load("1.1.1.1 a\n2.2.2.2 b\n")
        self.assertTrue(self.submit("1.1.1.1", "", "b", self.originals(0)))
        self.assertIn("Override", self.messages.shown[-1])
        self.assertEqual(self.app.rows(), [("1.1.1.1", "b")])

    def test_edit_without_changes_does_not_save(self):
        self.system.error = system_ops.SystemOpError("should not save")
        self.assertTrue(self.submit("10.0.0.5", "", "api.test", self.originals(1)))
        self.assertEqual(self.messages.shown, [])

    def test_edit_form_prefills_both_families(self):
        self.load("1.1.1.1 a\n::2 a\n")
        self.select("a")
        self.app.tree.selection_set(self.app.tree.get_children()[1])
        dialog = self.app.edit_dialog()
        self.assertEqual(
            (dialog.ipv4.get(), dialog.ipv6.get(), dialog.host.get()), ("1.1.1.1", "::2", "a"))
        dialog.close()

    def test_block_form_locks_both_addresses(self):
        dialog = self.app.block_dialog()
        self.assertEqual((dialog.ipv4.get(), dialog.ipv6.get()), ("0.0.0.0", "::"))
        self.assertTrue(dialog.ipv4_field.entry.instate(["disabled"]))
        self.assertTrue(dialog.ipv6_field.entry.instate(["disabled"]))
        dialog.host.set("ads.test")
        dialog.save()
        self.wait()
        self.assertIn(("0.0.0.0", "ads.test"), self.app.rows())
        self.assertIn(("::", "ads.test"), self.app.rows())
        self.assertEqual({entry[0] for entry in self.log()}, {"block"})

    def test_blocking_a_half_blocked_host_adds_the_missing_line(self):
        self.load("0.0.0.0 ads.test\n")
        self.assertTrue(self.submit("0.0.0.0", "::", "ads.test"))
        self.assertEqual(self.messages.shown, [])
        self.assertEqual(len(self.app.rows()), 2)

    def test_blocking_a_blocked_host_says_so(self):
        self.load("0.0.0.0 ads.test\n:: ads.test\n")
        self.assertFalse(self.submit("0.0.0.0", "::", "ads.test"))
        self.assertIn("already blocked", self.messages.shown[-1])

    def test_blocking_a_mapped_host_overrides_it(self):
        self.assertTrue(self.submit("0.0.0.0", "::", "api.test"))
        self.assertIn("Override", self.messages.shown[-1])
        self.assertNotIn(("10.0.0.5", "api.test"), self.app.rows())

    def test_editing_blocked_entry_locks_and_renames_both(self):
        self.load("0.0.0.0 ads.test\n:: ads.test\n")
        self.select("ads.test")
        self.app.tree.selection_set(self.app.tree.get_children()[0])
        dialog = self.app.edit_dialog()
        self.assertTrue(dialog.ipv6_field.entry.instate(["disabled"]))
        dialog.host.set("ads2.test")
        dialog.save()
        self.wait()
        self.assertEqual(self.app.rows(), [("0.0.0.0", "ads2.test"), ("::", "ads2.test")])
        self.assertEqual(
            sorted(entry[0] for entry in self.log()), ["block", "block", "unblock", "unblock"])

    def test_unblocking_one_row_removes_both(self):
        self.load("0.0.0.0 ads.test\n:: ads.test\n1.1.1.1 a\n")
        self.app.tree.selection_set(self.app.tree.get_children()[0])
        self.app._selection_changed()
        self.assertEqual(self.app.buttons["Delete"].cget("text"), "Unblock")
        self.app.delete_selected()
        self.wait()
        self.assertEqual(self.app.rows(), [("1.1.1.1", "a")])
        self.assertIn("unblock 1 host", self.messages.shown[-1])
        self.assertEqual({entry[0] for entry in self.log()}, {"unblock"})

    def test_mixed_selection_is_delete_and_logs_only_unblock(self):
        self.load("0.0.0.0 ads.test\n10.0.0.5 api.test\n")
        self.select("ads.test")
        self.select("api.test")
        self.assertEqual(self.app.buttons["Delete"].cget("text"), "Delete")
        self.app.delete_selected()
        self.wait()
        self.assertEqual(self.log(), [("unblock", "0.0.0.0", "ads.test")])

    def test_delete_declined(self):
        self.messages.answer = False
        self.select("api.test")
        self.app.delete_selected()
        self.wait()
        self.assertEqual(len(self.app.rows()), 2)

    def test_add_and_edit_are_logged(self):
        self.submit(" 1.2.3.4 ", "", " new.test ")
        self.submit("10.0.0.6", "", "api.test", self.originals(1))
        self.assertEqual(
            self.log(),
            [("edit", "10.0.0.6", "api.test"), ("add", "1.2.3.4", "new.test")],
        )

    def test_cancelled_save_changes_and_logs_nothing(self):
        self.system.error = system_ops.Cancelled("Administrator prompt was cancelled.")
        self.submit("1.2.3.4", "", "new.test")
        self.assertEqual(len(self.app.rows()), 2)
        self.assertIn("cancelled", self.app.status.get())
        self.assertEqual(self.log(), [])

    def test_flush_failure_after_save_still_shows_and_logs_entry(self):
        self.system.error = system_ops.FlushFailed("The DNS cache could not be flushed.")
        self.submit("1.2.3.4", "", "new.test")
        self.assertEqual(len(self.app.rows()), 3)
        self.assertIn("saved", self.messages.shown[-1])
        self.assertEqual(len(self.log()), 1)

    def test_history_write_failure_does_not_fail_the_save(self):
        def broken(events):
            raise OSError("disk full")

        self.app.history.record = broken
        self.submit("1.2.3.4", "", "new.test")
        self.assertEqual(self.app.tone, "success")
        self.assertIn("History", self.app.status.get())

    def test_form_warns_while_typing(self):
        dialog = self.app.add_dialog()
        dialog.host.set("API.test")
        self.assertIn("Host already exists", dialog.hint.get())
        dialog.host.set("web.test")
        self.assertEqual(dialog.hint.get(), "")
        dialog.ipv4.set("10.0.0.5")
        self.assertIn("IP already exists", dialog.hint.get())
        dialog.close()

    def test_edit_form_does_not_warn_about_itself(self):
        self.select("api.test")
        dialog = self.app.edit_dialog()
        self.assertEqual(dialog.hint.get(), "")
        dialog.close()

    def test_suggestions_filter_and_fill_addresses(self):
        self.app.history.record([
            ("add", "10.9.9.9", "db.test"), ("add", "::9", "db.test"),
            ("add", "10.8.8.8", "mail.test"),
        ])
        dialog = self.app.add_dialog()
        dialog.host.set("db")
        dialog.host_field.open()
        self.assertEqual(dialog.host_field.values(), ["db.test"])
        dialog.host_field.choose(0)
        self.assertEqual(
            (dialog.host.get(), dialog.ipv4.get(), dialog.ipv6.get()),
            ("db.test", "10.9.9.9", "::9"))
        self.assertFalse(dialog.host_field.is_open())
        dialog.close()

    def test_choosing_host_keeps_typed_address(self):
        self.app.history.record([("add", "10.9.9.9", "db.test")])
        dialog = self.app.add_dialog()
        dialog.ipv4.set("5.5.5.5")
        dialog.host_field.open()
        dialog.host_field.choose(0)
        self.assertEqual(dialog.ipv4.get(), "5.5.5.5")
        dialog.close()

    def test_address_dropdown_is_per_family_and_keyboard_selects(self):
        self.app.history.record([
            ("add", "10.9.9.9", "db.test"), ("add", "::9", "db.test"),
            ("add", "10.8.8.8", "mail.test"),
        ])
        dialog = self.app.add_dialog()
        dialog.ipv4_field.toggle()
        self.assertEqual(dialog.ipv4_field.values(), ["10.8.8.8", "10.9.9.9"])
        dialog.ipv4_field.move(1)
        dialog.ipv4_field.move(1)
        self.assertEqual(dialog.ipv4_field.accept(), "break")
        self.assertEqual(dialog.ipv4.get(), "10.9.9.9")
        self.assertIsNone(dialog.ipv4_field.accept())
        dialog.close()

    def test_block_form_suggests_hosts_without_changing_addresses(self):
        self.app.history.record([("add", "10.9.9.9", "db.test")])
        dialog = self.app.block_dialog()
        dialog.host_field.open()
        dialog.host_field.choose(0)
        self.assertEqual((dialog.host.get(), dialog.ipv4.get()), ("db.test", "0.0.0.0"))
        dialog.close()

    def test_form_shows_error_inline_and_stays_open(self):
        dialog = self.app.add_dialog()
        dialog.ipv4.set("nope")
        dialog.host.set("a.test")
        dialog.save()
        self.assertIn("not a valid", dialog.error.get())
        self.assertTrue(dialog.window.winfo_exists())
        self.assertEqual(self.messages.shown, [])

    def test_form_closes_after_valid_save(self):
        dialog = self.app.add_dialog()
        dialog.ipv6.set("::4")
        dialog.host.set("a.test")
        dialog.save()
        self.assertFalse(dialog.window.winfo_exists())
        self.wait()
        self.assertIn(("::4", "a.test"), self.app.rows())

    def test_large_file_shows_a_limited_number_of_rows(self):
        self.load("".join(f"0.0.0.0 ad{i}.test\n" for i in range(app.ROW_LIMIT + 500)))
        self.assertEqual(len(self.app.rows()), app.ROW_LIMIT)
        self.assertIn(f"first {app.ROW_LIMIT}", self.app.summary.get())
        self.assertIn(f"{app.ROW_LIMIT + 500} entries", self.app.summary.get())
        self.assertEqual(self.app.chips["blocked"].cget("text"), f"Blocked  {app.ROW_LIMIT + 500}")
        self.app.query.set(f"ad{app.ROW_LIMIT + 499}.test")
        self.assertEqual(len(self.app.rows()), 1)

    def test_unblocking_many_hosts_in_a_large_file_is_fast(self):
        self.load("".join(f"0.0.0.0 ad{i}.test\n:: ad{i}.test\n" for i in range(10000)))
        self.messages.answer = False
        self.app.tree.selection_set(self.app.tree.get_children()[:500])
        start = time.perf_counter()
        self.app.delete_selected()
        self.assertLess(time.perf_counter() - start, 3)
        self.assertIn("unblock 250 hosts", self.messages.shown[-1])

    def test_summary_counts_shown_entries(self):
        self.assertEqual(self.app.summary.get(), "2 entries")
        self.app.query.set("api")
        self.assertEqual(self.app.summary.get(), "1 of 2 entries")

    def test_empty_state_explains_no_match(self):
        self.assertEqual(self.app.empty_message(), "")
        self.app.query.set("zzz")
        self.assertIn("zzz", self.app.empty_message())

    def test_empty_state_for_file_without_entries(self):
        self.system.content = "# nothing\n"
        self.app.reload()
        self.assertIn("No entries yet", self.app.empty_message())

    def test_status_tone_follows_outcome(self):
        self.app.flush()
        self.assertEqual(self.app.tone, "busy")
        self.wait()
        self.assertEqual(self.app.tone, "success")
        self.system.error = system_ops.SystemOpError("boom")
        self.app.flush()
        self.wait()
        self.assertEqual(self.app.tone, "error")

    def check(self, typed, answer):
        self.app.resolve = answer if callable(answer) else (lambda host: answer)
        dialog = self.app.open_lookup()
        dialog.domain.set(typed)
        dialog.resolve()
        self.wait_for(lambda: not dialog.busy and not dialog.detailing)
        return dialog

    def answered(self, dialog):
        return " | ".join(self.about_texts(dialog.source_card))

    def test_check_domain_shows_addresses_and_dns_server(self):
        dialog = self.check("https://Example.test/x", ["93.184.0.1", "2001:db8::1"])
        self.assertIn("example.test", dialog.headline.get())
        self.assertEqual(dialog.addresses(), ["93.184.0.1", "2001:db8::1"])
        shown = self.answered(dialog)
        for expected in ("DNS server", "dns.example.test", "192.0.2.53", "wlan0",
                         "from network", "2001:db8::53"):
            self.assertIn(expected, shown)
        dialog.copy_buttons[1].invoke()
        self.assertEqual(self.root.clipboard_get(), "2001:db8::1")
        dialog.server_copy.invoke()
        self.assertEqual(self.root.clipboard_get(), "192.0.2.53")

    def test_check_domain_says_when_the_server_has_no_name_or_is_unknown(self):
        self.app.dns_name = lambda address, timeout: ""
        dialog = self.check("example.test", ["93.184.0.1"])
        self.assertIn("No host name", self.answered(dialog))
        self.app.dns_servers = lambda *args: dnsinfo.Servers([], "")
        dialog = self.check("example.test", ["93.184.0.1"])
        self.assertIn("could not be read", self.answered(dialog))

    def test_hosts_file_and_blocked_need_no_dns_server(self):
        asked = []
        self.app.dns_servers = lambda *args: asked.append(args)
        self.app.dns_origin = lambda *args: asked.append(args)
        dialog = self.check("api.test", ["10.0.0.5"])
        self.assertIn("Hosts file", self.answered(dialog))
        self.assertIn("No DNS server was needed", self.answered(dialog))
        self.load("0.0.0.0 ads.test\n")
        dialog = self.check("ads.test", ["0.0.0.0"])
        self.assertIn("Blocked", self.answered(dialog))
        self.assertEqual(asked, [])

    def test_check_domain_explains_failure_and_clears_old_result(self):
        dialog = self.check("example.test", ["93.184.0.1"])

        def fail(host):
            raise resolver.LookupFailed("No address found for this name.")

        self.app.resolve = fail
        dialog.domain.set("missing.test")
        dialog.resolve()
        self.wait_for(lambda: not dialog.busy)
        self.assertIn("No address", dialog.message.get())
        self.assertEqual(dialog.addresses(), [])
        self.assertEqual(self.answered(dialog), "")

    def hang(self):
        release = threading.Event()
        self.addCleanup(release.set)
        return lambda *args: release.wait(20) and []

    def test_lookup_stops_waiting_after_the_chosen_time(self):
        self.app.settings.timeout = 0.3
        self.app.resolve = self.hang()
        dialog = self.app.open_lookup()
        dialog.domain.set("slow.test")
        started = time.time()
        dialog.resolve()
        self.wait_for(lambda: not dialog.busy)
        self.assertLess(time.time() - started, 3)
        self.assertIn("No answer", dialog.message.get())
        self.assertIn("0.3 seconds", dialog.message.get())
        self.assertFalse(dialog.resolve_button.instate(["disabled"]))

    def test_slow_server_details_do_not_hide_the_addresses(self):
        self.app.settings.timeout = 0.3
        self.app.dns_servers = self.hang()
        dialog = self.check("example.test", ["93.184.0.1"])
        self.assertEqual(dialog.addresses(), ["93.184.0.1"])
        self.assertIn("did not answer in time", self.answered(dialog))

    def test_slow_origin_check_does_not_use_up_the_lookup(self):
        self.app.settings.timeout = 1
        received = []

        def origin(host, timeout):
            received.append(timeout)
            return "", ""

        self.app.dns_origin = origin
        self.check("example.test", ["93.184.0.1"])
        self.assertTrue(0 < received[0] <= 1)

    def test_timeout_can_be_changed_and_is_remembered(self):
        dialog = self.app.open_lookup()
        self.assertIn("5 s", dialog.timeout_select.button.cget("text"))
        dialog.timeout_select.open()
        dialog.timeout_select.choose(2)
        self.assertEqual(self.app.settings.timeout, 10)
        self.assertIn("10 s", dialog.timeout_select.button.cget("text"))

    def test_check_domain_rejects_bad_input_without_looking_up(self):
        calls = []
        dialog = self.check("two words", lambda host: calls.append(host) or [])
        self.assertIn("not a valid domain", dialog.message.get())
        self.assertEqual(calls, [])

    def test_check_domain_remembers_and_suggests_names(self):
        self.app.history.record([("add", "10.0.0.9", "added.test")])
        self.check("checked.test", ["10.0.0.1"])
        dialog = self.app.open_lookup()
        dialog.field.open("")
        self.assertEqual(dialog.field.values(), ["checked.test", "added.test"])

    def test_check_domain_does_not_run_twice_and_survives_a_rebuild(self):
        gate = threading.Event()
        calls = []

        def slow(host):
            calls.append(host)
            gate.wait(5)
            return ["10.0.0.1"]

        self.app.resolve = slow
        errors = []
        self.root.report_callback_exception = lambda *details: errors.append(details)
        panel = self.app.open_lookup()
        panel.domain.set("a.test")
        panel.resolve()
        panel.resolve()
        self.assertTrue(panel.resolve_button.instate(["disabled"]))
        self.app.set_appearance(zoom=115)
        gate.set()
        end = time.time() + 0.5
        while time.time() < end:
            self.root.update()
            time.sleep(0.02)
        self.assertEqual((calls, errors), (["a.test"], []))
        self.assertEqual(self.app.lookup.domain.get(), "a.test")
        self.assertFalse(self.app.lookup.busy)

    def test_check_domain_has_a_tab_and_shortcuts(self):
        self.assertNotIn("Check", self.app.buttons)
        for key in ("l", "Key-1", "Key-2"):
            self.assertTrue(
                self.root.bind(f"<Control-{key}>") or self.root.bind(f"<Command-{key}>"))
        panel = self.app.open_lookup()
        self.assertEqual(self.app.page.get(), "domain")
        self.assertIs(self.app.open_lookup(), panel)

    def report(self, value="Open", ok=True):
        return probe.Report([probe.Row("TCP", value, ok)], {"TCP": 18})

    def run_connection(self, panel):
        panel.test_connection()
        self.wait_for(lambda: not panel.testing)

    def test_connection_test_needs_a_resolved_address(self):
        panel = self.app.open_lookup()
        self.assertTrue(panel.test_button.instate(["disabled"]))
        panel = self.check("example.test", ["93.184.0.1"])
        self.assertFalse(panel.test_button.instate(["disabled"]))
        self.load("0.0.0.0 ads.test\n")
        panel = self.check("ads.test", ["0.0.0.0"])
        self.assertTrue(panel.test_button.instate(["disabled"]))

    def test_connection_goes_to_the_first_address_with_the_name(self):
        calls = []
        self.app.probe = lambda *args: calls.append(args) or self.report()
        panel = self.check("example.test", ["93.184.0.1", "2001:db8::1"])
        self.run_connection(panel)
        self.assertEqual(calls, [("example.test", "93.184.0.1", 443, 5)])
        shown = " | ".join(self.about_texts(panel.connection_card))
        for expected in ("93.184.0.1 : 443", "TCP", "Open", "18 ms"):
            self.assertIn(expected, shown)
        self.assertIn("DNS", panel.timing.get())
        self.assertIn("TCP 18 ms", panel.timing.get())

    def test_chosen_port_is_used_and_bad_port_explained(self):
        calls = []
        self.app.probe = lambda *args: calls.append(args) or self.report()
        panel = self.check("example.test", ["93.184.0.1"])
        panel.port.set("99999")
        panel.test_connection()
        self.assertIn("1 and 65535", panel.message.get())
        panel.port.set("22")
        self.run_connection(panel)
        self.assertEqual([c[2] for c in calls], [22])
        panel.port_field.open("")
        self.assertIn("5432", panel.port_field.values())

    def test_failed_row_is_marked(self):
        self.app.probe = lambda *args: self.report("Closed (connection refused)", False)
        panel = self.check("example.test", ["93.184.0.1"])
        self.run_connection(panel)
        self.assertIn("Error.TLabel", [str(label.cget("style")) for label in panel.marked])

    def test_connection_stops_waiting_and_does_not_run_twice(self):
        self.app.settings.timeout = 0.1
        self.app.probe = self.hang()
        panel = self.check("example.test", ["93.184.0.1"])
        panel.test_connection()
        panel.test_connection()
        panel.resolve()
        self.assertTrue(panel.resolve_button.instate(["disabled"]))
        self.wait_for(lambda: not panel.testing)
        self.assertIn("did not finish", panel.message.get())
        self.assertFalse(panel.test_button.instate(["disabled"]))

    def test_new_lookup_clears_old_connection_result_and_rebuild_keeps_it(self):
        self.app.probe = lambda *args: self.report()
        panel = self.check("example.test", ["93.184.0.1"])
        self.run_connection(panel)
        self.app.set_appearance(zoom=115)
        panel = self.app.lookup
        self.assertIn("Open", " | ".join(self.about_texts(panel.connection_card)))
        self.assertIn("TCP 18 ms", panel.timing.get())
        panel = self.check("other.test", ["93.184.0.2"])
        self.assertEqual(list(self.about_texts(panel.connection_card)), [])
        self.assertEqual(panel.timing.get(), "")

    def test_domain_page_scrolls_when_the_window_is_short(self):
        self.root.deiconify()
        self.app.probe = lambda *args: probe.Report(
            [probe.Row(f"Row {i}", "value", True) for i in range(12)], {"TCP": 1})
        panel = self.check("example.test", ["93.184.0.1"])
        self.run_connection(panel)
        self.root.geometry("900x640")
        self.settle_window()
        self.assertTrue(panel.scroll.scrollable())
        panel.scroll.canvas.yview_moveto(0)
        panel.scroll.canvas.event_generate("<Button-5>", x=5, y=5)
        self.root.update()
        self.assertGreater(panel.scroll.canvas.yview()[0], 0)

    def test_a_full_result_fits_the_default_window_without_gaps(self):
        self.root.deiconify()
        self.app.probe = lambda *args: probe.Report(
            [probe.Row(label, "value") for label in
             ("TCP", "TLS", "Certificate", "Issued by", "HTTP", "Redirects to")],
            {"TCP": 1, "TLS": 2, "Server": 3})
        panel = self.check("example.test", ["93.184.0.1", "2001:db8::1"])
        self.settle_window()
        self.assertEqual(panel.message.get(), "")
        self.assertFalse(panel.message_label.winfo_manager())
        self.assertFalse(panel.timing_label.winfo_manager())
        self.run_connection(panel)
        self.settle_window()
        self.assertTrue(panel.timing_label.winfo_manager())
        if self.root.winfo_screenheight() >= panel.theme.px(780) + 120:
            self.assertFalse(panel.scroll.scrollable())

    def typed(self, domain, ip, port="443"):
        self.calls = []
        self.app.probe = lambda *args: self.calls.append(args) or self.report()
        panel = self.app.open_lookup()
        panel.domain.set(domain)
        panel.ip.set(ip)
        panel.port.set(port)
        return panel

    def card_text(self, panel):
        return " | ".join(self.about_texts(panel.connection_card))

    def test_own_address_can_be_tested_without_resolving(self):
        panel = self.typed("https://New.test/x", " 10.0.0.7 ")
        self.assertFalse(panel.test_button.instate(["disabled"]))
        self.run_connection(panel)
        self.assertEqual(self.calls, [("new.test", "10.0.0.7", 443, 5)])
        self.assertIn("10.0.0.7 : 443", self.card_text(panel))
        self.assertIn("your address", self.card_text(panel))
        self.assertIsNotNone(panel.map_button)
        self.assertNotIn("DNS", panel.timing.get())

    def test_own_address_wins_over_the_resolved_one(self):
        panel = self.check("example.test", ["93.184.0.1"])
        self.app.probe = lambda *args: self.report()
        panel.ip.set("2001:db8::9")
        self.run_connection(panel)
        self.assertIn("2001:db8::9", self.card_text(panel))
        self.assertIsNotNone(panel.map_button)
        panel.ip.set("93.184.0.1")
        self.run_connection(panel)
        self.assertNotIn("your address", self.card_text(panel))
        self.assertIsNone(panel.map_button)
        self.assertIn("DNS", panel.timing.get())

    def test_bad_or_blocked_own_address_is_never_contacted(self):
        for address, words in (("10.0.0", "not a valid IP"), ("host.test", "not a valid IP"),
                               ("0.0.0.0", "blocks a name"), ("::", "blocks a name")):
            with self.subTest(address=address):
                panel = self.typed("a.test", address)
                panel.test_connection()
                self.assertIn(words, panel.message.get())
                self.assertEqual(self.calls, [])

    def test_testing_needs_a_valid_domain(self):
        panel = self.typed("two words", "10.0.0.7")
        panel.test_connection()
        self.assertIn("not a valid domain", panel.message.get())
        self.assertEqual(self.calls, [])

    def test_resolved_address_is_not_used_for_a_different_domain(self):
        panel = self.check("example.test", ["93.184.0.1"])
        calls = []
        self.app.probe = lambda *args: calls.append(args) or self.report()
        panel.domain.set("other.test")
        panel.test_connection()
        self.assertIn("Resolve", panel.message.get())
        self.assertEqual(calls, [])

    def test_add_to_hosts_opens_a_filled_form_and_saves_nothing_itself(self):
        before = self.system.content
        for address, field in (("10.0.0.7", "ipv4"), ("2001:db8::9", "ipv6")):
            with self.subTest(address=address):
                panel = self.typed("new.test", address)
                self.run_connection(panel)
                panel.map_button.invoke()
                dialog = self.app.last_dialog
                self.assertEqual(
                    (getattr(dialog, field).get(), dialog.host.get()), (address, "new.test"))
                dialog.close()
        self.assertEqual(self.system.content, before)

    def test_address_suggestions_come_from_the_lookup_and_history(self):
        self.app.history.record([("add", "10.9.9.9", "db.test"), ("block", "0.0.0.0", "x.test")])
        panel = self.check("example.test", ["93.184.0.1", "10.9.9.9"])
        panel.ip_field.open("")
        self.assertEqual(panel.ip_field.values(), ["93.184.0.1", "10.9.9.9"])

    def test_own_address_result_survives_a_rebuild(self):
        panel = self.typed("new.test", "10.0.0.7")
        self.run_connection(panel)
        self.app.set_appearance(zoom=115)
        self.assertIn("10.0.0.7", self.card_text(self.app.lookup))
        self.assertEqual(self.app.lookup.ip.get(), "10.0.0.7")
        self.assertIsNotNone(self.app.lookup.map_button)

    def test_resolving_fills_the_ip_field_and_lists_every_answer(self):
        addresses = ["93.184.0.1", "93.184.0.2", "93.184.0.3", "2001:db8::1", "2001:db8::2"]
        panel = self.check("example.test", addresses)
        self.assertEqual(panel.ip.get(), "93.184.0.1")
        panel.ip_field.toggle()
        self.assertEqual(panel.ip_field.values(), addresses)
        panel.ip_field.choose(3)
        calls = []
        self.app.probe = lambda *args: calls.append(args) or self.report()
        self.run_connection(panel)
        self.assertEqual(calls[0][1], "2001:db8::1")
        self.assertIsNone(panel.map_button)

    def test_filled_ip_never_carries_over_to_another_domain(self):
        panel = self.check("example.test", ["93.184.0.1"])
        panel.domain.set("other.test")
        self.assertEqual(panel.ip.get(), "")
        panel.domain.set("https://example.test/page")
        self.assertEqual(panel.ip.get(), "93.184.0.1")
        panel = self.check("other.test", ["93.184.0.9"])
        self.assertEqual(panel.ip.get(), "93.184.0.9")

    def test_typed_ip_stays_while_the_domain_is_edited(self):
        panel = self.check("example.test", ["93.184.0.1"])
        panel.ip.set("10.0.0.7")
        panel.domain.set("other.test")
        self.assertEqual(panel.ip.get(), "10.0.0.7")

    def test_nothing_to_fill_when_blocked_or_not_found(self):
        panel = self.check("example.test", ["93.184.0.1"])

        def fail(host):
            raise resolver.LookupFailed("No address found for this name.")

        panel = self.check("missing.test", fail)
        self.assertEqual(panel.ip.get(), "")
        self.load("0.0.0.0 ads.test\n")
        panel = self.check("ads.test", ["0.0.0.0"])
        self.assertEqual(panel.ip.get(), "")

    def test_port_list_is_searchable_by_name_or_number(self):
        panel = self.app.open_lookup()
        field = panel.port_field
        for typed, expected in (("sql", ["5432", "3306", "1433"]), ("KAFKA", ["9092"]),
                                ("5432", ["5432"]), ("smtp", ["25", "465", "587", "2525"])):
            with self.subTest(typed=typed):
                panel.port.set(typed)
                field.typed()
                self.assertEqual(field.values(), expected)
        field.toggle()
        field.toggle()
        self.assertEqual(len(field.values()), len(probe.PORTS))

    def test_enter_picks_the_first_matching_service_without_testing(self):
        panel = self.check("example.test", ["93.184.0.1"])
        calls = []
        self.app.probe = lambda *args: calls.append(args) or self.report()
        self.root.deiconify()
        panel.port_field.entry.focus_force()
        self.root.update()
        panel.port.set("kafka")
        panel.port_field.typed()
        panel.port_field.entry.event_generate("<Return>")
        self.root.update()
        self.assertEqual((panel.port.get(), calls), ("9092", []))
        panel.port_field.entry.event_generate("<Return>")
        self.wait_for(lambda: calls and not panel.testing)
        self.assertEqual(calls[0][2], 9092)

    def test_a_service_name_naming_one_port_can_be_tested(self):
        panel = self.check("example.test", ["93.184.0.1"])
        calls = []
        self.app.probe = lambda *args: calls.append(args) or self.report()
        panel.port.set("Redis")
        self.run_connection(panel)
        self.assertEqual((panel.port.get(), calls[0][2]), ("6379", 6379))
        panel.port.set("sql")
        panel.test_connection()
        self.assertIn("Choose", panel.message.get())
        self.assertEqual(len(calls), 1)

    def test_port_field_and_list_are_wide_enough_for_service_names(self):
        self.root.deiconify()
        panel = self.app.open_lookup()
        panel.port_field.toggle()
        self.root.update()
        self.assertGreaterEqual(panel.port_field.dropdown.panel.winfo_width(), panel.theme.px(300))
        self.assertGreaterEqual(panel.port_field.entry.winfo_width(), panel.theme.px(170))

    def test_scrollbar_is_still_there_when_a_list_is_opened_again(self):
        self.root.deiconify()
        field = self.app.open_lookup().port_field
        for attempt in range(3):
            # A short list has no scrollbar; the long one opened after it needs it back.
            field.open("kafka")
            self.root.update()
            field.open("")
            self.root.update()
            with self.subTest(attempt=attempt):
                self.assertGreater(field.dropdown.scrollbar.winfo_width(), 1)
                self.assertTrue(field.dropdown.scrollbar.winfo_ismapped())
            field.close()
            self.root.update()

    def test_test_button_fits_the_smallest_window(self):
        self.root.deiconify()
        for zoom in (100, 130):
            with self.subTest(zoom=zoom):
                if zoom != 100:
                    self.app.set_appearance(zoom=zoom)
                panel = self.app.open_lookup()
                self.root.geometry("x".join(map(str, self.root.minsize())))
                self.settle_window()
                button = panel.test_button
                self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
                self.assertLessEqual(
                    button.winfo_rootx() + button.winfo_width(),
                    panel.scroll.canvas.winfo_rootx() + panel.scroll.canvas.winfo_width())

    def select_all_works(self, entry):
        entry.delete(0, "end")
        entry.insert(0, "some.text")
        entry.icursor(2)
        entry.focus_force()
        self.root.update()
        modifier = "Command" if self.root.tk.call("tk", "windowingsystem") == "aqua" else "Control"
        for key in ("a", "A"):
            entry.selection_clear()
            entry.event_generate(f"<{modifier}-{key}>")
            self.root.update()
            self.assertTrue(entry.selection_present())
            self.assertEqual((entry.index("sel.first"), entry.index("sel.last")), (0, 9))

    def test_select_all_in_every_field_of_the_main_window(self):
        self.root.deiconify()
        with self.subTest("search"):
            self.select_all_works(self.app.search_field)
        panel = self.app.open_lookup()
        for name in ("field", "ip_field", "port_field"):
            with self.subTest(name):
                self.select_all_works(getattr(panel, name).entry)

    def test_select_all_in_dialog_fields(self):
        self.root.deiconify()
        dialog = self.app.add_dialog()
        for name in ("ipv4_field", "ipv6_field", "host_field"):
            with self.subTest(name):
                self.select_all_works(getattr(dialog, name).entry)
        dialog.close()

    def ip_mode(self, address="10.0.0.7", port="443"):
        self.calls = []
        self.app.probe = lambda *args: self.calls.append(args) or self.report()
        self.app.open_lookup()
        self.app.lookup_mode.set("ip")
        panel = self.app.address
        panel.ip.set(address)
        panel.port.set(port)
        return panel

    def shown_modes(self):
        return [name for name, frame in self.app.modes.items() if frame.winfo_manager()]

    def test_domain_mode_is_default_and_switch_changes_the_view(self):
        panel = self.app.open_lookup()
        self.assertEqual(self.shown_modes(), ["domain"])
        self.assertEqual(
            [radio.cget("text") for radio in panel.mode_buttons.values()],
            ["By domain", "By IP address"])
        panel.mode_buttons["ip"].invoke()
        self.assertEqual(self.shown_modes(), ["ip"])
        self.app.address.mode_buttons["domain"].invoke()
        self.assertEqual(self.shown_modes(), ["domain"])

    def test_address_is_tested_on_its_own_with_its_reverse_name(self):
        panel = self.ip_mode(" 10.0.0.7 ")
        self.run_connection(panel)
        self.assertEqual(self.calls, [(None, "10.0.0.7", 443, 5)])
        shown = self.card_text(panel)
        for expected in ("10.0.0.7 : 443", "Name (reverse DNS)", "dns.example.test", "Open",
                         "18 ms"):
            self.assertIn(expected, shown)
        self.assertIn("TCP 18 ms", panel.timing.get())

    def test_address_without_a_name_or_with_a_slow_one_still_reports(self):
        self.app.dns_name = lambda address, timeout: ""
        panel = self.ip_mode()
        self.run_connection(panel)
        self.assertIn("No host name", self.card_text(panel))
        self.app.settings.timeout = 0.3
        self.app.dns_name = self.hang()
        self.run_connection(panel)
        self.assertIn("No host name", self.card_text(panel))
        self.assertIn("Open", self.card_text(panel))

    def test_address_mode_explains_what_it_cannot_test(self):
        for typed, words in (("shop.test", "By domain"), ("10.0.0", "not a valid IP"),
                             ("0.0.0.0", "nothing to connect to")):
            with self.subTest(typed=typed):
                panel = self.ip_mode(typed)
                panel.test_connection()
                self.assertIn(words, panel.message.get())
                self.assertEqual(self.calls, [])
        panel.ip.set("")
        self.assertTrue(panel.test_button.instate(["disabled"]))

    def test_address_mode_leaves_the_domain_flow_untouched(self):
        domain = self.check("example.test", ["93.184.0.1"])
        panel = self.ip_mode("10.0.0.7", "22")
        self.run_connection(panel)
        self.app.lookup_mode.set("domain")
        self.assertEqual((domain.ip.get(), domain.port.get()), ("93.184.0.1", "443"))
        self.assertEqual(domain.addresses(), ["93.184.0.1"])
        self.assertEqual(self.card_text(domain), "")

    def test_address_result_and_mode_survive_a_rebuild(self):
        panel = self.ip_mode()
        self.run_connection(panel)
        self.app.set_appearance(theme="dark")
        self.app.set_appearance(zoom=115)
        self.assertEqual(self.shown_modes(), ["ip"])
        panel = self.app.address
        self.assertEqual(panel.ip.get(), "10.0.0.7")
        self.assertIn("10.0.0.7 : 443", self.card_text(panel))

    def test_address_test_does_not_run_twice_and_stops_waiting(self):
        self.app.settings.timeout = 0.1
        panel = self.ip_mode()
        self.app.probe = self.hang()
        panel.test_connection()
        panel.test_connection()
        self.assertTrue(panel.test_button.instate(["disabled"]))
        self.wait_for(lambda: not panel.testing)
        self.assertIn("did not finish", panel.message.get())

    def test_address_suggestions_and_port_search(self):
        self.app.history.record([("add", "10.9.9.9", "db.test"), ("block", "0.0.0.0", "x.test")])
        self.check("example.test", ["93.184.0.1"])
        panel = self.ip_mode("")
        panel.ip_field.open("")
        self.assertEqual(panel.ip_field.values(), ["93.184.0.1", "10.9.9.9"])
        panel.port.set("redis")
        panel.port_field.typed()
        self.assertEqual(panel.port_field.values(), ["6379"])

    def test_timeout_choice_is_shared_by_both_modes(self):
        panel = self.app.open_lookup()
        panel.timeout_select.choose(2)
        self.assertIn("10 s", self.app.address.timeout_select.button.cget("text"))

    def test_lookup_shortcut_returns_to_domain_mode(self):
        self.ip_mode()
        self.app.open_lookup()
        self.assertEqual(self.shown_modes(), ["domain"])

    def test_keyboard_focus_follows_the_mode_switch(self):
        self.root.deiconify()
        panel = self.app.open_lookup()
        self.root.update()
        panel.mode_buttons["ip"].focus_force()
        self.root.update()
        panel.mode_buttons["ip"].event_generate("<Return>")
        self.root.update()
        self.assertIs(self.root.focus_get(), self.app.address.mode_buttons["ip"])

    def with_profiles(self):
        self.load("127.0.0.1 localhost\n10.9.9.9 api.shop.test\n1.1.1.1 other.test\n")
        self.app.profiles.save("dev", "10.0.0.5 api.shop.test\n10.0.0.6 db.shop.test\n")
        self.app.profiles.save("prod", "10.2.0.5 api.shop.test\n")
        self.app.page.set("profiles")
        self.app.profile_panel.refresh()
        return self.app.profile_panel

    def activate(self, name):
        panel = self.app.profile_panel
        panel.rows[name]["choose"].invoke()
        self.wait()
        return panel

    def row_text(self, panel, name):
        return " | ".join(self.about_texts(panel.rows[name]["frame"]))

    def test_profiles_tab_lists_none_and_every_profile(self):
        panel = self.with_profiles()
        self.assertEqual(self.shown_pages(), ["profiles"])
        self.assertEqual(list(panel.rows), [None, "dev", "prod"])
        self.assertEqual(panel.choice.get(), "")
        self.assertIn("2 entries", self.row_text(panel, "dev"))
        self.assertIn("1 entry", self.row_text(panel, "prod"))

    def test_activating_shows_what_changes_then_saves(self):
        self.with_profiles()
        panel = self.activate("dev")
        question = self.messages.shown[-1]
        for expected in ("dev", "10.9.9.9 api.shop.test", "turned off"):
            self.assertIn(expected, question)
        self.assertIn(profiles.BEGIN + " dev", self.system.content)
        self.assertEqual(panel.choice.get(), "dev")
        self.assertIn("Active", self.row_text(panel, "dev"))
        self.assertIn("Profile: dev", self.app.profile_label.get())
        self.assertIn("dev is active", self.app.status.get())
        self.assertEqual(self.log(), [])

    def test_declined_or_cancelled_switch_leaves_everything(self):
        panel = self.with_profiles()
        before = self.system.content
        self.messages.answer = False
        self.activate("dev")
        self.assertEqual((self.system.content, panel.choice.get()), (before, ""))
        self.messages.answer = True
        self.system.error = system_ops.Cancelled("no")
        self.activate("dev")
        self.assertEqual((self.system.content, panel.choice.get()), (before, ""))

    def test_none_restores_the_file(self):
        self.with_profiles()
        before = self.system.content
        self.activate("dev")
        self.activate("prod")
        self.assertIn("10.2.0.5", self.system.content)
        self.activate(None)
        self.assertEqual(self.system.content, before)
        self.assertIn("No profile", self.app.status.get())
        self.assertEqual(self.app.profile_label.get(), "")

    def test_profile_rows_are_marked_and_protected_on_the_hosts_tab(self):
        self.with_profiles()
        self.activate("dev")
        self.app.page.set("hosts")
        cells = {
            self.app.tree.set(i, "host"): self.app.tree.set(i, "status")
            for i in self.app.tree.get_children()}
        self.assertIn("dev", cells["api.shop.test"])
        self.assertNotIn("dev", cells["other.test"])
        self.select("db.shop.test")
        for name in ("Edit", "Delete"):
            self.assertTrue(self.app.buttons[name].instate(["disabled"]))
        before = self.system.content
        self.app.delete_selected()
        self.assertIsNone(self.app.edit_dialog())
        self.wait()
        self.assertEqual(self.system.content, before)

    def test_adding_a_host_owned_by_the_profile_is_refused(self):
        self.with_profiles()
        self.activate("dev")
        before = self.system.content
        self.assertFalse(self.submit("5.5.5.5", "", "db.shop.test"))
        self.assertIn("Profiles", self.messages.shown[-1])
        self.assertEqual(self.system.content, before)
        self.assertTrue(self.submit("5.5.5.5", "", "new.test"))

    def test_new_profile_through_the_editor(self):
        panel = self.with_profiles()
        panel.new_button.invoke()
        dialog = self.app.profile_dialog
        dialog.name.set("staging")
        dialog.set_text("10.1.0.5 api.shop.test\nbroken line")
        dialog.save()
        self.assertIn("Line 2", dialog.error.get())
        dialog.set_text("10.1.0.5 api.shop.test")
        before = self.system.content
        dialog.save()
        self.assertFalse(dialog.window.winfo_exists())
        self.assertEqual(self.app.profiles.names(), ["dev", "prod", "staging"])
        self.assertIn("staging", panel.rows)
        self.assertEqual(self.system.content, before)

    def test_editing_the_active_profile_applies_it(self):
        panel = self.with_profiles()
        self.activate("dev")
        panel.rows["dev"]["edit"].invoke()
        dialog = self.app.profile_dialog
        self.assertIn("db.shop.test", dialog.get_text())
        dialog.name.set("dev2")
        dialog.set_text("10.0.0.77 api.shop.test")
        dialog.save()
        self.root.update_idletasks()
        self.wait()
        self.assertIn("10.0.0.77", self.system.content)
        self.assertIn(profiles.BEGIN + " dev2", self.system.content)
        self.assertEqual(panel.choice.get(), "dev2")

    def test_declining_to_apply_an_edit_offers_both_versions(self):
        panel = self.with_profiles()
        self.activate("dev")
        self.messages.answer = False
        panel.rows["dev"]["edit"].invoke()
        dialog = self.app.profile_dialog
        dialog.set_text("10.0.0.77 api.shop.test")
        dialog.save()
        self.root.update_idletasks()
        self.assertIn("10.0.0.5\t", self.system.content)
        self.assertEqual(self.app.profiles.get("dev"), "10.0.0.77 api.shop.test\n")
        self.assertIn("differ from the saved profile", panel.warning.get())
        self.assertEqual(list(panel.actions), ["apply", "keep"])

    def test_duplicate_and_delete(self):
        panel = self.with_profiles()
        panel.rows["prod"]["duplicate"].invoke()
        self.assertIn("prod copy", panel.rows)
        panel.rows["prod copy"]["delete"].invoke()
        self.assertNotIn("prod copy", panel.rows)
        self.messages.answer = False
        panel.rows["prod"]["delete"].invoke()
        self.assertIn("prod", panel.rows)

    def test_deleting_the_active_profile_switches_it_off_first(self):
        panel = self.with_profiles()
        before = self.system.content
        self.activate("dev")
        self.system.error = system_ops.Cancelled("no")
        panel.rows["dev"]["delete"].invoke()
        self.wait()
        self.assertIn("dev", panel.rows)
        self.system.error = None
        panel.rows["dev"]["delete"].invoke()
        self.wait()
        self.assertEqual(self.system.content, before)
        self.assertNotIn("dev", panel.rows)

    def test_outside_change_can_be_reapplied_or_kept(self):
        panel = self.with_profiles()
        self.activate("dev")
        self.load(self.system.content.replace("10.0.0.5", "10.0.0.50"))
        self.assertIn("Modified", self.row_text(panel, "dev"))
        self.assertIn("differ", panel.warning.get())
        panel.actions["apply"].invoke()
        self.wait()
        self.assertIn("10.0.0.5\t", self.system.content)
        self.assertNotIn("apply", panel.actions)
        self.load(self.system.content.replace("10.0.0.5\t", "10.0.0.50\t"))
        panel.actions["keep"].invoke()
        self.assertIn("10.0.0.50", self.app.profiles.get("dev"))
        self.assertNotIn("keep", panel.actions)

    def test_unknown_block_can_be_saved_or_removed(self):
        panel = self.with_profiles()
        self.activate("dev")
        self.app.profiles.delete("dev")
        panel.refresh()
        self.assertIn("not saved", panel.warning.get())
        panel.actions["keep"].invoke()
        self.assertIn("dev", panel.rows)
        self.app.profiles.delete("dev")
        panel.refresh()
        panel.actions["remove"].invoke()
        self.wait()
        self.assertNotIn(profiles.BEGIN, self.system.content)

    def test_damaged_markers_and_leftover_lines_are_explained(self):
        panel = self.with_profiles()
        self.load(profiles.BEGIN + " dev\n1.1.1.1 a.test\n")
        self.assertIn("damaged", panel.warning.get())
        self.assertTrue(panel.rows["dev"]["choose"].instate(["disabled"]))
        self.load(profiles.OFF + "10.9.9.9 a.test\n")
        panel.actions["restore"].invoke()
        self.wait()
        self.assertEqual(self.system.content, "10.9.9.9 a.test\n")

    def test_profile_controls_are_disabled_while_saving(self):
        panel = self.with_profiles()
        release = threading.Event()
        self.addCleanup(release.set)
        self.system.save = lambda new, old: release.wait(5)
        panel.rows["dev"]["choose"].invoke()
        self.assertTrue(panel.rows["prod"]["choose"].instate(["disabled"]))
        self.assertTrue(panel.new_button.instate(["disabled"]))
        release.set()
        self.wait()
        self.assertFalse(panel.new_button.instate(["disabled"]))

    def test_profiles_survive_new_theme_and_text_size(self):
        self.with_profiles()
        self.activate("dev")
        self.app.set_appearance(theme="dark")
        self.app.set_appearance(zoom=115)
        self.assertEqual(self.shown_pages(), ["profiles"])
        self.assertEqual(self.app.profile_panel.choice.get(), "dev")

    def test_profile_rows_fit_the_smallest_window(self):
        self.root.deiconify()
        panel = self.with_profiles()
        long = "a very long profile name for testing"
        self.app.profiles.save(long, "10.3.0.5 api.shop.test\n")
        panel.refresh()
        self.activate(long)
        self.load(self.system.content.replace("10.3.0.5", "10.3.0.50"))
        self.root.geometry("{}x{}".format(*self.root.minsize()))
        self.root.update()
        self.assertTrue(panel.rows[long]["choose"].cget("text").endswith("\u2026"))
        for name, row in panel.rows.items():
            for widget in descendants(row["frame"]):
                with self.subTest(name=name, widget=str(widget)):
                    self.assertGreaterEqual(widget.winfo_width(), widget.winfo_reqwidth())

    def test_profile_editor_fields_look_like_the_other_inputs(self):
        self.root.deiconify()
        self.with_profiles().new_button.invoke()
        dialog = self.app.profile_dialog
        style = self.app.theme.style
        for widget in (dialog.name_field, dialog.editor):
            name = str(widget.cget("style"))
            self.assertIn(f"{name}.surface", str(style.layout(name)))
        dialog.text.focus_force()
        self.root.update()
        self.assertIn("focus", dialog.editor.state())
        dialog.name_field.focus_force()
        self.root.update()
        self.assertNotIn("focus", dialog.editor.state())
        dialog.close()

    def test_profile_editor_scrollbar_shows_only_when_needed(self):
        self.root.deiconify()
        self.with_profiles().new_button.invoke()
        dialog = self.app.profile_dialog
        self.root.update()
        self.assertEqual(dialog.scrollbar.winfo_manager(), "")
        dialog.set_text("10.0.0.1 a.test\n" * 80)
        self.root.update()
        self.assertEqual(dialog.scrollbar.winfo_manager(), "pack")
        dialog.set_text("")
        self.root.update()
        self.assertEqual(dialog.scrollbar.winfo_manager(), "")
        dialog.close()

    def test_select_all_and_tab_in_the_profile_editor(self):
        self.root.deiconify()
        self.with_profiles().new_button.invoke()
        dialog = self.app.profile_dialog
        dialog.set_text("10.0.0.1 a.test\n10.0.0.2 b.test")
        dialog.text.focus_force()
        self.root.update()
        modifier = "Command" if self.root.tk.call("tk", "windowingsystem") == "aqua" else "Control"
        dialog.text.event_generate(f"<{modifier}-a>")
        self.root.update()
        self.assertEqual(
            dialog.text.get("sel.first", "sel.last").strip(), dialog.get_text().strip())
        dialog.text.event_generate("<Tab>")
        self.root.update()
        self.assertIsNot(self.root.focus_get(), dialog.text)
        self.assertNotIn("\t\t", dialog.get_text())
        dialog.close()

    def open_ports(self):
        self.ports = FakePorts()
        self.app.port_source = self.ports
        self.app.port_settle = 0
        self.app.page.set("ports")
        self.wait_ports()
        return self.app.ports_panel

    def wait_ports(self):
        deadline = time.time() + 5
        self.root.update()
        while self.app.port_busy and time.time() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertFalse(self.app.port_busy)

    def port_rows(self, panel):
        return [
            (str(panel.tree.set(i, "port")), str(panel.tree.set(i, "process")))
            for i in panel.tree.get_children()]

    def pick_port(self, panel, port):
        item = next(i for i in panel.tree.get_children()
                    if str(panel.tree.set(i, "port")) == str(port))
        panel.tree.selection_set(item)
        self.root.update()

    def test_opening_the_ports_tab_lists_listeners(self):
        panel = self.open_ports()
        self.assertEqual(self.shown_pages(), ["ports"])
        self.assertEqual(
            self.port_rows(panel),
            [("3000", "node"), ("3001", "node"), ("5432", "Unknown"), ("8080", "java")])
        self.assertEqual(panel.tree.set(panel.tree.get_children()[0], "user"), "You")
        self.assertTrue(panel.stop_button.instate(["disabled"]))

    def test_search_ports_by_number_name_or_command(self):
        panel = self.open_ports()
        for query, expected in (("80", ["8080"]), ("NODE", ["3000", "3001"]),
                                ("api.jar", ["8080"]), ("41", ["3000", "3001"]), ("", None)):
            self.app.port_query.set(query)
            self.root.update()
            found = [port for port, _name in self.port_rows(panel)]
            self.assertEqual(found, expected or ["3000", "3001", "5432", "8080"], query)

    def test_says_whether_a_searched_port_is_free(self):
        panel = self.open_ports()
        self.app.port_query.set("9000")
        self.root.update()
        self.assertIn("Nothing is listening on port 9000", panel.note.get())
        self.ports.busy_ports.add(9001)
        self.app.port_query.set("9001")
        self.root.update()
        self.assertIn("in use", panel.note.get())
        self.assertIn("administrator", panel.note.get())
        self.app.port_query.set("8080")
        self.root.update()
        self.assertEqual(panel.note.get(), "")

    def test_selection_shows_command_folder_and_reasons(self):
        panel = self.open_ports()
        self.pick_port(panel, 8080)
        self.assertEqual(panel.command.get(), "java -jar api.jar")
        self.assertEqual(panel.folder.get(), "/srv/api")
        self.assertFalse(panel.stop_button.instate(["disabled"]))
        self.pick_port(panel, 5432)
        self.assertTrue(panel.stop_button.instate(["disabled"]))
        self.assertIn("Administrator", panel.advice.get())

    def test_stop_confirms_with_every_port_of_the_process(self):
        panel = self.open_ports()
        self.pick_port(panel, 3000)
        self.messages.answer = False
        panel.stop_button.invoke()
        self.assertEqual(self.ports.stops, [])
        for expected in ("node", "41", "3000, 3001", "node server.js"):
            self.assertIn(expected, self.messages.shown[-1])
        self.messages.answer = True
        panel.stop_button.invoke()
        self.wait_ports()
        self.assertEqual(self.ports.stops, [(41, False)])
        self.assertEqual([p for p, _n in self.port_rows(panel)], ["5432", "8080"])
        self.assertIn("Stopped node", self.app.status.get())
        self.assertIn("free", self.app.status.get())

    def test_offers_force_stop_when_the_process_stays(self):
        panel = self.open_ports()
        self.ports.results = [ports.RUNNING, ports.STOPPED]
        self.pick_port(panel, 8080)
        panel.stop_button.invoke()
        self.wait_ports()
        self.assertIn("Force stop", self.messages.shown[-1])
        self.assertEqual(self.ports.stops, [(77, False), (77, True)])

    def test_declined_force_stop_reports_it_is_still_running(self):
        panel = self.open_ports()
        self.ports.results = [ports.RUNNING]
        answers = iter([True, False])
        self.messages.askyesno = lambda *args, **kwargs: next(answers)
        self.pick_port(panel, 8080)
        panel.stop_button.invoke()
        self.wait_ports()
        self.assertEqual(self.ports.stops, [(77, False)])
        self.assertIn("still running", self.app.status.get())

    def test_reports_a_port_that_is_taken_again(self):
        panel = self.open_ports()
        self.ports.respawn = True
        self.pick_port(panel, 8080)
        panel.stop_button.invoke()
        self.wait_ports()
        self.assertIn("8080 is still in use by java", self.app.status.get())

    def test_stop_errors_are_shown(self):
        panel = self.open_ports()
        self.ports.error = ports.StopError("PID 77 now belongs to another process.")
        self.pick_port(panel, 8080)
        panel.stop_button.invoke()
        self.wait_ports()
        self.assertIn("another process", self.messages.shown[-1])

    def test_listing_failure_is_explained_and_refresh_recovers(self):
        panel = self.open_ports()
        self.ports.list_error = OSError("no access")
        panel.refresh_button.invoke()
        self.wait_ports()
        self.assertIn("no access", panel.note.get())
        self.ports.list_error = None
        panel.refresh_button.invoke()
        self.wait_ports()
        self.assertEqual(panel.note.get(), "")

    def test_reload_key_and_delete_key_act_on_the_ports_tab(self):
        panel = self.open_ports()
        self.ports.found = self.ports.found[:1]
        self.app.reload_current()
        self.wait_ports()
        self.assertEqual(len(self.port_rows(panel)), 1)
        self.pick_port(panel, 3000)
        panel.tree.event_generate("<<StopProcess>>")
        self.wait_ports()
        self.assertEqual(self.ports.stops, [(41, False)])

    def test_ports_survive_new_theme_and_text_size(self):
        self.open_ports()
        self.app.port_query.set("80")
        self.pick_port(self.app.ports_panel, 8080)
        self.app.set_appearance(theme="dark")
        self.app.set_appearance(zoom=115)
        self.wait_ports()
        panel = self.app.ports_panel
        self.assertEqual(self.shown_pages(), ["ports"])
        self.assertEqual([p for p, _n in self.port_rows(panel)], ["8080"])
        self.assertEqual(panel.command.get(), "java -jar api.jar")

    def test_ports_page_fits_the_smallest_window(self):
        self.root.deiconify()
        panel = self.open_ports()
        self.pick_port(panel, 8080)
        self.root.geometry("{}x{}".format(*self.root.minsize()))
        self.root.update()
        for widget in (panel.search, panel.refresh_button, panel.admin_button,
                       panel.stop_button):
            self.assertGreaterEqual(widget.winfo_height(), widget.winfo_reqheight())
            bottom = widget.winfo_rooty() + widget.winfo_height()
            self.assertLessEqual(bottom, self.root.winfo_rooty() + self.root.winfo_height())
        self.assertGreater(panel.tree.winfo_height(), self.app.theme.px(80))

    def show_all(self):
        panel = self.open_ports()
        self.admin = self.app.port_admin_source = FakeAdmin()
        panel.admin_button.invoke()
        self.wait_ports()
        return panel

    def test_show_all_reads_a_snapshot_with_administrator_rights(self):
        panel = self.show_all()
        self.assertEqual(self.port_rows(panel), [("3306", "docker-proxy"), ("5432", "postgres")])
        self.assertIn("administrator", panel.note.get())
        panel.refresh_button.invoke()
        self.wait_ports()
        self.assertEqual(len(self.port_rows(panel)), 4)
        self.assertEqual(panel.note.get(), "")

    def test_cancelled_prompt_keeps_the_list(self):
        panel = self.open_ports()
        self.app.port_admin_source = admin = FakeAdmin()
        admin.error = system_ops.Cancelled("no")
        panel.admin_button.invoke()
        self.wait_ports()
        self.assertEqual(len(self.port_rows(panel)), 4)
        self.assertIn("cancelled", self.app.status.get())
        self.assertEqual(self.messages.shown, [])

    def test_stops_another_users_process_through_the_administrator(self):
        panel = self.show_all()
        self.pick_port(panel, 5432)
        self.assertEqual(panel.stop_button.cget("text"), "Stop (admin)")
        panel.stop_button.invoke()
        self.wait_ports()
        self.assertIn("password", self.messages.shown[-1])
        self.assertEqual(self.admin.calls[-1], ("stop", 91, False))
        self.assertEqual(self.ports.stops, [])
        self.assertEqual([p for p, _n in self.port_rows(panel)], ["3306"])
        self.assertIn("5432 is free", self.app.status.get())

    def test_force_stop_through_the_administrator(self):
        panel = self.show_all()
        self.admin.results = [ports.RUNNING, ports.STOPPED]
        self.pick_port(panel, 5432)
        panel.stop_button.invoke()
        self.wait_ports()
        self.assertEqual(self.admin.calls[-2:], [("stop", 91, False), ("stop", 91, True)])

    def test_administrator_refusal_is_shown(self):
        panel = self.show_all()
        self.admin.error = ports.StopError("PID 91 is no longer listening.")
        self.pick_port(panel, 5432)
        panel.stop_button.invoke()
        self.wait_ports()
        self.assertIn("no longer listening", self.messages.shown[-1])

    def test_docker_shows_a_command_to_copy_instead_of_stop(self):
        panel = self.show_all()
        self.pick_port(panel, 3306)
        self.assertTrue(panel.stop_button.instate(["disabled"]))
        self.assertIn("docker ps --filter publish=3306", panel.advice.get())
        self.assertEqual(panel.copy_button.winfo_manager(), "grid")
        panel.copy_button.invoke()
        self.assertEqual(self.root.clipboard_get(), "docker ps --filter publish=3306")
        self.pick_port(panel, 5432)
        self.assertEqual(panel.copy_button.winfo_manager(), "")

    def test_unknown_owner_points_to_show_all(self):
        panel = self.open_ports()
        self.pick_port(panel, 5432)
        self.assertEqual(panel.stop_button.cget("text"), "Stop process")
        self.assertTrue(panel.stop_button.instate(["disabled"]))
        self.assertIn("Show all (admin)", panel.advice.get())

    def test_free_port_wording_when_longer_ports_match(self):
        panel = self.open_ports()
        self.app.port_query.set("300")
        self.root.update()
        self.assertEqual(
            panel.note.get(), "Port 300 is free. The list shows ports containing 300.")

    def settle_window(self):
        end = time.time() + 0.6
        while time.time() < end:
            self.root.update()
            time.sleep(0.02)

    def test_footer_has_small_credit_and_flush_while_about_is_in_the_header(self):
        self.assertEqual(self.app.footer.cget("text"), "Developed by Md Rasel Khan")
        self.assertEqual(str(self.app.footer.cget("style")), "Fine.TLabel")
        self.assertLess(self.app.theme.fine[1], self.app.theme.small[1])
        bar = str(self.app.footer.master)
        self.assertTrue(str(self.app.buttons["Flush DNS"]).startswith(bar + "."))
        self.assertFalse(str(self.app.buttons["About"]).startswith(bar + "."))
        self.app.buttons["About"].invoke()
        self.assertTrue(self.app.about_dialog.window.winfo_exists())
        self.app.about_dialog.close()

    def shown_pages(self):
        return [name for name, page in self.app.pages.items() if page.winfo_manager()]

    def test_starts_on_the_hosts_tab_and_switches(self):
        self.assertEqual(self.shown_pages(), ["hosts"])
        self.assertEqual(
            [tab.cget("text") for tab in self.app.tabs.values()],
            ["Hosts", "Domain tools", "Profiles", "Ports", "Routes"])
        self.app.tabs["domain"].invoke()
        self.assertEqual(self.shown_pages(), ["domain"])
        self.app.tabs["hosts"].invoke()
        self.assertEqual(self.shown_pages(), ["hosts"])

    def test_search_shortcut_returns_to_the_hosts_tab(self):
        self.app.open_lookup()
        self.app.focus_search()
        self.assertEqual(self.shown_pages(), ["hosts"])

    def test_tab_and_lookup_result_survive_new_theme_and_text_size(self):
        panel = self.check("example.test", ["93.184.0.1"])
        self.app.set_appearance(theme="dark")
        self.assertIs(self.app.lookup, panel)
        dark = app.palette.PALETTES["dark"]
        self.assertEqual(
            [str(box.cget("background")) for box in panel.boxes], [dark["surface"]] * 2)
        self.app.set_appearance(zoom=115)
        self.assertEqual(self.shown_pages(), ["domain"])
        panel = self.app.lookup
        self.assertEqual(panel.domain.get(), "example.test")
        self.assertEqual(panel.addresses(), ["93.184.0.1"])
        self.assertIn("dns.example.test", self.answered(panel))
        self.assertIn("example.test", panel.headline.get())

    def test_result_without_server_details_says_to_check_again_after_rebuild(self):
        self.app.dns_servers = self.hang()
        self.app.resolve = lambda host: ["93.184.0.1"]
        panel = self.app.open_lookup()
        panel.domain.set("example.test")
        panel.resolve()
        self.wait_for(lambda: not panel.busy)
        self.app.set_appearance(zoom=115)
        self.assertIn("Resolve again", self.answered(self.app.lookup))

    def about_texts(self, widget):
        for child in widget.winfo_children():
            if "text" in child.keys():
                yield str(child.cget("text"))
            yield from self.about_texts(child)

    def test_about_shows_app_and_developer(self):
        dialog = self.app.open_about()
        shown = " | ".join(self.about_texts(dialog.window))
        for expected in ("NetAide", f"Version {about.VERSION}", "Md Rasel Khan",
                         "mdraselkhanparla@gmail.com", "github.com/raselkhaanlab",
                         "github.com/raselkhaanlab/netaide", "MIT License"):
            self.assertIn(expected, shown)
        dialog.close()

    def test_about_links_open_the_right_addresses(self):
        opened = []
        self.app.open_address = lambda address: opened.append(address) or True
        dialog = self.app.open_about()
        for name in ("email", "github", "source", "issues"):
            dialog.links[name].invoke()
            self.wait_for(lambda: len(opened) and opened[-1])
        deadline = time.time() + 5
        while len(opened) < 4 and time.time() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertEqual(sorted(opened), sorted([
            "mailto:mdraselkhanparla@gmail.com",
            "https://github.com/raselkhaanlab",
            "https://github.com/raselkhaanlab/netaide",
            "https://github.com/raselkhaanlab/netaide/issues",
        ]))
        dialog.close()

    def wait_for(self, condition):
        deadline = time.time() + 5
        while not condition() and time.time() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(condition())

    def test_about_copies_the_address_when_it_cannot_be_opened(self):
        self.app.open_address = lambda address: False
        dialog = self.app.open_about()
        dialog.links["github"].invoke()
        self.wait_for(lambda: dialog.note.get())
        self.assertIn("copied", dialog.note.get())
        self.assertEqual(self.root.clipboard_get(), "https://github.com/raselkhaanlab")
        dialog.close()

    def test_about_copy_email(self):
        dialog = self.app.open_about()
        dialog.copy_email.invoke()
        self.assertEqual(self.root.clipboard_get(), "mdraselkhanparla@gmail.com")
        self.assertIn("copied", dialog.note.get())
        dialog.close()

    def test_about_shows_linkedin_only_when_set(self):
        with mock.patch.object(about, "LINKEDIN", ""):
            dialog = self.app.open_about()
            self.assertNotIn("linkedin", dialog.links)
            dialog.close()
        with mock.patch.object(about, "LINKEDIN", "https://www.linkedin.com/in/example"):
            dialog = self.app.open_about()
            self.assertEqual(dialog.links["linkedin"].cget("text"), "linkedin.com/in/example")
            dialog.close()

    def test_about_opens_once_and_from_settings(self):
        settings = self.app.open_settings()
        settings.controls["about"].invoke()
        first = self.app.about_dialog
        self.assertIs(self.app.open_about(), first)
        self.assertIs(first.window.master, settings.window)
        first.close()
        settings.close()

    def test_mouse_click_selects_suggestion(self):
        self.app.history.record([("add", "10.9.9.9", "db.test"), ("add", "10.8.8.8", "mail.test")])
        dialog = self.app.add_dialog()
        field = dialog.host_field
        field.entry.focus_force()
        self.root.update()
        field.toggle()
        self.root.update()
        y = field.dropdown.row_center(1)
        for event in ("<Button-1>", "<ButtonRelease-1>"):
            field.dropdown.canvas.event_generate(event, x=10, y=y)
            self.root.update()
        self.assertEqual(dialog.host.get(), "db.test")
        dialog.close()

    def test_manual_flush(self):
        self.app.flush()
        self.wait()
        self.assertEqual(self.system.flushes, 1)
        self.assertIn("flushed", self.app.status.get())


if __name__ == "__main__":
    unittest.main()
