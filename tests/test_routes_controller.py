import platform
import struct
import tempfile
import unittest
from pathlib import Path

from netaide import browser_trust, executables, proxy, proxy_ca, proxy_service, system_ops
from netaide import routes_controller as rc

HOST_ARCH = executables.PROCESSORS[platform.machine().lower()]
OTHER_ARCH = "arm64" if HOST_ARCH == "amd64" else "amd64"
MACHINES = {"amd64": 62, "arm64": 183}


def elf(arch):
    head = bytearray(64)
    head[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<H", head, 18, MACHINES[arch])
    return bytes(head)


class FakeService:
    def __init__(self, folder):
        self.layout = proxy_service.Layout(folder)
        self.is_running = False
        self.calls = []

    def running(self):
        return self.is_running

    def start(self, routes):
        self.calls.append(("start", routes))
        self.is_running = True
        return 1234

    def restart(self, routes):
        self.calls.append(("restart", routes))
        return 1235

    def stop(self):
        self.calls.append(("stop",))
        self.is_running = False
        return True


class FakeAdmin:
    def __init__(self, raises=None):
        self.calls = []
        self.raises = raises

    def install(self, certificate, fingerprint):
        self.calls.append((Path(certificate).name, fingerprint))
        if self.raises:
            raise self.raises

    def remove(self, certificate, fingerprint):
        self.calls.append(("remove", Path(certificate).name, fingerprint))
        if self.raises:
            raise self.raises


class FakeBrowser:
    def __init__(self, supported=True, available=True, trusted=True, results=None, raises=None):
        self._supported, self._available = supported, available
        self.trusted = trusted
        self.results = results
        self.raises = raises
        self.installed = []

    def supported(self):
        return self._supported

    def available(self):
        return self._supported and self._available

    def status(self, certificate):
        store = browser_trust.Store(Path("/profile"), "firefox")
        return [(store, self.trusted)]

    def remove_all(self):
        self.removed = getattr(self, "removed", 0) + 1
        if self.raises:
            raise self.raises
        return self.results if self.results is not None else [
            browser_trust.Result(browser_trust.Store(Path("/profile"), "firefox"), True)]

    def install(self, certificate):
        self.installed.append(certificate)
        if self.raises:
            raise self.raises
        return self.results if self.results is not None else [
            browser_trust.Result(browser_trust.Store(Path("/profile"), "firefox"), True)]


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.service = FakeService(self.folder / "proxy")
        self.admin = FakeAdmin()
        self.browser = FakeBrowser()
        self.system_trusted = False
        self.program = self.folder / "caddy"
        self.program.write_bytes(elf(HOST_ARCH))
        self.controller = self.make()

    def make(self, **options):
        options = {"caddy": self.program, "service": self.service, "admin_trust": self.admin,
                   "browser": self.browser, "trusted": lambda path, platform: self.system_trusted,
                   **options}
        return rc.RoutesController(self.folder / "proxy", "linux", **options)


class RemoveSetupTest(Case):
    def made(self):
        self.controller.set_up()
        self.controller.add("a.test", 3000)
        layout = self.service.layout
        layout.work.mkdir(parents=True, exist_ok=True)
        (layout.work / "caddy.log").write_text("log")
        return layout

    def test_everything_made_is_taken_away_and_the_routes_stay(self):
        layout = self.made()
        fingerprint = proxy_ca.fingerprint(proxy_ca.load_root(layout.ca))
        self.service.is_running = True
        steps = self.controller.remove_setup()
        self.assertTrue(all(step.ok for step in steps), steps)
        self.assertEqual([step.name for step in steps],
                         ["Proxy", "System trust", "Browser trust", "Certificate"])
        self.assertEqual(self.admin.calls[-1], ("remove", "root.crt", fingerprint))
        self.assertEqual(self.browser.removed, 1)
        self.assertEqual(self.service.calls[-1], ("stop",))
        self.assertFalse(layout.ca.exists())
        self.assertFalse(layout.work.exists())
        self.assertEqual([r.host for r in self.controller.routes()], ["a.test"])

    def test_a_cancelled_password_keeps_the_certificate_so_it_can_be_tried_again(self):
        layout = self.made()
        self.admin.raises = system_ops.Cancelled("Administrator prompt was cancelled.")
        steps = self.controller.remove_setup()
        failed = [step for step in steps if not step.ok]
        self.assertEqual([step.name for step in failed], ["System trust", "Certificate"])
        self.assertTrue(all(step.cancelled for step in failed))
        self.assertTrue(proxy_ca.certificate_path(layout.ca).exists())
        self.assertTrue(proxy_ca.key_path(layout.ca).exists())
        self.assertEqual(self.browser.removed, 1)

    def test_a_failed_system_removal_keeps_the_certificate(self):
        layout = self.made()
        self.admin.raises = system_ops.SystemOpError("no tool")
        steps = self.controller.remove_setup()
        self.assertFalse(next(s for s in steps if s.name == "System trust").ok)
        self.assertTrue(proxy_ca.key_path(layout.ca).exists())

    def test_a_browser_that_cannot_be_cleaned_is_reported_but_the_files_still_go(self):
        layout = self.made()
        self.browser.raises = browser_trust.BrowserTrustError("certutil failed")
        steps = self.controller.remove_setup()
        self.assertEqual([step.name for step in steps if not step.ok], ["Browser trust"])
        self.assertFalse(layout.ca.exists())

    def test_a_missing_browser_tool_says_how_to_get_it(self):
        self.made()
        self.controller = self.make(browser=FakeBrowser(available=False))
        step = next(s for s in self.controller.remove_setup() if s.name == "Browser trust")
        self.assertFalse(step.ok)
        self.assertEqual(step.message, browser_trust.INSTALL_HINT)

    def test_without_a_certificate_nothing_asks_for_a_password(self):
        steps = self.controller.remove_setup()
        self.assertTrue(all(step.ok for step in steps), steps)
        self.assertEqual(self.admin.calls, [])

    def test_a_proxy_that_will_not_stop_leaves_everything_alone(self):
        layout = self.made()

        def refuse():
            raise proxy_service.ProxyServiceError("It did not stop.")
        self.service.stop = refuse
        steps = self.controller.remove_setup()
        self.assertEqual([(s.name, s.ok) for s in steps], [("Proxy", False)])
        self.assertTrue(proxy_ca.key_path(layout.ca).exists())
        self.assertEqual(self.admin.calls[-1][0], "root.crt")

    def test_removing_twice_is_harmless(self):
        self.made()
        self.controller.remove_setup()
        again = self.controller.remove_setup()
        self.assertTrue(all(step.ok for step in again), again)


class CandidatesTest(unittest.TestCase):
    def test_a_source_run_looks_in_the_package_folder_then_the_build_folder(self):
        root = Path("/src/netaide")
        self.assertEqual(
            rc.caddy_candidates("linux", False, source_root=root),
            [rc.INSTALLED_CADDY, root / "build/caddy/caddy"])
        self.assertEqual(rc.caddy_candidates("darwin", False, source_root=root),
                         [root / "build/caddy/caddy"])
        self.assertEqual(rc.caddy_candidates("win32", False, source_root=root),
                         [root / "build/caddy/caddy.exe"])

    def test_a_packaged_app_looks_next_to_itself_and_in_the_macos_resources(self):
        found = rc.caddy_candidates("darwin", True, "/Apps/NetAide.app/Contents/MacOS/NetAide")
        self.assertEqual(found, [Path("/Apps/NetAide.app/Contents/MacOS/caddy"),
                                 Path("/Apps/NetAide.app/Contents/Resources/caddy")])
        self.assertEqual(rc.caddy_candidates("win32", True, "C:/NetAide/NetAide.exe")[0].name,
                         "caddy.exe")

    def test_the_first_file_that_exists_is_used(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        second = Path(folder.name, "b")
        second.write_bytes(b"x")
        self.assertEqual(rc.find_caddy([Path(folder.name, "a"), second]), second)
        self.assertIsNone(rc.find_caddy([Path(folder.name, "a")]))
        self.assertIsNone(rc.find_caddy([]))


class RouteListTest(Case):
    def test_routes_are_saved_for_the_next_start(self):
        self.controller.add("App.test", "3000")
        self.controller.add("api.localhost", 8080)
        again = self.make()
        self.assertEqual([(r.host, r.port, r.enabled) for r in again.routes()],
                         [("api.localhost", 8080, True), ("app.test", 3000, True)])

    def test_a_second_route_for_a_name_and_a_bad_name_are_refused(self):
        self.controller.add("app.test", 3000)
        for host, port in (("app.test", 1), ("evil.example.com", 1), ("b.test", 443)):
            with self.subTest(host=host, port=port), self.assertRaises(proxy.ProxyError):
                self.controller.add(host, port)
        self.assertEqual(len(self.controller.routes()), 1)

    def test_update_can_rename_and_change_the_port(self):
        self.controller.add("a.test", 1)
        self.controller.update("a.test", "b.test", 2, enabled=False)
        self.assertEqual([(r.host, r.port, r.enabled) for r in self.controller.routes()],
                         [("b.test", 2, False)])

    def test_remove_and_switching_on_and_off(self):
        self.controller.add("a.test", 1)
        self.controller.add("b.test", 2)
        self.controller.set_enabled("a.test", False)
        self.assertEqual([r.enabled for r in self.controller.routes()], [False, True])
        self.controller.remove("a.test")
        self.assertEqual([r.host for r in self.controller.routes()], ["b.test"])
        with self.assertRaisesRegex(proxy.ProxyError, "no route for z.test"):
            self.controller.set_enabled("z.test", True)


class ProgramTest(Case):
    def test_a_program_made_for_this_system_is_fine(self):
        self.assertEqual(self.controller.program_problem(), "")

    def test_a_missing_program_is_named(self):
        self.assertEqual(self.make(caddy=None).program_problem(), rc.NO_PROGRAM)

    def test_a_program_for_another_processor_is_refused(self):
        self.program.write_bytes(elf(OTHER_ARCH))
        self.assertIn("cannot run here", self.controller.program_problem())

    def test_start_does_not_try_a_program_that_cannot_run(self):
        self.program.write_bytes(b"#!/bin/sh\n")
        self.controller.add("a.test", 1)
        with self.assertRaisesRegex(proxy_service.ProxyServiceError, "cannot run here"):
            self.controller.start()
        self.assertEqual(self.service.calls, [])

    def test_start_gives_the_service_the_saved_routes(self):
        self.controller.add("a.test", 1)
        self.assertEqual(self.controller.start(), 1234)
        self.assertEqual(self.service.calls[0][0], "start")
        self.assertEqual([r.host for r in self.service.calls[0][1]], ["a.test"])
        self.assertTrue(self.controller.running())
        self.assertTrue(self.controller.stop())


class ApplyTest(Case):
    def test_nothing_changes_when_the_proxy_is_not_running(self):
        self.controller.add("a.test", 1)
        self.assertFalse(self.controller.apply())
        self.assertEqual(self.service.calls, [])

    def test_a_running_proxy_restarts_with_the_new_routes(self):
        self.controller.add("a.test", 1)
        self.service.is_running = True
        self.controller.add("b.test", 2)
        self.assertTrue(self.controller.apply())
        kind, routes = self.service.calls[0]
        self.assertEqual((kind, [r.host for r in routes]), ("restart", ["a.test", "b.test"]))

    def test_a_running_proxy_stops_when_every_route_is_off(self):
        self.controller.add("a.test", 1)
        self.service.is_running = True
        self.controller.set_enabled("a.test", False)
        self.assertTrue(self.controller.apply())
        self.assertEqual(self.service.calls, [("stop",)])


class HostsPlanTest(Case):
    BASE = "127.0.0.1 localhost\n"

    def test_both_loopback_addresses_are_added_for_each_enabled_test_route(self):
        self.controller.add("app.test", 1)
        self.controller.add("api.localhost", 2)
        self.controller.add("off.test", 3)
        self.controller.set_enabled("off.test", False)
        plan = self.controller.hosts_plan(self.BASE)
        self.assertEqual(plan.added, ("app.test",))
        self.assertEqual(plan.text, self.BASE + "127.0.0.1\tapp.test\n::1\tapp.test\n")
        self.assertTrue(plan.changed)
        self.assertEqual(plan.conflicts, ())

    def test_a_name_that_is_already_there_is_left_alone(self):
        self.controller.add("app.test", 1)
        have = self.BASE + "127.0.0.1 app.test\n::1 app.test\n"
        plan = self.controller.hosts_plan(have)
        self.assertEqual((plan.text, plan.added, plan.changed), (have, (), False))

    def test_only_the_missing_address_is_added(self):
        self.controller.add("app.test", 1)
        plan = self.controller.hosts_plan(self.BASE + "127.0.0.1 app.test\n")
        self.assertEqual(plan.text, self.BASE + "127.0.0.1 app.test\n::1\tapp.test\n")

    def test_a_name_that_points_elsewhere_is_reported_and_never_changed(self):
        self.controller.add("app.test", 1)
        self.controller.add("b.test", 2)
        have = self.BASE + "10.0.0.5 app.test\n"
        plan = self.controller.hosts_plan(have)
        self.assertEqual(plan.conflicts, ("app.test",))
        self.assertEqual(plan.added, ("b.test",))
        self.assertIn("10.0.0.5 app.test\n", plan.text)
        self.assertNotIn("127.0.0.1 app.test", plan.text)

    def test_applying_the_plan_twice_changes_nothing_more(self):
        self.controller.add("app.test", 1)
        first = self.controller.hosts_plan(self.BASE)
        self.assertFalse(self.controller.hosts_plan(first.text).changed)

    def test_a_file_without_a_final_newline_stays_valid(self):
        self.controller.add("app.test", 1)
        plan = self.controller.hosts_plan("127.0.0.1 localhost")
        self.assertEqual(plan.text, "127.0.0.1 localhost\n127.0.0.1\tapp.test\n::1\tapp.test\n")

    def test_no_routes_means_no_change(self):
        self.assertEqual(self.controller.hosts_plan(self.BASE).text, self.BASE)


class SetUpTest(Case):
    def names(self, steps):
        return [(step.name, step.ok) for step in steps]

    def test_everything_is_done_in_order_and_the_root_is_made(self):
        steps = self.controller.set_up()
        self.assertEqual(self.names(steps), [
            ("Certificate", True), ("System trust", True), ("Browser trust", True)])
        self.assertTrue(self.controller.certificate_path.exists())
        root = proxy_ca.load_root(self.service.layout.ca)
        self.assertEqual(self.admin.calls, [("root.crt", proxy_ca.fingerprint(root))])
        self.assertEqual(len(self.browser.installed), 1)

    def test_a_system_that_already_trusts_it_is_not_asked_again(self):
        self.system_trusted = True
        steps = self.controller.set_up()
        self.assertEqual(self.admin.calls, [])
        self.assertEqual(steps[1].message, "Already trusted.")

    def test_a_second_setup_keeps_the_same_root(self):
        self.controller.set_up()
        first = self.controller.certificate_path.read_bytes()
        self.controller.set_up()
        self.assertEqual(self.controller.certificate_path.read_bytes(), first)

    def test_a_cancelled_prompt_still_trusts_the_browsers(self):
        self.admin.raises = system_ops.Cancelled("Administrator prompt was cancelled.")
        steps = self.controller.set_up()
        self.assertEqual(self.names(steps), [
            ("Certificate", True), ("System trust", False), ("Browser trust", True)])
        self.assertTrue(steps[1].cancelled)
        self.assertEqual(len(self.browser.installed), 1)

    def test_a_failed_system_step_is_reported_with_its_reason(self):
        self.admin.raises = system_ops.SystemOpError("no tool")
        steps = self.controller.set_up()
        self.assertEqual((steps[1].ok, steps[1].message, steps[1].cancelled),
                         (False, "no tool", False))

    def test_a_damaged_root_stops_everything_else(self):
        self.controller.set_up()
        self.admin.calls.clear()
        self.controller.certificate_path.write_bytes(b"garbage")
        steps = self.controller.set_up()
        self.assertEqual(self.names(steps), [("Certificate", False)])
        self.assertEqual(self.admin.calls, [])

    def test_browser_problems_are_named_per_profile(self):
        store = browser_trust.Store(Path("/profile"), "firefox")
        self.browser.results = [browser_trust.Result(store, False, "locked")]
        step = self.controller.set_up()[2]
        self.assertFalse(step.ok)
        self.assertIn("Firefox (profile): locked", step.message)

    def test_a_missing_tool_tells_what_to_install(self):
        self.browser.raises = browser_trust.BrowserTrustError(browser_trust.INSTALL_HINT)
        step = self.controller.set_up()[2]
        self.assertFalse(step.ok)
        self.assertIn("libnss3-tools", step.message)

    def test_no_browser_profile_is_not_a_failure(self):
        self.browser.results = []
        step = self.controller.set_up()[2]
        self.assertTrue(step.ok)
        self.assertIn("No Chrome or Firefox", step.message)

    def test_systems_whose_browsers_use_the_system_list_need_no_browser_step(self):
        self.browser._supported = False
        step = self.controller.set_up()[2]
        self.assertTrue(step.ok)
        self.assertEqual(self.browser.installed, [])


class StatusTest(Case):
    def test_a_fresh_install_has_nothing_set_up(self):
        status = self.controller.status()
        self.assertEqual((status.certificate, status.system_trusted, status.browsers,
                          status.running, status.routes), ("missing", False, (), False, ()))
        self.assertEqual(status.program_problem, "")

    def test_after_setup_everything_is_trusted(self):
        self.controller.set_up()
        self.system_trusted = True
        status = self.controller.status()
        self.assertEqual((status.certificate, status.system_trusted), ("ok", True))
        self.assertEqual(status.browsers, (("Firefox (profile)", True),))
        self.assertTrue(status.browsers_trusted)

    def test_an_untrusted_browser_store_shows_up(self):
        self.controller.set_up()
        self.browser.trusted = False
        self.assertFalse(self.controller.status().browsers_trusted)

    def test_a_damaged_root_is_a_problem_with_its_text(self):
        self.controller.set_up()
        self.controller.certificate_path.write_bytes(b"garbage")
        status = self.controller.status()
        self.assertEqual(status.certificate, "problem")
        self.assertIn("cannot be read", status.certificate_problem)
        self.assertFalse(status.system_trusted)
        self.assertEqual(status.browsers, ())

    def test_missing_hosts_entries_and_conflicts_are_listed(self):
        self.controller.add("app.test", 1)
        self.controller.add("b.test", 2)
        status = self.controller.status("10.0.0.5 b.test\n")
        self.assertEqual((status.hosts_missing, status.hosts_conflicts), (("app.test",),
                                                                          ("b.test",)))

    def test_the_browser_tool_flags_follow_the_system(self):
        self.browser._available = False
        status = self.controller.status()
        self.assertEqual((status.browsers_supported, status.browsers_tool), (True, False))
        self.browser._supported = False
        status = self.controller.status()
        self.assertEqual((status.browsers_supported, status.browsers_tool), (False, False))

    def test_running_follows_the_service(self):
        self.service.is_running = True
        self.assertTrue(self.controller.status().running)
