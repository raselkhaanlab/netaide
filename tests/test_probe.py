import http.server
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from hosts_manager import probe


class Handler(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_HEAD(self):
        Handler.seen.append((self.path, self.headers["Host"]))
        if self.headers["Host"].startswith("moved"):
            self.send_response(301)
            self.send_header("Location", "https://example.test/new")
        else:
            self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


def serve(case, context=None):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.handle_error = lambda *args: None
    if context:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    case.addCleanup(server.server_close)
    case.addCleanup(server.shutdown)
    return server.server_address[1]


def rows(report):
    return {row.label: row for row in report.rows}


class PortTest(unittest.TestCase):
    def test_accepts_numbers_in_range(self):
        self.assertEqual(probe.parse_port(" 8080 "), 8080)

    def test_everyday_services_come_first_in_order(self):
        self.assertEqual(
            [number for number, _name in probe.PORTS[:18]],
            [443, 80, 8080, 8443, 25, 465, 587, 9092, 5432, 3306, 27017, 6379, 22, 21, 3389,
             993, 995, 143])

    def test_every_listed_port_is_valid_named_and_listed_once(self):
        numbers = [number for number, _name in probe.PORTS]
        self.assertEqual(len(numbers), len(set(numbers)))
        for number, name in probe.PORTS:
            self.assertEqual(probe.parse_port(str(number)), number)
            self.assertTrue(name)

    def test_rejects_everything_else(self):
        for text in ("", "0", "65536", "-1", "http", "4.5"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "1 and 65535"):
                probe.parse_port(text)


class TcpTest(unittest.TestCase):
    def test_open_port_without_a_web_protocol(self):
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        report = probe.check("db.test", "127.0.0.1", listener.getsockname()[1], 3, kind="tcp")
        self.assertEqual([row.label for row in report.rows], ["TCP"])
        self.assertEqual((rows(report)["TCP"].value, rows(report)["TCP"].ok), ("Open", True))
        self.assertIsNotNone(report.timings["TCP"])

    def test_closed_port(self):
        with socket.socket() as spare:
            spare.bind(("127.0.0.1", 0))
            port = spare.getsockname()[1]
        report = probe.check("a.test", "127.0.0.1", port, 3)
        self.assertFalse(rows(report)["TCP"].ok)
        self.assertIn("refused", rows(report)["TCP"].value)

    def test_silence_ends_at_the_timeout(self):
        def hang(address, timeout):
            raise TimeoutError

        report = probe.check("a.test", "192.0.2.1", 443, 2, connect=hang)
        self.assertEqual(rows(report)["TCP"].value, "No answer within 2 seconds")

    def test_blocked_address_is_never_contacted(self):
        for address in ("0.0.0.0", "::"):
            report = probe.check("ads.test", address, 443, 2, connect=self.fail)
            self.assertIn("blocked", report.rows[0].value)
            self.assertFalse(report.rows[0].ok)

    def test_kind_follows_the_port(self):
        self.assertEqual(
            [probe.kind_of(p) for p in (443, 8443, 80, 8080, 22)],
            ["https", "https", "http", "http", "tcp"])


class HttpTest(unittest.TestCase):
    def test_status_and_host_header_use_the_name_not_the_address(self):
        Handler.seen.clear()
        port = serve(self)
        report = probe.check("shop.test", "127.0.0.1", port, 3, kind="http")
        self.assertEqual(rows(report)["HTTP"].value, "200 OK")
        self.assertEqual(Handler.seen, [("/", f"shop.test:{port}")])
        self.assertIsNotNone(report.timings["Server"])

    def test_redirect_is_shown_not_followed(self):
        Handler.seen.clear()
        report = probe.check("moved.test", "127.0.0.1", serve(self), 3, kind="http")
        self.assertIn("301", rows(report)["HTTP"].value)
        self.assertEqual(rows(report)["Redirects to"].value, "https://example.test/new")
        self.assertEqual(len(Handler.seen), 1)

    def test_ipv6_address_on_its_own_is_bracketed_in_the_host_header(self):
        sent = []

        class Fake:
            def settimeout(self, value):
                pass

            def sendall(self, data):
                sent.append(data)
                raise OSError("stop here")

            def close(self):
                pass

        probe.check(None, "2001:db8::5", 8080, 2, kind="http", connect=lambda *a, **k: Fake())
        self.assertIn(b"Host: [2001:db8::5]:8080", b"".join(sent))

    def test_a_server_that_is_not_speaking_http(self):
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)

        def reply():
            client, _ = listener.accept()
            client.recv(100)
            client.sendall(b"SSH-2.0-test\r\n")
            client.close()

        threading.Thread(target=reply, daemon=True).start()
        report = probe.check("a.test", "127.0.0.1", listener.getsockname()[1], 3, kind="http")
        self.assertTrue(rows(report)["TCP"].ok)
        self.assertFalse(rows(report)["HTTP"].ok)


