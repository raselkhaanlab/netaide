import errno
import hashlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from netaide import ports_admin, privileged, system_ops


def digest(data):
    return hashlib.sha256(data).hexdigest()


class FakeRun:
    def __init__(self, codes=None):
        self.codes = codes or {}
        self.commands = []

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        code = self.codes.get(command[0], 0)
        if code is None:
            raise FileNotFoundError(command[0])
        return subprocess.CompletedProcess(command, code, b"", b"")


class FlushTest(unittest.TestCase):
    def test_windows(self):
        run = FakeRun()
        self.assertEqual(privileged.flush("win32", run), privileged.OK)
        self.assertEqual(run.commands, [["ipconfig", "/flushdns"]])

    def test_macos_needs_both_commands(self):
        run = FakeRun({"killall": 1})
        self.assertEqual(privileged.flush("darwin", run), privileged.FLUSH_FAILED)
        self.assertEqual(
            run.commands,
            [["dscacheutil", "-flushcache"], ["killall", "-HUP", "mDNSResponder"]],
        )

    def test_linux_succeeds_if_any_cache_service_flushes(self):
        run = FakeRun({"nscd": None, "pkill": 1})
        self.assertEqual(privileged.flush("linux", run), privileged.OK)
        self.assertEqual(len(run.commands), 3)

    def test_linux_fails_if_nothing_flushes(self):
        run = FakeRun({"resolvectl": 1, "nscd": None, "pkill": 1})
        self.assertEqual(privileged.flush("linux", run), privileged.FLUSH_FAILED)


class ApplyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.hosts = Path(folder.name, "hosts")
        self.new = Path(folder.name, "new")
        self.hosts.write_bytes(b"old\n")
        self.new.write_bytes(b"new\n")

    def apply(self, new_sha=None, old_sha=None, run=None):
        argv = ["apply", str(self.hosts), str(self.new),
                new_sha or digest(b"new\n"), old_sha or digest(b"old\n")]
        return privileged.main(argv, "linux", run or FakeRun(), allowed=str(self.hosts))

    def backup(self):
        return Path(str(self.hosts) + privileged.BACKUP_SUFFIX)

    def test_refuses_any_file_but_the_system_hosts_file(self):
        argv = ["apply", str(self.hosts), str(self.new), digest(b"new\n"), digest(b"old\n")]
        run = FakeRun()
        self.assertEqual(privileged.main(argv, "linux", run), privileged.FORBIDDEN)
        self.assertEqual(self.hosts.read_bytes(), b"old\n")
        self.assertEqual(run.commands, [])
        self.assertFalse(self.backup().exists())

    def test_system_hosts_path_ignores_the_environment(self):
        self.assertEqual(privileged.system_hosts_path("linux"), "/etc/hosts")
        self.assertEqual(privileged.system_hosts_path("darwin"), "/etc/hosts")
        with mock.patch.dict(os.environ, {"SystemRoot": r"X:\evil"}):
            self.assertNotIn("evil", privileged.system_hosts_path("win32"))

    @unittest.skipIf(os.name == "nt", "needs symlink permission")
    def test_backup_never_writes_through_a_symlink(self):
        victim = self.hosts.with_name("victim")
        victim.write_bytes(b"precious")
        self.backup().symlink_to(victim)
        self.assertEqual(self.apply(), privileged.OK)
        self.assertEqual(victim.read_bytes(), b"precious")
        self.assertFalse(self.backup().is_symlink())
        self.assertEqual(self.backup().read_bytes(), b"old\n")

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_replaces_the_file_whole_and_keeps_permissions(self):
        self.hosts.chmod(0o640)
        before = self.hosts.stat().st_ino
        self.assertEqual(self.apply(), privileged.OK)
        self.assertNotEqual(self.hosts.stat().st_ino, before)
        self.assertEqual(self.hosts.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.backup().stat().st_mode & 0o777, 0o640)
        self.assertEqual(
            sorted(p.name for p in self.hosts.parent.iterdir()),
            sorted(["hosts", "new", self.backup().name]))

    def test_failed_replace_keeps_the_old_file_and_leaves_no_temp(self):
        # Patched at the swap itself: Windows replaces files with another call than os.replace.
        real = privileged._swap

        def fail_for_hosts(temp, path):
            if str(path) == os.path.realpath(self.hosts):
                raise PermissionError("denied")
            return real(temp, path)

        with mock.patch.object(privileged, "_swap", fail_for_hosts), \
                redirect_stderr(io.StringIO()):
            self.assertEqual(self.apply(), privileged.WRITE_FAILED)
        self.assertEqual(self.hosts.read_bytes(), b"old\n")
        self.assertEqual(len(list(self.hosts.parent.iterdir())), 3)

    def test_writes_in_place_when_the_file_is_a_mount_point(self):
        real = os.replace

        def busy_hosts(source, target):
            if str(target) == os.path.realpath(self.hosts):
                raise OSError(errno.EBUSY, "busy")
            return real(source, target)

        with mock.patch.object(privileged.os, "replace", busy_hosts):
            self.assertEqual(self.apply(), privileged.OK)
        self.assertEqual(self.hosts.read_bytes(), b"new\n")

    def test_writes_backs_up_and_flushes(self):
        run = FakeRun()
        self.assertEqual(self.apply(run=run), privileged.OK)
        self.assertEqual(self.hosts.read_bytes(), b"new\n")
        self.assertEqual(Path(str(self.hosts) + privileged.BACKUP_SUFFIX).read_bytes(), b"old\n")
        self.assertTrue(run.commands)

    def test_refuses_content_that_was_swapped(self):
        self.assertEqual(self.apply(new_sha=digest(b"x")), privileged.TAMPERED)
        self.assertEqual(self.hosts.read_bytes(), b"old\n")

    def test_refuses_if_hosts_changed_since_load(self):
        self.assertEqual(self.apply(old_sha=digest(b"x")), privileged.STALE)
        self.assertEqual(self.hosts.read_bytes(), b"old\n")

    def test_reports_write_failure(self):
        self.hosts.unlink()
        self.hosts.mkdir()
        with redirect_stderr(io.StringIO()):
            self.assertEqual(self.apply(), privileged.WRITE_FAILED)

    def test_reports_flush_failure_after_writing(self):
        run = FakeRun({"resolvectl": 1, "nscd": 1, "pkill": 1})
        self.assertEqual(self.apply(run=run), privileged.FLUSH_FAILED)
        self.assertEqual(self.hosts.read_bytes(), b"new\n")

    def test_helper_code_is_fixed_when_the_app_starts(self):
        before = system_ops.helper_command(["flush"])
        with mock.patch.object(Path, "read_text", return_value="raise SystemExit('changed')"):
            self.assertEqual(system_ops.helper_command(["flush"]), before)

    def test_source_runs_standalone_as_inline_code(self):
        source = Path(privileged.__file__).read_text(encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-I", "-c", source, "apply", str(self.hosts), str(self.new),
             "wrong", "wrong"]
        )
        self.assertEqual(result.returncode, privileged.FORBIDDEN)


