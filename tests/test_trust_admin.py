import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from cryptography.hazmat.primitives import hashes

from netaide import app, proxy_ca, system_ops, trust, trust_admin

PRINT = "ab" * 32


class HelperCommandTest(unittest.TestCase):
    def test_source_run_passes_code_to_python(self):
        with mock.patch.object(trust_admin.system_ops, "installed_helper", return_value=None), \
                mock.patch.object(sys, "frozen", False, create=True):
            argv = trust_admin.helper_command(["install", "x", PRINT])
        self.assertEqual(argv[:3], [sys.executable, "-I", "-c"])
        self.assertEqual(argv[-3:], ["install", "x", PRINT])
        self.assertIn("def main(", argv[3])

    def test_the_installed_package_uses_its_own_helper_program(self):
        with mock.patch.object(trust_admin.system_ops, "installed_helper",
                               return_value="/usr/libexec/netaide/netaide-trust-helper"), \
                mock.patch.object(sys, "frozen", False, create=True):
            argv = trust_admin.helper_command(["remove", "x", PRINT])
        self.assertEqual(argv, ["/usr/libexec/netaide/netaide-trust-helper", "remove", "x", PRINT])

    def test_a_packaged_app_relaunches_itself_as_the_helper(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            argv = trust_admin.helper_command(["install", "x", PRINT])
        self.assertEqual(argv, [sys.executable, "--helper-trust", "install", "x", PRINT])

    def test_the_helper_flag_runs_the_helper_without_opening_a_window(self):
        with mock.patch.object(trust, "main", return_value=31) as helper, \
                mock.patch.object(app.tk, "Tk") as window:
            with self.assertRaises(SystemExit) as stopped:
                app.main(["--helper-trust", "install", "x", PRINT])
        self.assertEqual(stopped.exception.code, 31)
        helper.assert_called_once_with(["install", "x", PRINT])
        window.assert_not_called()

    def test_the_helper_is_only_a_helper_when_it_is_installed_by_the_package(self):
        self.assertEqual(system_ops.TRUST_HELPER, "netaide-trust-helper")


class LaunchTest(unittest.TestCase):
    def test_macos_asks_with_the_trust_prompt(self):
        with mock.patch.object(trust_admin.system_ops, "is_admin", return_value=False), \
                mock.patch.object(trust_admin.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stderr="")
            trust_admin.launch(["helper", "install"], "darwin")
        argv = run.call_args.args[0]
        self.assertEqual(argv[:2], ["osascript", "-e"])
        self.assertIn(system_ops.TRUST_PROMPT, argv[2])

    def test_an_administrator_runs_it_directly(self):
        with mock.patch.object(trust_admin.system_ops, "is_admin", return_value=True), \
                mock.patch.object(trust_admin.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=33, stderr="boom")
            result = trust_admin.launch(["helper", "install"], "linux")
        self.assertEqual(run.call_args.args[0], ["helper", "install"])
        self.assertEqual(result, (33, "boom"))

    def test_windows_uses_the_shared_elevation(self):
        with mock.patch.object(trust_admin.system_ops, "launch", return_value=(0, "")) as shared:
            self.assertEqual(trust_admin.launch(["helper"], "win32"), (0, ""))
        shared.assert_called_once_with(["helper"], "win32")


class CheckTest(unittest.TestCase):
    def test_success_passes(self):
        trust_admin.check(trust.OK, "linux", "")

    def test_every_helper_code_has_its_own_message_and_the_detail(self):
        for code, reason in trust_admin.REASONS.items():
            with self.subTest(code), self.assertRaises(system_ops.SystemOpError) as caught:
                trust_admin.check(code, "linux", "update-ca-certificates failed: x")
            self.assertTrue(str(caught.exception).startswith(reason))
            self.assertIn("update-ca-certificates failed: x", str(caught.exception))

    def test_an_unknown_code_is_named(self):
        with self.assertRaisesRegex(system_ops.SystemOpError, "code 99"):
            trust_admin.check(99, "linux", "")

    def test_a_cancelled_prompt_is_a_cancellation_on_every_system(self):
        for platform, code, stderr in (("linux", 126, ""), ("win32", 1223, ""),
                                       ("darwin", 1, "execution error: User canceled. (-128)")):
            with self.subTest(platform), self.assertRaises(system_ops.Cancelled):
                trust_admin.check(code, platform, stderr)

    def test_macos_reads_the_helper_code_out_of_the_script_error(self):
        with self.assertRaisesRegex(system_ops.SystemOpError, "no tool to update"):
            trust_admin.check(1, "darwin", "execution error: it failed (32)")


class AdminTrustTest(unittest.TestCase):
    def make(self, answer=(0, "")):
        self.calls = []

        def launcher(argv):
            self.calls.append(argv)
            return answer
        return trust_admin.AdminTrust("linux", launcher)

    def test_install_and_remove_pass_the_full_path_and_the_fingerprint(self):
        admin = self.make()
        admin.install("ca/root.crt", PRINT)
        admin.remove("ca/root.crt", PRINT)
        path = str(Path("ca/root.crt").resolve())
        self.assertEqual([call[-3:] for call in self.calls],
                         [["install", path, PRINT], ["remove", path, PRINT]])

    def test_a_refusal_is_raised_with_its_reason(self):
        with self.assertRaisesRegex(system_ops.SystemOpError, "no tool"):
            self.make((trust.TOOL_MISSING, "")).install("x", PRINT)

    def test_a_program_that_cannot_be_started_is_reported(self):
        def launcher(argv):
            raise OSError("pkexec is gone")
        with self.assertRaisesRegex(system_ops.SystemOpError, "pkexec is gone"):
            trust_admin.AdminTrust("linux", launcher).install("x", PRINT)


class IsTrustedTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.root = proxy_ca.create_root(self.folder / "ca")
        self.path = proxy_ca.certificate_path(self.folder / "ca")
        self.anchors = self.folder / "anchors"
        self.calls = []

    def run_with(self, code):
        def run(command, **options):
            self.calls.append(command)
            return SimpleNamespace(returncode=code, stdout=b"", stderr=b"")
        return run

    def which(self, name):
        return f"/usr/sbin/{name}"

    def anchor(self):
        return trust.anchor_path(self.anchors, self.root)

    def linux(self):
        return trust_admin.is_trusted(
            self.path, "linux", self.run_with(0), self.which, self.anchors)

    def test_linux_trusts_when_the_same_certificate_is_in_the_anchor_folder(self):
        self.assertFalse(self.linux())
        self.anchors.mkdir()
        self.anchor().write_bytes(self.path.read_bytes())
        self.assertTrue(self.linux())
        self.assertEqual(self.calls, [])

    def test_linux_does_not_trust_another_certificate_under_the_same_name(self):
        self.anchors.mkdir()
        self.anchor().write_bytes(b"something else")
        self.assertFalse(self.linux())

    def test_linux_without_an_update_tool_is_not_trusted(self):
        self.assertFalse(trust_admin.is_trusted(
            self.path, "linux", self.run_with(0), lambda name: None, self.anchors))

    def test_windows_looks_the_sha1_up_in_the_machine_store(self):
        self.assertTrue(trust_admin.is_trusted(self.path, "win32", self.run_with(0)))
        sha1 = self.root.fingerprint(hashes.SHA1()).hex()
        self.assertEqual(self.calls, [["certutil", "-store", "Root", sha1]])
        self.assertFalse(trust_admin.is_trusted(self.path, "win32", self.run_with(1)))

    def test_macos_asks_the_system_to_verify_the_certificate(self):
        self.assertTrue(trust_admin.is_trusted(self.path, "darwin", self.run_with(0)))
        self.assertEqual(self.calls, [["security", "verify-cert", "-c", str(self.path),
                                       "-p", "ssl"]])
        self.assertFalse(trust_admin.is_trusted(self.path, "darwin", self.run_with(1)))

    def test_anything_unclear_means_not_trusted(self):
        def broken(command, **options):
            raise subprocess.TimeoutExpired("x", 1)
        self.assertFalse(trust_admin.is_trusted(self.path, "win32", broken))
        self.assertFalse(trust_admin.is_trusted(
            self.folder / "missing.crt", "win32", self.run_with(0)))
        garbage = self.folder / "garbage.crt"
        garbage.write_text("no")
        self.assertFalse(trust_admin.is_trusted(garbage, "darwin", self.run_with(0)))
