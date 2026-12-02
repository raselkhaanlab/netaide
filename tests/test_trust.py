import os
import re
import stat
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID

from netaide import proxy_ca, trust

SOURCE = Path(trust.__file__)


def build(name="NetAide Local CA", permitted=("test", "localhost"), excluded=None, ca=True,
          critical=True, key=None, signer=None, days=30, usage=True, constrain=True,
          issuer_name=None):
    key = key or ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    builder = (
        x509.CertificateBuilder().subject_name(subject)
        .issuer_name(issuer_name or subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=abs(days) + 3))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=critical))
    if usage:
        builder = builder.add_extension(x509.KeyUsage(
            False, False, False, False, False, True, True, False, False), critical=True)
    if constrain:
        builder = builder.add_extension(
            x509.NameConstraints([x509.DNSName(n) for n in permitted],
                                 [x509.DNSName(n) for n in excluded] if excluded else None),
            critical=critical)
    return builder.sign(signer or key, hashes.SHA256())


def write(folder, certificate, name="root.crt"):
    path = Path(folder) / name
    path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    return path


def fingerprint(certificate):
    return certificate.fingerprint(hashes.SHA256()).hex()


class Runner:
    def __init__(self, fail=None, raises=None):
        self.calls = []
        self.fail = fail
        self.raises = raises

    def __call__(self, command, **options):
        self.calls.append(command)
        if self.raises:
            raise self.raises
        if self.fail and command[0] == self.fail:
            return SimpleNamespace(returncode=1, stdout="", stderr="it did not work")
        return SimpleNamespace(returncode=0, stdout="", stderr="")


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.anchors = self.folder / "anchors"
        self.root = proxy_ca.create_root(self.folder / "ca")
        self.path = proxy_ca.certificate_path(self.folder / "ca")
        self.print = fingerprint(self.root)
        self.run_ = Runner()

    def main(self, *args, platform="linux", which=lambda name: f"/usr/sbin/{name}", **options):
        return trust.main(list(args), platform=platform, run=self.run_, folder=self.anchors,
                          which=which, **options)


