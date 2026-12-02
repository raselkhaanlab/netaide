import json
import os
import tempfile
import unittest
from pathlib import Path

from netaide import ports, proxy


class HostTest(unittest.TestCase):
    def test_accepts_names_under_test_and_localhost(self):
        for value, expected in (
            ("app.test", "app.test"),
            ("  App.Test ", "app.test"),
            ("api.shop.localhost", "api.shop.localhost"),
            ("a-1.test", "a-1.test"),
            ("x" * 63 + ".test", "x" * 63 + ".test"),
        ):
            with self.subTest(value=value):
                self.assertEqual(proxy.parse_host(value), expected)

    def test_refuses_every_other_name(self):
        for value in (
            "", "test", "localhost", ".test", "app.test.", "app..test", "app.example.com",
            "app.local", "app.testing", "apptest", "*.test", "-app.test", "app-.test",
            "app_name.test", "app test", "app.test/x", "app.test:8080", "127.0.0.1",
            "ünï.test", "x" * 64 + ".test", ("a" * 60 + ".") * 5 + "test", None, 5,
        ):
            with self.subTest(value=value), self.assertRaises(proxy.ProxyError):
                proxy.parse_host(value)

    def test_the_message_names_the_allowed_endings(self):
        with self.assertRaisesRegex(proxy.ProxyError, r"\.test or \.localhost"):
            proxy.parse_host("app.example.com")


class PortTest(unittest.TestCase):
    def test_accepts_numbers_and_digit_strings(self):
        for value, expected in ((3000, 3000), ("8080", 8080), (" 5173 ", 5173), (65535, 65535),
                                (1, 1), ("03000", 3000)):
            with self.subTest(value=value):
                self.assertEqual(proxy.parse_port(value), expected)

    def test_refuses_anything_else(self):
        for value in (0, 65536, -1, "", "abc", "80a", "3000.5", 3000.5, True, None, "٣٠٠٠",
                      "²", [3000]):
            with self.subTest(value=value), self.assertRaises(proxy.ProxyError):
                proxy.parse_port(value)

    def test_the_proxy_own_ports_cannot_be_a_backend(self):
        for value in (80, 443, "80", "443"):
            with self.subTest(value=value), self.assertRaisesRegex(
                    proxy.ProxyError, "used by the proxy itself"):
                proxy.parse_port(value)


class RouteListTest(unittest.TestCase):
    def test_make_route_normalises_and_defaults_to_enabled(self):
        self.assertEqual(proxy.make_route("App.test", "3000"), proxy.Route("app.test", 3000, True))
        self.assertFalse(proxy.make_route("a.test", 1, enabled=False).enabled)

    def test_routes_stay_sorted_and_a_second_route_for_a_name_is_refused(self):
        routes = proxy.with_route([], proxy.make_route("b.test", 1))
        routes = proxy.with_route(routes, proxy.make_route("a.test", 2))
        self.assertEqual([route.host for route in routes], ["a.test", "b.test"])
        with self.assertRaisesRegex(proxy.ProxyError, "b.test already has a route"):
            proxy.with_route(routes, proxy.make_route("b.test", 3))

    def test_two_names_may_share_a_port(self):
        routes = proxy.with_route([], proxy.make_route("a.test", 3000))
        self.assertEqual(len(proxy.with_route(routes, proxy.make_route("b.test", 3000))), 2)

    def test_editing_replaces_the_old_route_even_when_the_name_changes(self):
        routes = [proxy.make_route("a.test", 1), proxy.make_route("b.test", 2)]
        same = proxy.with_route(routes, proxy.make_route("a.test", 9), replacing="a.test")
        self.assertEqual([(r.host, r.port) for r in same], [("a.test", 9), ("b.test", 2)])
        renamed = proxy.with_route(routes, proxy.make_route("c.test", 1), replacing="a.test")
        self.assertEqual([r.host for r in renamed], ["b.test", "c.test"])
        with self.assertRaises(proxy.ProxyError):
            proxy.with_route(routes, proxy.make_route("b.test", 1), replacing="a.test")

    def test_without_removes_by_name(self):
        routes = [proxy.make_route("a.test", 1), proxy.make_route("b.test", 2)]
        self.assertEqual(proxy.without(routes, "a.test"), [routes[1]])
        self.assertEqual(proxy.without(routes, "z.test"), routes)


