import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from netaide import browser_trust, proxy_ca
from netaide.browser_trust import BrowserTrust, BrowserTrustError


def which(name):
    return f"/usr/bin/{name}" if name == "certutil" else None


class FakeCertutil:
    """Keeps a nickname -> PEM table for each database, and answers like certutil."""

    def __init__(self):
        self.databases = {}
        self.calls = []
        self.broken = set()
        self.raises = None

    def __call__(self, command, **options):
        self.calls.append(command)
        if self.raises:
            raise self.raises
        assert command[0] == "certutil" and command[1] == "-d" and command[2].startswith("sql:")
        path, verb, rest = command[2][4:], command[3], command[4:]
        if path in self.broken:
            return SimpleNamespace(returncode=255, stdout="", stderr="certutil: could not open")
        table = self.databases.setdefault(path, {})
        arguments = dict(zip(rest[::2], rest[1::2], strict=False))
        name = arguments.get("-n")
        if verb == "-A":
            if name in table:
                return SimpleNamespace(returncode=255, stdout="", stderr="already exists")
            assert arguments["-t"] == "C,,"
            table[name] = Path(arguments["-i"]).read_text()
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if verb == "-D":
            if name not in table:
                return SimpleNamespace(returncode=255, stdout="", stderr="not found")
            del table[name]
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if verb == "-L" and name:
            if name not in table:
                return SimpleNamespace(returncode=255, stdout="", stderr="not found")
            return SimpleNamespace(returncode=0, stdout=table[name], stderr="")
        rows = "".join(f"{nick:<60}  C,,  \n" for nick in table)
        header = "Certificate Nickname                                 Trust Attributes\n\n"
        return SimpleNamespace(returncode=0, stdout=header + rows, stderr="")


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.chrome = self.database(".pki/nssdb")
        self.firefox = self.database(".mozilla/firefox/abc.default")
        proxy_ca.create_root(self.home / "ca")
        self.cert = proxy_ca.certificate_path(self.home / "ca")
        self.fake = FakeCertutil()
        self.trust = BrowserTrust("linux", self.fake, which, self.home)
        self.print = browser_trust.fingerprint(self.cert.read_text())
        self.name = f"NetAide Local CA {self.print[:12]}"

    def database(self, relative):
        path = self.home / relative
        path.mkdir(parents=True)
        (path / "cert9.db").write_bytes(b"")
        return str(path)


class StoresTest(Case):
    def test_finds_chrome_and_every_firefox_profile_that_has_a_database(self):
        self.database("snap/firefox/common/.mozilla/firefox/snap.profile")
        self.database(".var/app/org.mozilla.firefox/.mozilla/firefox/flat.profile")
        self.database(".var/app/com.google.Chrome/.pki/nssdb")
        self.database("snap/chromium/current/.pki/nssdb")
        (self.home / ".mozilla/firefox/no-database").mkdir()
        (self.home / ".mozilla/firefox/profiles.ini").write_text("x")
        found = {(store.kind, store.path.relative_to(self.home).as_posix())
                 for store in browser_trust.stores(self.home)}
        self.assertEqual(found, {
            ("chrome", ".pki/nssdb"), ("chrome", "snap/chromium/current/.pki/nssdb"),
            ("chrome", ".var/app/com.google.Chrome/.pki/nssdb"),
            ("firefox", ".mozilla/firefox/abc.default"),
            ("firefox", "snap/firefox/common/.mozilla/firefox/snap.profile"),
            ("firefox", ".var/app/org.mozilla.firefox/.mozilla/firefox/flat.profile")})

    def test_a_folder_without_browsers_has_no_stores(self):
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        self.assertEqual(browser_trust.stores(empty.name), [])

    def test_labels_name_the_browser_and_the_profile(self):
        labels = {store.label for store in self.trust.stores()}
        self.assertEqual(labels, {"Chrome and Chromium", "Firefox (abc.default)"})

    def test_only_linux_with_the_tool_is_supported(self):
        self.assertTrue(self.trust.available())
        self.assertFalse(BrowserTrust("linux", self.fake, lambda name: None, self.home).available())
        for platform in ("win32", "darwin"):
            other = BrowserTrust(platform, self.fake, which, self.home)
            with self.subTest(platform):
                self.assertFalse(other.supported() or other.available())
                self.assertEqual(other.stores(), [])
                self.assertEqual(other.install(self.cert), [])
                self.assertEqual(other.remove(self.cert), [])
                self.assertEqual(other.remove_all(), [])
        self.assertEqual(self.fake.calls, [])


