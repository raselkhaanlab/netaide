import socket
import tempfile
import unittest
from pathlib import Path

from hosts_manager import history, hosts_core, resolver


def answers(*addresses):
    def fake(host, port, *args, **kwargs):
        return [
            (socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "",
             (ip, 0, 0, 0) if ":" in ip else (ip, 0))
            for ip in addresses
        ]

    return fake


def failing(error):
    def fake(*args, **kwargs):
        raise error

    return fake


class ExtractHostTest(unittest.TestCase):
    def test_accepts_names_and_addresses_people_paste(self):
        for typed, expected in (
            ("example.com", "example.com"),
            ("  Example.COM.  ", "example.com"),
            ("https://www.example.com/path?q=1#x", "www.example.com"),
            ("http://user:secret@example.com:8080/", "example.com"),
            ("example.com:443", "example.com"),
            ("example.com/path", "example.com"),
            ("localhost", "localhost"),
            ("bücher.example", "xn--bcher-kva.example"),
        ):
            with self.subTest(typed=typed):
                self.assertEqual(resolver.extract_host(typed), expected)

    def test_explains_what_it_cannot_look_up(self):
        for typed, words in (
            ("", "Enter a domain"),
            ("   ", "Enter a domain"),
            ("10.0.0.1", "already an IP address"),
            ("http://[::1]:80/", "already an IP address"),
            ("two words", "not a valid domain"),
            ("-bad.example", "not a valid domain"),
            ("a..b", "not a valid domain"),
            ("https:///nohost", "not a valid domain"),
        ):
            with self.subTest(typed=typed), self.assertRaisesRegex(resolver.LookupFailed, words):
                resolver.extract_host(typed)


class LookupTest(unittest.TestCase):
    def test_keeps_the_system_order_without_repeats(self):
        result = resolver.lookup(
            "a.test", getaddrinfo=answers("2001:db8::1", "10.0.0.2", "10.0.0.1", "10.0.0.2"))
        self.assertEqual(result, ["2001:db8::1", "10.0.0.2", "10.0.0.1"])

    def test_asks_the_system_resolver_for_both_families(self):
        seen = []

        def spy(*args, **kwargs):
            seen.append((args, kwargs))
            return answers("10.0.0.1")("a", None)

        resolver.lookup("a.test", getaddrinfo=spy)
        self.assertEqual(seen, [(("a.test", None), {"type": socket.SOCK_STREAM})])

    def test_real_system_resolver_answers_for_localhost(self):
        self.assertTrue(set(resolver.lookup("localhost")) & {"127.0.0.1", "::1"})

    def test_failures_are_explained(self):
        for error, words in (
            (socket.gaierror(socket.EAI_NONAME, "x"), "No address"),
            (socket.gaierror(socket.EAI_AGAIN, "x"), "did not answer"),
            (socket.gaierror(-999, "odd failure"), "odd failure"),
            (OSError("network down"), "network down"),
            (UnicodeError("label too long"), "label too long"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(resolver.LookupFailed, words):
                resolver.lookup("a.test", getaddrinfo=failing(error))


class SourceTest(unittest.TestCase):
    def source(self, text, addresses, host="a.test"):
        return resolver.source(hosts_core.HostsDocument(text), host, addresses)

    def test_dns_when_the_hosts_file_does_not_list_the_name(self):
        self.assertEqual(self.source("10.0.0.1 other.test\n", ["10.0.0.1"])[0], "DNS")

    def test_hosts_file_ignoring_case_and_address_spelling(self):
        self.assertEqual(self.source("0:0::5 A.TEST\n", ["::5"])[0], "Hosts file")

    def test_blocked(self):
        self.assertEqual(
            self.source("0.0.0.0 a.test\n:: a.test\n", ["0.0.0.0", "::"])[0], "Blocked")

    def test_blocked_even_when_the_system_returns_nothing(self):
        self.assertEqual(self.source("0.0.0.0 a.test\n", [])[0], "Blocked")

    def test_partly_from_the_hosts_file(self):
        label, note = self.source("10.0.0.1 a.test\n", ["10.0.0.1", "2001:db8::1"])
        self.assertEqual(label, "Hosts file and DNS")
        self.assertEqual(note, "")

    def test_warns_when_the_system_ignores_the_hosts_file_entry(self):
        label, note = self.source("10.0.0.1 a.test\n", ["93.184.0.1"])
        self.assertEqual(label, "DNS")
        self.assertIn("10.0.0.1", note)
        self.assertIn("Flush DNS", note)


class RecentNamesTest(unittest.TestCase):
    def test_newest_first_without_repeats_and_limited(self):
        recent = history.RecentNames(limit=3)
        for name in ("a.test", "b.test", "c.test", "a.test", "d.test"):
            recent.add(name)
        self.assertEqual(recent.suggest(""), ["d.test", "a.test", "c.test"])
        self.assertEqual(recent.suggest("C."), ["c.test"])

    def test_survives_restart_and_ignores_damaged_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "sub", "lookups.json")
            history.RecentNames(path).add("a.test")
            self.assertEqual(history.RecentNames(path).suggest(""), ["a.test"])
            for content in ("nonsense", '{"a": 1}', "[1, 2]"):
                path.write_text(content, encoding="utf-8")
                self.assertEqual(history.RecentNames(path).suggest(""), [])


if __name__ == "__main__":
    unittest.main()