class CaddyfileTest(unittest.TestCase):
    PATHS = ("/data/root.crt", "/data/root.key", "/data/store")

    def build(self, routes, **options):
        return proxy.caddyfile(routes, *self.PATHS, **options)

    def test_global_options_keep_the_proxy_private(self):
        text = self.build([])
        for line in ("\tadmin off", "\tskip_install_trust", "\tdefault_bind 127.0.0.1 [::1]",
                     '\tstorage file_system "/data/store"',
                     '\t\t\t\tcert "/data/root.crt"', '\t\t\t\tkey "/data/root.key"'):
            self.assertIn(line + "\n", text)
        self.assertNotIn("auto_https", text)

    def test_each_enabled_route_gets_a_site_with_the_private_authority(self):
        text = self.build([proxy.make_route("app.test", 3000)])
        self.assertIn(
            "\napp.test {\n\ttls {\n\t\tissuer internal {\n\t\t\tca netaide\n\t\t}\n\t}\n"
            "\treverse_proxy 127.0.0.1:3000\n}\n", text)

    def test_disabled_routes_are_left_out_and_the_rest_are_sorted(self):
        text = self.build([
            proxy.make_route("z.test", 1), proxy.make_route("off.test", 2, enabled=False),
            proxy.make_route("a.localhost", 3)])
        self.assertNotIn("off.test", text)
        self.assertLess(text.index("a.localhost {"), text.index("z.test {"))

    def test_no_routes_still_gives_a_valid_global_block(self):
        text = self.build([])
        self.assertTrue(text.startswith("{\n") and text.endswith("}\n"))
        self.assertEqual(text.count("{"), text.count("}"))

    def test_braces_balance_with_routes(self):
        text = self.build([proxy.make_route("a.test", 1), proxy.make_route("b.test", 2)])
        self.assertEqual(text.count("{"), text.count("}"))

    def test_another_https_port_turns_the_redirect_off_and_is_written(self):
        text = self.build([], https_port=8443, http_port=8080)
        self.assertIn("\thttps_port 8443\n", text)
        self.assertIn("\thttp_port 8080\n", text)
        self.assertIn("\tauto_https disable_redirects\n", text)

    def test_a_route_that_was_not_checked_cannot_inject_configuration(self):
        for route in (proxy.Route("app.test {\n\trespond x\n}\nevil.test", 3000),
                      proxy.Route("app.test", "3000\n}"),
                      proxy.Route("app.example.com", 3000)):
            with self.subTest(route=route), self.assertRaises(proxy.ProxyError):
                self.build([route])

    def test_a_folder_name_with_characters_caddy_reads_specially_is_refused(self):
        unsafe = ['/data/a"b', "/data/{env.HOME}", "/data/a\nb"]
        if os.name != "nt":
            unsafe.append("/data/a\\b")
        for path in unsafe:
            with self.subTest(path=path), self.assertRaises(proxy.ProxyError):
                proxy.caddyfile([], path, "/k", "/s")

    def test_windows_folders_are_written_with_forward_slashes(self):
        text = proxy.caddyfile([], Path("C:/Users/me/ca/root.crt"), "/k", "/s")
        self.assertIn('cert "C:/Users/me/ca/root.crt"', text)
        self.assertNotIn("\\", text)


class ConflictTest(unittest.TestCase):
    def listener(self, port, address, pid=100, name="nginx"):
        return ports.Listener(port, address, pid, name=name)

    def test_a_program_on_a_proxy_port_that_reaches_loopback_is_a_conflict(self):
        taken = [self.listener(443, "0.0.0.0"), self.listener(80, "127.0.0.1"),
                 self.listener(443, "::"), self.listener(80, "::1"),
                 self.listener(443, "192.168.1.5, 127.0.0.1")]
        self.assertEqual(proxy.conflicts(taken), taken)

    def test_other_ports_and_other_addresses_are_not(self):
        free = [self.listener(8080, "0.0.0.0"), self.listener(443, "192.168.1.5"),
                self.listener(80, "10.0.0.2, fe80::1")]
        self.assertEqual(proxy.conflicts(free), [])

    def test_an_owner_that_cannot_be_seen_is_still_a_conflict(self):
        hidden = self.listener(443, "0.0.0.0", pid=None, name="")
        self.assertEqual(proxy.conflicts([hidden]), [hidden])

    def test_the_proxy_own_process_is_not_a_conflict(self):
        own, other = self.listener(443, "127.0.0.1", pid=7), self.listener(80, "0.0.0.0", pid=8)
        self.assertEqual(proxy.conflicts([own, other], own_pids=(7,)), [other])
        hidden = self.listener(443, "0.0.0.0", pid=None)
        self.assertEqual(proxy.conflicts([hidden], own_pids=(7,)), [hidden])

    def test_custom_ports_can_be_asked_for(self):
        found = self.listener(8443, "127.0.0.1")
        self.assertEqual(proxy.conflicts([found], wanted=(8443,)), [found])


class StoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "data" / "routes.json"
        self.store = proxy.RouteStore(self.path)

    def test_saved_routes_come_back_sorted_and_the_folder_is_created(self):
        routes = [proxy.make_route("b.test", 2, enabled=False), proxy.make_route("a.test", 1)]
        self.store.save(routes)
        self.assertEqual(self.store.load(), sorted(routes, key=lambda route: route.host))
        self.assertEqual(json.loads(self.path.read_text())["version"], 1)
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["routes.json"])

    def test_a_missing_or_unreadable_file_means_no_routes(self):
        self.assertEqual(self.store.load(), [])
        self.path.parent.mkdir(parents=True)
        for text in ("", "not json", "[]", '{"routes": 5}', '{"routes": null}', "null"):
            with self.subTest(text=text):
                self.path.write_text(text)
                self.assertEqual(self.store.load(), [])

    def test_bad_and_repeated_rows_are_skipped_and_the_good_ones_kept(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"routes": [
            {"host": "a.test", "port": 1},
            {"host": "evil.example.com", "port": 2},
            {"host": "b.test", "port": 443},
            {"host": "a.test", "port": 9},
            {"host": "c.test"},
            "x",
            None,
            {"host": "d.localhost", "port": "4000", "enabled": False},
        ]}))
        self.assertEqual(self.store.load(), [
            proxy.Route("a.test", 1, True), proxy.Route("d.localhost", 4000, False)])

    def test_saving_again_replaces_the_file(self):
        self.store.save([proxy.make_route("a.test", 1)])
        self.store.save([proxy.make_route("b.test", 2)])
        self.assertEqual([route.host for route in self.store.load()], ["b.test"])