class InstallTest(Case):
    def test_adds_the_root_as_a_trusted_authority_to_every_store(self):
        results = self.trust.install(self.cert)
        self.assertEqual([result.ok for result in results], [True, True])
        for path in (self.chrome, self.firefox):
            self.assertEqual(self.fake.databases[path], {self.name: self.cert.read_text()})

    def test_installing_again_changes_nothing_and_still_succeeds(self):
        self.trust.install(self.cert)
        adds = [call for call in self.fake.calls if call[3] == "-A"]
        results = self.trust.install(self.cert)
        self.assertTrue(all(result.ok for result in results))
        self.assertEqual([call for call in self.fake.calls if call[3] == "-A"], adds)

    def test_one_broken_store_does_not_stop_the_others(self):
        self.fake.broken.add(self.chrome)
        results = {result.store.kind: result for result in self.trust.install(self.cert)}
        self.assertFalse(results["chrome"].ok)
        self.assertIn("could not open", results["chrome"].message)
        self.assertTrue(results["firefox"].ok)
        self.assertIn(self.name, self.fake.databases[self.firefox])

    def test_a_tool_that_cannot_run_is_reported_per_store(self):
        self.fake.raises = subprocess.TimeoutExpired("certutil", 20)
        results = self.trust.install(self.cert)
        self.assertEqual([result.ok for result in results], [False, False])

    def test_without_the_tool_the_user_is_told_what_to_install(self):
        missing = BrowserTrust("linux", self.fake, lambda name: None, self.home)
        for action in (missing.install, missing.remove):
            with self.subTest(action), self.assertRaisesRegex(BrowserTrustError, "libnss3-tools"):
                action(self.cert)
        with self.assertRaisesRegex(BrowserTrustError, "libnss3-tools"):
            missing.remove_all()

    def test_a_missing_or_invalid_certificate_file_is_reported_before_anything_runs(self):
        junk = self.home / "junk.crt"
        junk.write_text("not a certificate")
        for path in (self.home / "nothing.crt", junk):
            with self.subTest(path.name), self.assertRaises(BrowserTrustError):
                self.trust.install(path)
        self.assertEqual(self.fake.calls, [])


class RemoveTest(Case):
    def test_removes_only_the_root_of_this_certificate(self):
        self.trust.install(self.cert)
        other = "NetAide Local CA 000000000000"
        company = "Company CA"
        for path in (self.chrome, self.firefox):
            self.fake.databases[path][other] = "pem"
            self.fake.databases[path][company] = "pem"
        results = self.trust.remove(self.cert)
        self.assertTrue(all(result.ok for result in results))
        for path in (self.chrome, self.firefox):
            self.assertEqual(set(self.fake.databases[path]), {other, company})

    def test_removing_what_is_not_there_is_reported_not_hidden(self):
        results = self.trust.remove(self.cert)
        self.assertEqual([result.ok for result in results], [False, False])

    def test_remove_all_takes_out_every_netaide_root_and_nothing_else(self):
        for path in (self.chrome, self.firefox):
            self.fake.databases[path] = {
                self.name: "pem", "NetAide Local CA 000000000000": "pem", "Company CA": "pem",
                "NetAide Local CA": "pem"}
        results = self.trust.remove_all()
        self.assertTrue(all(result.ok for result in results))
        for path in (self.chrome, self.firefox):
            self.assertEqual(set(self.fake.databases[path]), {"Company CA"})

    def test_remove_all_reports_a_store_that_would_not_let_go(self):
        self.fake.databases[self.chrome] = {self.name: "pem"}
        original = self.fake.__call__

        def refuse(command, **options):
            if command[3] == "-D":
                return SimpleNamespace(returncode=255, stdout="", stderr="locked")
            return original(command, **options)
        trust = BrowserTrust("linux", refuse, which, self.home)
        failed = [result for result in trust.remove_all() if not result.ok]
        self.assertEqual(len(failed), 1)
        self.assertIn(self.name, failed[0].message)


class StatusTest(Case):
    def test_reports_each_store_separately(self):
        self.fake.databases[self.chrome] = {self.name: self.cert.read_text()}
        status = {store.kind: trusted for store, trusted in self.trust.status(self.cert)}
        self.assertEqual(status, {"chrome": True, "firefox": False})

    def test_a_different_certificate_under_the_same_name_is_not_trusted(self):
        other = proxy_ca.create_root(self.home / "other")
        self.assertIsNotNone(other)
        pem = proxy_ca.certificate_path(self.home / "other").read_text()
        self.fake.databases[self.chrome] = {self.name: pem}
        status = {store.kind: trusted for store, trusted in self.trust.status(self.cert)}
        self.assertFalse(status["chrome"])

    def test_a_tool_that_cannot_run_means_not_trusted(self):
        self.fake.raises = OSError("gone")
        self.assertEqual([trusted for _store, trusted in self.trust.status(self.cert)],
                         [False, False])

    def test_the_certutil_command_uses_the_sql_database_of_the_store(self):
        self.trust.status(self.cert)
        self.assertEqual(self.fake.calls[0][:3], ["certutil", "-d", f"sql:{self.chrome}"])


class FingerprintTest(unittest.TestCase):
    def test_garbage_is_not_a_certificate(self):
        with self.assertRaises(BrowserTrustError):
            browser_trust.fingerprint("hello")
