import hashlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from hosts_manager import privileged, system_ops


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
        return privileged.main(argv, "linux", run or FakeRun())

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

    def test_source_runs_standalone_as_inline_code(self):
        source = Path(privileged.__file__).read_text(encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-I", "-c", source, "apply", str(self.hosts), str(self.new),
             "wrong", "wrong"]
        )
        self.assertEqual(result.returncode, privileged.TAMPERED)


class PathTest(unittest.TestCase):
    def test_per_platform(self):
        self.assertEqual(system_ops.hosts_path("linux", {}), "/etc/hosts")
        self.assertEqual(system_ops.hosts_path("darwin", {}), "/etc/hosts")
        self.assertEqual(
            system_ops.hosts_path("win32", {"SystemRoot": r"D:\Win"}),
            r"D:\Win\System32\drivers\etc\hosts",
        )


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
        self.assertTrue(script.endswith("'/my dir/f'\" with administrator privileges"))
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


@unittest.skipIf(os.name == "nt", "POSIX permissions")
class SaveTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.hosts = Path(folder.name, "hosts")
        self.hosts.write_bytes(b"1.1.1.1 a \xff\r\n")
        self.calls = []

    def launcher(self, argv):
        self.calls.append(argv)
        args = argv[argv.index("-c") + 2:]
        self.new_content = Path(args[2]).read_bytes()
        return privileged.main(args, "linux", FakeRun()), ""

    def test_round_trip_preserves_bytes_and_removes_temp_file(self):
        ops = system_ops.System(str(self.hosts), "linux", self.launcher)
        text = ops.read()
        saved = ops.save(text + "2.2.2.2 b\r\n", text)
        self.assertIsNone(saved)
        self.assertEqual(self.hosts.read_bytes(), b"1.1.1.1 a \xff\r\n2.2.2.2 b\r\n")
        self.assertFalse(Path(self.calls[0][-3]).exists())

    def test_flush_passes_flush_action(self):
        ops = system_ops.System(
            str(self.hosts), "linux", lambda argv: (self.calls.append(argv) or 0, ""))
        ops.flush()
        self.assertEqual(self.calls[0][-1], "flush")


if __name__ == "__main__":
    unittest.main()