class ProblemTest(unittest.TestCase):
    def test_the_root_made_by_the_app_is_accepted(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.assertIsNone(trust.problem(proxy_ca.create_root(folder.name)))

    def test_anything_else_is_refused(self):
        other_key = ec.generate_private_key(ec.SECP256R1())
        other_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Someone Else")])
        cases = {
            "other name": build(name="Evil CA"),
            "no limit": build(constrain=False),
            "wider limit": build(permitted=("test", "localhost", "com")),
            "narrower limit": build(permitted=("test",)),
            "other limit": build(permitted=("example.com",)),
            "excluded subtrees": build(excluded=("a.test",)),
            "not critical": build(critical=False),
            "not a CA": build(ca=False),
            "no key usage": build(usage=False),
            "rsa key": build(key=rsa.generate_private_key(65537, 2048)),
            "other curve": build(key=ec.generate_private_key(ec.SECP384R1())),
            "not self-issued": build(issuer_name=other_name),
            "signed by another key": build(signer=other_key),
            "expired": build(days=-2),
        }
        for label, certificate in cases.items():
            with self.subTest(label):
                self.assertIsNotNone(trust.problem(certificate))

    def test_a_root_made_for_the_far_future_is_judged_at_the_given_time(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        certificate = proxy_ca.create_root(folder.name)
        later = datetime.now(timezone.utc) + timedelta(days=4000)
        self.assertEqual(trust.problem(certificate, later), "it has expired")


class RequestTest(Case):
    def test_unclear_requests_change_nothing(self):
        bad = [(), ("install",), ("install", str(self.path)), ("list", str(self.path), self.print),
               ("install", str(self.path), self.print, "extra"),
               ("install", str(self.path), self.print.upper()),
               ("install", str(self.path), "abc"), ("remove", str(self.path), "z" * 64)]
        for args in bad:
            with self.subTest(args=args):
                self.assertEqual(self.main(*args), trust.BAD_REQUEST)
        self.assertEqual(self.run_.calls, [])
        self.assertFalse(self.anchors.exists())

    def test_a_missing_or_huge_file_is_refused(self):
        self.assertEqual(self.main("install", str(self.folder / "nothing"), self.print),
                         trust.BAD_REQUEST)
        huge = self.folder / "huge"
        huge.write_bytes(b"x" * (trust.MAX_BYTES + 1))
        self.assertEqual(self.main("install", str(huge), self.print), trust.BAD_REQUEST)

    @unittest.skipIf(os.name == "nt", "links and pipes are checked on systems that have them")
    def test_only_a_plain_file_is_read(self):
        link = self.folder / "link.crt"
        link.symlink_to(self.path)
        pipe = self.folder / "pipe.crt"
        os.mkfifo(pipe)
        for other in (link, pipe, self.folder):
            with self.subTest(other.name):
                self.assertEqual(
                    self.main("install", str(other), self.print), trust.BAD_REQUEST)

    def test_a_file_that_is_not_a_certificate_is_refused_and_not_shown(self):
        secret = self.folder / "secret"
        secret.write_text("root:$6$verysecret:19000\n")
        for action in ("install", "remove"):
            with self.subTest(action):
                self.assertEqual(self.main(action, str(secret), self.print), trust.NOT_ACCEPTABLE)
        self.assertEqual(self.run_.calls, [])

    def test_another_certificate_is_refused_even_with_its_own_fingerprint(self):
        evil = build(name="Evil CA", permitted=("com",))
        path = write(self.folder, evil, "evil.crt")
        self.assertEqual(self.main("install", str(path), fingerprint(evil)), trust.NOT_ACCEPTABLE)
        self.assertEqual(self.run_.calls, [])
        self.assertFalse(self.anchors.exists())

    def test_the_announced_fingerprint_must_be_the_one_of_the_file(self):
        other = fingerprint(build())
        self.assertEqual(self.main("install", str(self.path), other), trust.NOT_ACCEPTABLE)
        self.assertEqual(self.run_.calls, [])

    def test_an_expired_root_is_refused(self):
        later = datetime.now(timezone.utc) + timedelta(days=4000)
        self.assertEqual(
            self.main("install", str(self.path), self.print, now=later), trust.NOT_ACCEPTABLE)

    def test_a_refusal_says_why_on_the_error_output(self):
        evil = write(self.folder, build(name="Evil CA"), "evil.crt")
        with self.assertRaises(trust.Refusal) as caught:
            trust.load(evil, fingerprint(build()))
        self.assertIn("not the NetAide root", str(caught.exception))


class LinuxTest(Case):
    def anchor(self):
        return self.anchors / f"netaide-local-ca-{self.print[:16]}.crt"

    def test_debian_style_install_writes_one_readable_file_and_updates_the_list(self):
        self.assertEqual(self.main("install", str(self.path), self.print), trust.OK)
        self.assertEqual(self.anchor().read_bytes(), self.path.read_bytes())
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.anchor().stat().st_mode), 0o644)
        self.assertEqual(self.run_.calls, [["update-ca-certificates"]])
        self.assertEqual([p.name for p in self.anchors.iterdir()], [self.anchor().name])

    def test_red_hat_style_install_uses_update_ca_trust(self):
        def which(name):
            return "/usr/bin/update-ca-trust" if name == "update-ca-trust" else None
        self.assertEqual(
            self.main("install", str(self.path), self.print, which=which), trust.OK)
        self.assertEqual(self.run_.calls, [["update-ca-trust"]])
        self.assertTrue(self.anchor().exists())

    def test_install_twice_is_the_same_as_once(self):
        self.main("install", str(self.path), self.print)
        self.assertEqual(self.main("install", str(self.path), self.print), trust.OK)
        self.assertEqual(len(list(self.anchors.iterdir())), 1)

    def test_no_update_tool_is_reported_and_nothing_is_written(self):
        code = self.main("install", str(self.path), self.print, which=lambda name: None)
        self.assertEqual(code, trust.TOOL_MISSING)
        self.assertFalse(self.anchors.exists())

    def test_a_failing_update_is_reported_with_its_message(self):
        self.run_ = Runner(fail="update-ca-certificates")
        self.assertEqual(self.main("install", str(self.path), self.print), trust.TOOL_FAILED)

    def test_a_tool_that_cannot_be_started_is_reported(self):
        self.run_ = Runner(raises=FileNotFoundError("gone"))
        self.assertEqual(self.main("install", str(self.path), self.print), trust.TOOL_FAILED)

    def test_remove_deletes_only_this_roots_file_and_rebuilds_the_list(self):
        self.main("install", str(self.path), self.print)
        other = self.anchors / "netaide-local-ca-0000000000000000.crt"
        other.write_text("another root")
        unrelated = self.anchors / "company.crt"
        unrelated.write_text("keep")
        self.run_.calls.clear()
        self.assertEqual(self.main("remove", str(self.path), self.print), trust.OK)
        self.assertFalse(self.anchor().exists())
        self.assertTrue(other.exists() and unrelated.exists())
        self.assertEqual(self.run_.calls, [["update-ca-certificates", "--fresh"]])

    def test_an_expired_root_can_still_be_removed(self):
        self.main("install", str(self.path), self.print)
        later = datetime.now(timezone.utc) + timedelta(days=4000)
        self.run_.calls.clear()
        self.assertEqual(
            self.main("remove", str(self.path), self.print, now=later), trust.OK)
        self.assertFalse(self.anchor().exists())

    def test_remove_when_nothing_is_installed_does_nothing(self):
        self.anchors.mkdir()
        self.assertEqual(self.main("remove", str(self.path), self.print), trust.OK)
        self.assertEqual(self.run_.calls, [])

    def test_the_file_name_is_made_only_of_hex_digits_from_the_certificate(self):
        self.assertRegex(self.anchor().name, r"^netaide-local-ca-[0-9a-f]{16}\.crt$")


