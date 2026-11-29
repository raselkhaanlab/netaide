import subprocess
import threading
import time
import unittest

from hosts_manager import dnsinfo

QUERY = """example.test: 203.0.113.7                             -- link: wlan0
              2001:db8::7                             -- link: wlan0

-- Information acquired via protocol DNS in 21.4ms.
-- Data is authenticated: no; Data was acquired via local or encrypted transport: no
-- Data from: network
"""

STATUS = """Link 3 (wlan0)
    Current Scopes: DNS
         Protocols: +DefaultRoute -LLMNR -mDNS -DNSOverTLS DNSSEC=no/unsupported
Current DNS Server: 192.0.2.53
       DNS Servers: 192.0.2.1 192.0.2.53
                    2001:db8::53#dns.example.test
        DNS Domain: lan.example.test
"""

SCUTIL = """DNS configuration

resolver #1
  search domain[0] : lan.example.test
  nameserver[0] : 192.0.2.53
  nameserver[1] : 2001:db8::53
  if_index : 14 (en0)
  flags    : Request A records

resolver #2
  domain   : corp.example.test
  nameserver[0] : 198.51.100.10
  if_index : 22 (utun3)

resolver #3
  domain   : local
  options  : mdns

DNS configuration (for scoped queries)

resolver #1
  nameserver[0] : 203.0.113.99
  if_index : 14 (en0)
"""


class FakeRun:
    def __init__(self, outputs):
        self.outputs = outputs
        self.calls = []

    def __call__(self, command, timeout):
        self.calls.append((command, timeout))
        for key, output in self.outputs.items():
            if key in command:
                if isinstance(output, Exception):
                    raise output
                return output
        raise OSError(f"missing {command[0]}")


class LinuxTest(unittest.TestCase):
    def test_reads_which_network_answered_and_whether_from_cache(self):
        run = FakeRun({"query": QUERY})
        self.assertEqual(
            dnsinfo.origin("example.test", 3, "linux", run), ("wlan0", "from network"))
        self.assertEqual(run.calls, [(["resolvectl", "query", "--", "example.test"], 3)])
        cached = FakeRun({"query": QUERY.replace("from: network", "from: cache")})
        self.assertEqual(dnsinfo.origin("a.test", 3, "linux", cached)[1], "from cache")

    def test_origin_is_unknown_when_the_tool_fails(self):
        for failure in (OSError("no"), subprocess.TimeoutExpired("resolvectl", 1)):
            run = FakeRun({"query": failure})
            self.assertEqual(dnsinfo.origin("a.test", 1, "linux", run), ("", ""))

    def test_current_server_comes_first_for_the_answering_network(self):
        run = FakeRun({"status": STATUS})
        found = dnsinfo.servers("example.test", "wlan0", 3, "linux", run)
        self.assertEqual(found.addresses, ["192.0.2.53", "192.0.2.1", "2001:db8::53"])
        self.assertEqual(found.interface, "wlan0")
        self.assertEqual(run.calls[0][0], ["resolvectl", "status", "--", "wlan0"])

    def test_picks_the_default_network_when_the_answer_names_none(self):
        other = "Link 2 (eth0)\n    Current Scopes: none\n         Protocols: -DefaultRoute\n\n"
        run = FakeRun({"status": other + STATUS})
        found = dnsinfo.servers("a.test", "", 3, "linux", run)
        self.assertEqual((found.interface, found.addresses[0]), ("wlan0", "192.0.2.53"))

    def test_falls_back_to_resolv_conf(self):
        found = dnsinfo.servers(
            "a.test", "", 3, "linux", FakeRun({}),
            read=lambda path: "# comment\nnameserver 192.0.2.9\nnameserver bad\nsearch x\n")
        self.assertEqual((found.addresses, found.interface), (["192.0.2.9"], ""))

    def test_nothing_readable(self):
        def missing(path):
            raise OSError(path)

        found = dnsinfo.servers("a.test", "", 3, "linux", FakeRun({}), read=missing)
        self.assertEqual(found.addresses, [])


class MacTest(unittest.TestCase):
    def servers(self, host):
        return dnsinfo.servers(host, "", 3, "darwin", FakeRun({"--dns": SCUTIL}))

    def test_default_resolver(self):
        found = self.servers("example.org")
        self.assertEqual(found.addresses, ["192.0.2.53", "2001:db8::53"])
        self.assertEqual(found.interface, "en0")

    def test_resolver_set_for_the_domain_wins(self):
        found = self.servers("git.corp.example.test")
        self.assertEqual((found.addresses, found.interface), (["198.51.100.10"], "utun3"))

    def test_no_separate_origin(self):
        self.assertEqual(dnsinfo.origin("a.test", 3, "darwin", FakeRun({})), ("", ""))


class WindowsTest(unittest.TestCase):
    def servers(self, output):
        run = FakeRun({"-Command": output})
        return dnsinfo.servers("a.test", "", 3, "win32", run), run

    def test_reads_the_active_network(self):
        found, run = self.servers(
            '[{"InterfaceAlias":"Wi-Fi","ServerAddresses":["192.0.2.53"]},'
            '{"InterfaceAlias":"Wi-Fi","ServerAddresses":["fec0:0:0:ffff::1","2001:db8::53"]}]')
        self.assertEqual(found.addresses, ["192.0.2.53", "2001:db8::53"])
        self.assertEqual(found.interface, "Wi-Fi")
        self.assertEqual(run.calls[0][0][:3], ["powershell", "-NoProfile", "-NonInteractive"])

    def test_single_object_and_garbage(self):
        found, _ = self.servers('{"InterfaceAlias":"Ethernet","ServerAddresses":["192.0.2.1"]}')
        self.assertEqual(found.addresses, ["192.0.2.1"])
        for output in ("", "not json", "[1]", '{"ServerAddresses":null}'):
            with self.subTest(output=output):
                self.assertEqual(self.servers(output)[0].addresses, [])


class HostNameTest(unittest.TestCase):
    def test_name_without_trailing_dot(self):
        self.assertEqual(
            dnsinfo.host_name("192.0.2.53", 1, lambda ip: ("dns.example.test.", [], [ip])),
            "dns.example.test")

    def test_empty_when_there_is_none(self):
        def none(ip):
            raise OSError("unknown host")

        self.assertEqual(dnsinfo.host_name("192.0.2.53", 1, none), "")
        self.assertEqual(
            dnsinfo.host_name("192.0.2.53", 1, lambda ip: (ip, [], [ip])), "")

    def test_gives_up_after_the_timeout(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def slow(ip):
            release.wait(10)
            return ("late.test", [], [ip])

        start = time.monotonic()
        self.assertEqual(dnsinfo.host_name("192.0.2.53", 0.2, slow), "")
        self.assertLess(time.monotonic() - start, 2)


if __name__ == "__main__":
    unittest.main()
