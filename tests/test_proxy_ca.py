import os
import stat
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from netaide import proxy_ca


def when(certificate, name):
    return proxy_ca._utc(certificate, name)


class RootTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "ca"

    def test_the_root_may_sign_only_for_test_and_localhost(self):
        certificate = proxy_ca.create_root(self.folder)
        names = certificate.extensions.get_extension_for_class(x509.NameConstraints)
        self.assertTrue(names.critical)
        self.assertEqual(
            sorted(item.value for item in names.value.permitted_subtrees), ["localhost", "test"])
        self.assertFalse(names.value.excluded_subtrees)

    def test_the_root_is_a_certificate_authority_that_can_only_sign_certificates(self):
        certificate = proxy_ca.create_root(self.folder)
        basic = certificate.extensions.get_extension_for_class(x509.BasicConstraints)
        usage = certificate.extensions.get_extension_for_class(x509.KeyUsage)
        self.assertTrue(basic.critical and basic.value.ca)
        self.assertEqual(basic.value.path_length, 1)
        self.assertTrue(usage.value.key_cert_sign and usage.value.crl_sign)
        self.assertFalse(usage.value.digital_signature)

    def test_the_root_is_named_and_lasts_ten_years_from_yesterday(self):
        now = datetime(2030, 1, 1, tzinfo=timezone.utc)
        certificate = proxy_ca.create_root(self.folder, now)
        self.assertEqual(
            certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value,
            "NetAide Local CA")
        self.assertEqual(when(certificate, "not_valid_before"), now - timedelta(days=1))
        self.assertEqual(when(certificate, "not_valid_after"), now + timedelta(days=3650))

    def test_the_key_file_is_private_and_the_certificate_is_pem(self):
        proxy_ca.create_root(self.folder)
        key = proxy_ca.key_path(self.folder)
        self.assertIn(b"BEGIN PRIVATE KEY", key.read_bytes())
        self.assertIn(b"BEGIN CERTIFICATE", proxy_ca.certificate_path(self.folder).read_bytes())
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["root.crt", "root.key"])

    def test_the_folder_that_holds_the_key_is_private(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        self.folder.chmod(0o755)
        proxy_ca.create_root(self.folder)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.folder.stat().st_mode), 0o700)

    def test_an_older_folder_that_others_can_read_is_made_private_when_loaded(self):
        proxy_ca.create_root(self.folder)
        self.folder.chmod(0o755)
        proxy_ca.load_root(self.folder)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.folder.stat().st_mode), 0o700)

    def test_each_root_has_its_own_key(self):
        first = proxy_ca.fingerprint(proxy_ca.create_root(self.folder))
        second = proxy_ca.fingerprint(proxy_ca.create_root(self.folder))
        self.assertNotEqual(first, second)
        self.assertEqual(len(first), 64)


class EnsureTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_a_root_is_made_once_and_then_kept(self):
        first = proxy_ca.ensure_root(self.folder)
        again = proxy_ca.ensure_root(self.folder)
        self.assertEqual(proxy_ca.fingerprint(first), proxy_ca.fingerprint(again))

    def test_a_single_leftover_file_is_not_a_root_and_is_replaced(self):
        proxy_ca.create_root(self.folder)
        proxy_ca.key_path(self.folder).unlink()
        made = proxy_ca.ensure_root(self.folder)
        kept = proxy_ca.load_root(self.folder)
        self.assertEqual(proxy_ca.fingerprint(made), proxy_ca.fingerprint(kept))

    def test_files_that_do_not_belong_together_are_refused_and_left_alone(self):
        proxy_ca.create_root(self.folder / "a")
        proxy_ca.create_root(self.folder / "b")
        proxy_ca.key_path(self.folder / "b").write_bytes(
            proxy_ca.key_path(self.folder / "a").read_bytes())
        before = proxy_ca.certificate_path(self.folder / "b").read_bytes()
        with self.assertRaisesRegex(proxy_ca.CaError, "do not belong together"):
            proxy_ca.ensure_root(self.folder / "b")
        self.assertEqual(proxy_ca.certificate_path(self.folder / "b").read_bytes(), before)

    def test_unreadable_files_are_refused(self):
        proxy_ca.create_root(self.folder)
        for path in (proxy_ca.certificate_path(self.folder), proxy_ca.key_path(self.folder)):
            original = path.read_bytes()
            path.write_bytes(b"garbage")
            with self.subTest(path.name), self.assertRaisesRegex(
                    proxy_ca.CaError, "cannot be read"):
                proxy_ca.load_root(self.folder)
            path.write_bytes(original)

    def test_a_certificate_without_the_limit_is_refused(self):
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Other")])
        now = datetime.now(timezone.utc).replace(tzinfo=None)

        def build(*, constraints):
            builder = (
                x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(1)
                .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=9))
                .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True))
            if constraints is not None:
                builder = builder.add_extension(constraints[0], critical=constraints[1])
            return builder.sign(key, hashes.SHA256())

        cases = {
            "none": None,
            "wrong names": (x509.NameConstraints([x509.DNSName("example.com")], None), True),
            "extra name": (x509.NameConstraints(
                [x509.DNSName("test"), x509.DNSName("localhost"), x509.DNSName("com")], None),
                True),
            "not critical": (x509.NameConstraints(
                [x509.DNSName("test"), x509.DNSName("localhost")], None), False),
            "excluded": (x509.NameConstraints(
                [x509.DNSName("test"), x509.DNSName("localhost")], [x509.DNSName("a.test")]),
                True),
        }
        for label, constraints in cases.items():
            with self.subTest(label):
                proxy_ca.key_path(self.folder).write_bytes(key.private_bytes(
                    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption()))
                proxy_ca.certificate_path(self.folder).write_bytes(
                    build(constraints=constraints).public_bytes(serialization.Encoding.PEM))
                with self.assertRaisesRegex(proxy_ca.CaError, "not limited"):
                    proxy_ca.ensure_root(self.folder)

    def test_an_expired_root_is_refused_not_replaced(self):
        old = datetime(2000, 1, 1, tzinfo=timezone.utc)
        made = proxy_ca.create_root(self.folder, old)
        with self.assertRaisesRegex(proxy_ca.CaError, "has expired"):
            proxy_ca.ensure_root(self.folder)
        self.assertEqual(
            proxy_ca.fingerprint(made),
            proxy_ca.fingerprint(x509.load_pem_x509_certificate(
                proxy_ca.certificate_path(self.folder).read_bytes())))

    @unittest.skipIf(os.name == "nt", "file modes are not used on Windows")
    def test_a_key_that_others_can_read_is_made_private_again(self):
        proxy_ca.create_root(self.folder)
        proxy_ca.key_path(self.folder).chmod(0o644)
        proxy_ca.load_root(self.folder)
        self.assertEqual(stat.S_IMODE(proxy_ca.key_path(self.folder).stat().st_mode), 0o600)

    def test_remove_root_deletes_only_the_two_files_and_is_safe_twice(self):
        proxy_ca.create_root(self.folder)
        (self.folder / "other.txt").write_text("keep")
        proxy_ca.remove_root(self.folder)
        proxy_ca.remove_root(self.folder)
        self.assertEqual([p.name for p in self.folder.iterdir()], ["other.txt"])

    def test_the_renewal_warning_comes_within_thirty_days_of_the_end(self):
        now = datetime(2030, 1, 1, tzinfo=timezone.utc)
        certificate = proxy_ca.create_root(self.folder, now)
        end = now + proxy_ca.LIFETIME
        self.assertFalse(proxy_ca.expires_soon(certificate, now))
        self.assertFalse(proxy_ca.expires_soon(certificate, end - timedelta(days=31)))
        self.assertTrue(proxy_ca.expires_soon(certificate, end - timedelta(days=29)))