class OtherSystemsTest(Case):
    def test_windows_adds_the_certificate_to_the_machine_root_store(self):
        self.assertEqual(self.main("install", str(self.path), self.print, platform="win32"),
                         trust.OK)
        command = self.run_.calls[0]
        self.assertEqual(command[:4], ["certutil", "-addstore", "-f", "Root"])
        self.assertTrue(command[4].endswith("netaide-local-ca.crt"))
        self.assertFalse(Path(command[4]).exists())

    def test_windows_removes_by_the_sha1_of_this_certificate(self):
        self.assertEqual(self.main("remove", str(self.path), self.print, platform="win32"),
                         trust.OK)
        sha1 = self.root.fingerprint(hashes.SHA1()).hex()
        self.assertEqual(self.run_.calls, [["certutil", "-delstore", "Root", sha1]])

    def test_macos_trusts_the_certificate_in_the_system_keychain(self):
        seen = {}

        def run(command, **options):
            seen["pem"] = Path(command[-1]).read_bytes()
            return self.run_(command, **options)
        code = trust.main(["install", str(self.path), self.print], platform="darwin", run=run)
        self.assertEqual(code, trust.OK)
        self.assertEqual(self.run_.calls[0][:7], [
            "security", "add-trusted-cert", "-d", "-r", "trustRoot", "-k", trust.MAC_KEYCHAIN])
        self.assertEqual(seen["pem"], self.path.read_bytes())
        self.assertFalse(Path(self.run_.calls[0][-1]).exists())

    def test_macos_removes_the_trust_and_then_the_certificate(self):
        self.assertEqual(self.main("remove", str(self.path), self.print, platform="darwin"),
                         trust.OK)
        sha1 = self.root.fingerprint(hashes.SHA1()).hex().upper()
        self.assertEqual(self.run_.calls[0][:3], ["security", "remove-trusted-cert", "-d"])
        self.assertEqual(self.run_.calls[1], [
            "security", "delete-certificate", "-Z", sha1, "-t", trust.MAC_KEYCHAIN])

    def test_a_failing_tool_is_reported_on_every_system(self):
        for platform, tool in (("win32", "certutil"), ("darwin", "security")):
            with self.subTest(platform):
                self.run_ = Runner(fail=tool)
                self.assertEqual(
                    self.main("install", str(self.path), self.print, platform=platform),
                    trust.TOOL_FAILED)


class SourceTest(unittest.TestCase):
    def test_the_helper_imports_nothing_else_from_this_package(self):
        text = SOURCE.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"^\s*(from \.|from netaide|import netaide)", text, re.M))

    def test_it_runs_from_its_own_source_text(self):
        result = subprocess.run(
            [__import__("sys").executable, "-I", "-c", SOURCE.read_text(encoding="utf-8"),
             "install"], capture_output=True, text=True)
        self.assertEqual(result.returncode, trust.BAD_REQUEST)
        self.assertIn("not understood", result.stderr)