@unittest.skipUnless(shutil.which("openssl"), "needs openssl to make a certificate")
class TlsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.cert, cls.key = Path(folder.name, "cert.pem"), Path(folder.name, "key.pem")
        made = subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30",
             "-subj", "/O=Test Authority/CN=secure.test",
             "-addext", "subjectAltName=DNS:secure.test",
             "-keyout", str(cls.key), "-out", str(cls.cert)], capture_output=True)
        if made.returncode:
            raise unittest.SkipTest("this openssl cannot make the certificate")

    def server(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.cert, self.key)
        return serve(self, context)

    def trusting(self):
        return ssl.create_default_context(cafile=str(self.cert))

    def test_valid_certificate_with_issuer_and_days_left(self):
        report = probe.check(
            "secure.test", "127.0.0.1", self.server(), 5, kind="https", context=self.trusting())
        found = rows(report)
        self.assertTrue(found["TLS"].value.startswith("TLSv1."))
        self.assertTrue(found["Certificate"].ok)
        self.assertRegex(found["Certificate"].value, r"Valid, (29|30) days left")
        self.assertEqual(found["Issued by"].value, "Test Authority")
        self.assertEqual(found["HTTP"].value, "200 OK")
        self.assertEqual(list(report.timings), ["TCP", "TLS", "Server"])

    def test_warns_near_expiry(self):
        report = probe.check(
            "secure.test", "127.0.0.1", self.server(), 5, kind="https", context=self.trusting(),
            now=lambda: time.time() + 25 * 86400)
        self.assertIn("renew soon", rows(report)["Certificate"].value)
        self.assertFalse(rows(report)["Certificate"].ok)

    def test_untrusted_certificate_is_reported_and_nothing_is_sent(self):
        Handler.seen.clear()
        report = probe.check("secure.test", "127.0.0.1", self.server(), 5, kind="https")
        certificate = rows(report)["Certificate"]
        self.assertFalse(certificate.ok)
        self.assertIn("self", certificate.value.lower())
        self.assertNotIn("HTTP", rows(report))
        self.assertEqual(Handler.seen, [])

    def test_address_on_its_own_trusts_the_chain_and_lists_the_names(self):
        Handler.seen.clear()
        port = self.server()
        report = probe.check(
            None, "127.0.0.1", port, 5, kind="https", context=self.trusting())
        found = rows(report)
        self.assertRegex(found["Certificate"].value, r"^Trusted, (29|30) days left")
        self.assertTrue(found["Certificate"].ok)
        self.assertEqual(found["Issued for"].value, "secure.test")
        self.assertEqual(found["HTTP"].value, "200 OK")
        self.assertEqual(Handler.seen, [("/", f"127.0.0.1:{port}")])

    def test_address_on_its_own_still_rejects_an_untrusted_certificate(self):
        Handler.seen.clear()
        report = probe.check(None, "127.0.0.1", self.server(), 5, kind="https")
        self.assertFalse(rows(report)["Certificate"].ok)
        self.assertEqual(Handler.seen, [])

    def test_long_list_of_names_is_shortened(self):
        certificate = {
            "subjectAltName": tuple(("DNS", f"n{i}.test") for i in range(9)),
        }
        self.assertEqual(
            probe._names(certificate),
            "n0.test, n1.test, n2.test, n3.test, n4.test and 4 more")
        self.assertEqual(probe._names({}), "Not listed")

    def test_certificate_for_another_name(self):
        report = probe.check(
            "other.test", "127.0.0.1", self.server(), 5, kind="https", context=self.trusting())
        self.assertFalse(rows(report)["Certificate"].ok)


if __name__ == "__main__":
    unittest.main()