class PathTest(unittest.TestCase):
    def test_per_platform(self):
        self.assertEqual(system_ops.hosts_path("linux", {}), "/etc/hosts")
        self.assertEqual(system_ops.hosts_path("darwin", {}), "/etc/hosts")
        self.assertEqual(
            system_ops.hosts_path("win32", {"SystemRoot": r"D:\Win"}),
            r"D:\Win\System32\drivers\etc\hosts",
        )


class InstalledHelperTest(unittest.TestCase):
    """The Linux package ships helper programs so the password prompt can name the app."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = Path(folder.name, "share").resolve()
        self.helpers = Path(folder.name, "libexec")
        self.helpers.mkdir()
        for name in (system_ops.HOSTS_HELPER, system_ops.PORTS_HELPER):
            (self.helpers / name).write_text("#!/bin/sh\n")
        patches = (
            mock.patch.object(system_ops, "INSTALLED_APP", self.app),
            mock.patch.object(system_ops, "HELPER_FOLDER", self.helpers),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def installed(self):
        module = self.app / "netaide" / "system_ops.py"
        return mock.patch.object(system_ops, "__file__", str(module))

    def test_the_installed_app_runs_its_installed_helpers(self):
        with self.installed():
            self.assertEqual(
                system_ops.helper_command(["flush"]),
                [str(self.helpers / system_ops.HOSTS_HELPER), "flush"])
            self.assertEqual(
                ports_admin.helper_command(["list"]),
                [str(self.helpers / system_ops.PORTS_HELPER), "list"])

    def test_a_run_from_source_keeps_its_own_code(self):
        self.assertEqual(system_ops.helper_command(["flush"])[:3], [sys.executable, "-I", "-c"])
        self.assertEqual(ports_admin.helper_command(["list"])[:3], [sys.executable, "-I", "-c"])

    def test_without_the_helper_file_the_source_is_used(self):
        (self.helpers / system_ops.HOSTS_HELPER).unlink()
        with self.installed():
            self.assertEqual(
                system_ops.helper_command(["flush"])[:3], [sys.executable, "-I", "-c"])


class ElevationTest(unittest.TestCase):
    def test_linux_uses_pkexec(self):
        command = system_ops.elevated_command(["py", "-c", "x"], "linux", lambda n: "/usr/bin/" + n)
        self.assertEqual(command, ["/usr/bin/pkexec", "py", "-c", "x"])

    def test_linux_without_pkexec_explains(self):
        with self.assertRaises(system_ops.SystemOpError):
            system_ops.elevated_command(["py"], "linux", lambda n: None)

    def test_macos_quotes_for_shell_and_applescript(self):
        command = system_ops.elevated_command(
            ["py", "-c", 'a = "b\\n"\nc', "/my dir/f"], "darwin", None
        )
        self.assertEqual(command[:2], ["osascript", "-e"])
        script = command[2]
        self.assertNotIn("\n", script)
        self.assertTrue(script.startswith('do shell script "py -c '))
        self.assertTrue(script.endswith(
            "'/my dir/f'\" with prompt \"NetAide needs administrator rights to change the hosts "
            "file or flush DNS\" with administrator privileges"))
        self.assertIn('a = \\"b\\\\n\\"\\nc', script)


class OutcomeTest(unittest.TestCase):
    def test_success(self):
        self.assertIsNone(system_ops.check(privileged.OK, "linux", ""))

    def test_cancelled_prompt(self):
        for platform, code, stderr in [
            ("linux", 126, ""),
            ("darwin", 1, "execution error: User canceled. (-128)"),
            ("win32", system_ops.WINDOWS_CANCELLED, ""),
        ]:
            with self.subTest(platform=platform), self.assertRaises(system_ops.Cancelled):
                system_ops.check(code, platform, stderr)

    def test_macos_exit_status_is_read_from_message(self):
        with self.assertRaises(system_ops.StaleHosts):
            system_ops.check(1, "darwin", f"execution error:  ({privileged.STALE})\n")

    def test_flush_failure_is_distinct(self):
        with self.assertRaises(system_ops.FlushFailed):
            system_ops.check(privileged.FLUSH_FAILED, "linux", "")

    def test_unknown_failure_keeps_detail(self):
        with self.assertRaisesRegex(system_ops.SystemOpError, "boom"):
            system_ops.check(99, "linux", "boom")


class SaveTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.hosts = Path(folder.name, "hosts")
        self.hosts.write_bytes(b"1.1.1.1 a \xff\r\n")
        self.calls = []
        self.status = None

    def launcher(self, argv):
        self.calls.append(argv)
        args = argv[argv.index("-c") + 2:]
        if self.status is not None:
            return self.status, ""
        return privileged.main(args, "linux", FakeRun(), allowed=str(self.hosts)), ""

    def save(self, as_system_file):
        ops = system_ops.System(str(self.hosts), "linux", self.launcher)
        text = ops.read()
        target = str(self.hosts) if as_system_file else "/etc/hosts"
        with mock.patch.object(system_ops, "hosts_path", return_value=target):
            ops.save(text + "2.2.2.2 b\r\n", text)

    def test_system_file_goes_through_the_helper_and_removes_temp_file(self):
        self.save(True)
        self.assertEqual(self.hosts.read_bytes(), b"1.1.1.1 a \xff\r\n2.2.2.2 b\r\n")
        self.assertIn("apply", self.calls[0])
        self.assertFalse(Path(self.calls[0][-3]).exists())

    def test_other_file_is_written_without_elevation_and_only_flush_is_elevated(self):
        self.save(False)
        self.assertEqual(self.hosts.read_bytes(), b"1.1.1.1 a \xff\r\n2.2.2.2 b\r\n")
        self.assertEqual([c[-1] for c in self.calls], ["flush"])

    def test_cancelled_flush_after_writing_other_file_is_not_reported_as_unchanged(self):
        self.status = 126
        with self.assertRaises(system_ops.FlushFailed):
            self.save(False)
        self.assertIn(b"2.2.2.2 b", self.hosts.read_bytes())

    def test_flush_passes_flush_action(self):
        ops = system_ops.System(
            str(self.hosts), "linux", lambda argv: (self.calls.append(argv) or 0, ""))
        ops.flush()
        self.assertEqual(self.calls[0][-1], "flush")


if __name__ == "__main__":
    unittest.main()
