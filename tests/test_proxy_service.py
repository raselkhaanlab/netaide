import json
import os
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import psutil

from netaide import ports, proxy, proxy_ca, proxy_service

FAKE = Path(__file__).resolve().parent / "fake_caddy.py"
ROUTES = [proxy.make_route("app.test", 3000), proxy.make_route("off.test", 1, enabled=False)]


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def fake_command(args):
    return [sys.executable, str(FAKE), *args]


class ReasonTest(unittest.TestCase):
    def test_takes_the_last_error_message_of_the_json_log(self):
        log = "\n".join([
            json.dumps({"level": "error", "msg": "first"}),
            json.dumps({"level": "info", "msg": "later info"}),
            json.dumps({"level": "error", "msg": "the real one"}),
            json.dumps({"level": "info", "msg": "after"}),
        ])
        self.assertEqual(proxy_service.reason(log), "the real one")

    def test_falls_back_to_the_last_line_or_a_plain_statement(self):
        self.assertEqual(proxy_service.reason("one\nsecond line\n"), "second line")
        self.assertEqual(proxy_service.reason(""), "It printed nothing.")
        self.assertEqual(proxy_service.reason("[1, 2]\n"), "[1, 2]")

    def test_explains_permission_denied(self):
        text = proxy_service.reason(json.dumps(
            {"level": "error", "msg": "listen tcp :443: bind: permission denied"}))
        self.assertIn("Ports below 1024", text)

    def test_is_cut_to_a_readable_length(self):
        self.assertEqual(len(proxy_service.reason("x" * 5000)), proxy_service.LOG_TAIL)


class ServiceCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "proxy"
        self.http, self.https = free_port(), free_port()
        self.busy = []
        self.service = self.make()
        self.addCleanup(self.service.stop)

    def make(self, **options):
        return proxy_service.Proxy(
            self.folder, "unused", self.http, self.https, command=fake_command,
            listeners=lambda: self.busy, **options)

    def mode(self, value):
        patcher = mock.patch.dict(os.environ, {"FAKE_CADDY": value})
        patcher.start()
        self.addCleanup(patcher.stop)

    def closed(self, port):
        for _ in range(50):
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) != 0:
                    return True
            time.sleep(0.1)
        return False


class StartStopTest(ServiceCase):
    def test_start_runs_the_program_with_a_config_a_root_and_a_pid_file(self):
        pid = self.service.start(ROUTES)
        layout = self.service.layout
        self.assertTrue(self.service.running())
        self.assertTrue(psutil.pid_exists(pid))
        text = layout.caddyfile.read_text()
        self.assertIn("app.test {", text)
        self.assertNotIn("off.test", text)
        self.assertIn(f"https_port {self.https}", text)
        self.assertTrue(proxy_ca.certificate_path(layout.ca).exists())
        self.assertEqual(json.loads(layout.pidfile.read_text())["pid"], pid)
        self.assertTrue(layout.log.exists())

    def test_the_program_gets_its_own_data_and_config_folders(self):
        self.service.start(ROUTES)
        layout = self.service.layout
        for verb in ("validate", "run"):
            seen = json.loads((layout.work / f"env-{verb}.json").read_text())
            self.assertEqual(seen, {"XDG_DATA_HOME": str(layout.xdg / "data"),
                                    "XDG_CONFIG_HOME": str(layout.xdg / "config")})

    def test_stop_ends_the_program_and_removes_the_pid_file(self):
        pid = self.service.start(ROUTES)
        self.assertTrue(self.service.stop())
        self.assertFalse(self.service.running())
        self.assertFalse(self.service.layout.pidfile.exists())
        self.assertTrue(self.closed(self.https))
        self.assertFalse(psutil.pid_exists(pid) and
                         psutil.Process(pid).status() != psutil.STATUS_ZOMBIE)

    def test_stop_with_nothing_running_says_so_and_is_safe_twice(self):
        self.assertFalse(self.service.stop())
        self.service.start(ROUTES)
        self.assertTrue(self.service.stop())
        self.assertFalse(self.service.stop())

    def test_a_second_start_is_refused(self):
        self.service.start(ROUTES)
        with self.assertRaisesRegex(proxy_service.ProxyServiceError, "already running"):
            self.service.start(ROUTES)

    def test_restart_replaces_the_program_and_keeps_the_same_root(self):
        first = self.service.start(ROUTES)
        root = proxy_ca.certificate_path(self.service.layout.ca).read_bytes()
        second = self.service.restart([proxy.make_route("b.test", 1)])
        self.assertNotEqual(first, second)
        self.assertTrue(self.service.running())
        self.assertIn("b.test {", self.service.layout.caddyfile.read_text())
        self.assertEqual(proxy_ca.certificate_path(self.service.layout.ca).read_bytes(), root)

    def test_a_new_service_object_finds_and_stops_the_program_of_the_old_one(self):
        pid = self.service.start(ROUTES)
        later = self.make()
        self.assertTrue(later.running())
        self.assertTrue(later.stop())
        self.assertTrue(self.closed(self.https))
        self.assertFalse(psutil.pid_exists(pid) and
                         psutil.Process(pid).status() != psutil.STATUS_ZOMBIE)


class RefusalTest(ServiceCase):
    def assertNothingStarted(self):
        self.assertFalse(self.service.running())
        self.assertFalse(self.service.layout.pidfile.exists())
        self.assertTrue(self.closed(self.https))

    def test_with_no_enabled_route_nothing_starts(self):
        for routes in ([], [proxy.make_route("a.test", 1, enabled=False)]):
            with self.subTest(routes=routes), self.assertRaisesRegex(
                    proxy_service.ProxyServiceError, "at least one route"):
                self.service.start(routes)
        self.assertNothingStarted()

    def test_a_program_on_a_needed_port_stops_the_start_and_is_named(self):
        holder = ports.Listener(self.https, "0.0.0.0", 4242, name="nginx")
        self.busy = [holder, ports.Listener(self.https + 1, "0.0.0.0", 1, name="other")]
        with self.assertRaises(proxy_service.PortsBusy) as caught:
            self.service.start(ROUTES)
        self.assertEqual(caught.exception.listeners, [holder])
        self.assertFalse(self.service.layout.caddyfile.exists())
        self.assertNothingStarted()

    def test_the_http_port_is_checked_too(self):
        self.busy = [ports.Listener(self.http, "127.0.0.1", None)]
        with self.assertRaises(proxy_service.PortsBusy):
            self.service.start(ROUTES)

    def test_a_configuration_the_program_refuses_is_reported(self):
        self.mode("refuse")
        with self.assertRaisesRegex(
                proxy_service.ProxyServiceError, "refused: unknown directive 'bogus'"):
            self.service.start(ROUTES)
        self.assertNothingStarted()

    def test_a_program_that_stops_at_once_is_reported_with_its_reason(self):
        self.mode("crash")
        with self.assertRaisesRegex(
                proxy_service.ProxyServiceError, "stopped at once.*bind: permission denied"):
            self.service.start(ROUTES)
        self.assertNothingStarted()

    def test_a_program_that_dies_while_another_holds_the_port_is_not_reported_as_started(self):
        self.mode("late-crash")
        with socket.create_server(("127.0.0.1", self.https)) as holder:
            holder.listen()
            with self.assertRaisesRegex(proxy_service.ProxyServiceError, "address already in use"):
                self.service.start([proxy.make_route("a.test", 3000)])
        self.assertFalse(self.service.running())
        self.assertFalse(self.service.layout.pidfile.exists())

    def test_a_program_that_never_listens_is_ended(self):
        self.mode("silent")
        slow = self.make(wait=1)
        with self.assertRaisesRegex(proxy_service.ProxyServiceError, "in time"):
            slow.start(ROUTES)
        self.assertFalse(slow.running())
        self.assertFalse(slow.layout.pidfile.exists())
        child = slow._child
        self.assertIsNotNone(child.poll())

    def test_a_program_that_cannot_be_run_is_reported(self):
        missing = proxy_service.Proxy(
            self.folder, "unused", self.http, self.https,
            command=lambda args: [str(self.folder / "nothing-here"), *args],
            listeners=lambda: [])
        with self.assertRaisesRegex(proxy_service.ProxyServiceError, "could not be run"):
            missing.start(ROUTES)

    def test_a_damaged_root_stops_the_start_and_is_left_alone(self):
        layout = self.service.layout
        proxy_ca.create_root(layout.ca)
        proxy_ca.certificate_path(layout.ca).write_bytes(b"garbage")
        with self.assertRaisesRegex(proxy_service.ProxyServiceError, "cannot be read"):
            self.service.start(ROUTES)
        self.assertEqual(proxy_ca.certificate_path(layout.ca).read_bytes(), b"garbage")
        self.assertNothingStarted()

    def test_a_route_that_was_not_checked_stops_the_start(self):
        with self.assertRaises(proxy_service.ProxyServiceError):
            self.service.start([proxy.Route("app.example.com", 3000)])
        self.assertNothingStarted()


class IdentityTest(ServiceCase):
    def write_pid(self, pid, started):
        self.service.layout.work.mkdir(parents=True)
        self.service.layout.pidfile.write_text(json.dumps({"pid": pid, "started": started}))

    def test_a_process_that_is_not_this_program_is_never_taken_for_it(self):
        mine = psutil.Process(os.getpid())
        self.write_pid(mine.pid, mine.create_time())
        self.assertFalse(self.service.running())
        self.assertFalse(self.service.stop())
        self.assertTrue(mine.is_running())
        self.assertFalse(self.service.layout.pidfile.exists())

    def test_a_reused_process_number_is_never_taken_for_it(self):
        self.service.start(ROUTES)
        pid = json.loads(self.service.layout.pidfile.read_text())["pid"]
        self.service.layout.pidfile.write_text(json.dumps({"pid": pid, "started": 1.0}))
        later = self.make()
        self.assertFalse(later.running())
        self.assertFalse(later.stop())
        self.assertTrue(psutil.Process(pid).is_running())
        self.service.layout.pidfile.write_text(json.dumps(
            {"pid": pid, "started": psutil.Process(pid).create_time()}))

    def test_a_damaged_pid_file_means_not_running(self):
        for text in ("", "not json", "[]", '{"pid": "x"}', '{"pid": 1}', "null"):
            with self.subTest(text=text):
                self.service.layout.work.mkdir(parents=True, exist_ok=True)
                self.service.layout.pidfile.write_text(text)
                self.assertFalse(self.service.running())

    def test_a_program_that_ended_by_itself_is_not_running(self):
        self.service.start(ROUTES)
        psutil.Process(self.service._child.pid).kill()
        self.service._child.wait(10)
        self.assertFalse(self.service.running())
        self.service.start(ROUTES)
        self.assertTrue(self.service.running())
