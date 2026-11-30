import json
import socket
import subprocess
import sys
import threading
import unittest
from unittest import mock

from netaide import ports, ports_admin, system_ops

ROW = {
    "port": 8080, "address": "127.0.0.1", "pid": 10, "name": "java", "user": "ci",
    "command": "java -jar a.jar", "folder": "/srv", "started": 100.25, "mine": True,
    "service": "", "container": "",
}


class ClientTest(unittest.TestCase):
    def client(self, reply, code=0, stderr="", platform="linux"):
        self.calls = []

        def launcher(argv):
            self.calls.append(argv)
            return code, reply if isinstance(reply, str) else json.dumps(reply), stderr

        return ports_admin.AdminPorts(platform, launcher, me="me")

    def test_lists_and_decides_ownership_for_this_user(self):
        found = self.client({"listeners": [ROW, {**ROW, "user": "me", "mine": False}]}).listeners()
        self.assertEqual([(f.name, f.mine, f.started) for f in found],
                         [("java", False, 100.25), ("java", True, 100.25)])
        self.assertEqual(self.calls[0][-1], "list")
        self.assertIn("--app", self.calls[0])

    def test_stop_sends_the_exact_identity(self):
        client = self.client({"result": ports.STOPPED, "listeners": []})
        listener = ports.Listener(8080, "x", 10, started=1700000000.1234567)
        self.assertEqual(client.stop(listener, force=True, settle=1.0), (ports.STOPPED, []))
        self.assertEqual(self.calls[0][-5:], ["stop", "10", "1700000000.1234567", "1", "1.0"])

    def test_cancelled_prompt_and_failures(self):
        with self.assertRaises(system_ops.Cancelled):
            self.client("", 126).listeners()
        with self.assertRaises(system_ops.Cancelled):
            self.client("", 1, "User canceled. (-128)", "darwin").listeners()
        with self.assertRaisesRegex(system_ops.SystemOpError, "failed"):
            self.client("", 1).listeners()
        with self.assertRaisesRegex(system_ops.SystemOpError, "could not be read"):
            self.client("not json").listeners()
        with self.assertRaisesRegex(ports.StopError, "refused"):
            self.client({"error": "refused"}).listeners()

    def test_packaged_app_relaunches_itself(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            argv = ports_admin.helper_command(["list"])
        self.assertEqual(argv, [sys.executable, "--helper-ports", "list"])


class PromptTest(unittest.TestCase):
    def test_macos_prompt_says_what_the_ports_helper_does(self):
        with mock.patch.object(system_ops, "is_admin", return_value=False), \
                mock.patch.object(ports_admin.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "{}", "")
            ports_admin.launch(["helper"], "darwin")
        self.assertIn(
            "NetAide needs administrator rights to see or stop programs that use ports",
            run.call_args.args[0][2])


class HelperProgramTest(unittest.TestCase):
    """The helper runs from source text alone; here without administrator rights."""

    def test_runs_standalone_and_prints_one_line_of_json(self):
        result = subprocess.run(
            ports_admin.helper_command(["--app", "1", "list"]), capture_output=True, text=True,
            timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.strip().splitlines()), 1)
        self.assertIn("listeners", json.loads(result.stdout))

    def test_reports_refusals_as_data(self):
        result = subprocess.run(
            ports_admin.helper_command(["stop", "x"]), capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("not understood", json.loads(result.stdout)["error"])

    def test_can_reply_over_a_local_connection(self):
        received = []
        with socket.create_server(("127.0.0.1", 0)) as server:
            def accept():
                connection, _address = server.accept()
                with connection, connection.makefile("rb") as stream:
                    received.append(stream.read())

            thread = threading.Thread(target=accept, daemon=True)
            thread.start()
            code = ports.main(
                ["--reply", str(server.getsockname()[1]), "secret", "stop", "x"])
            thread.join(5)
        self.assertEqual(code, 0)
        token, body = received[0].split(b"\n", 1)
        self.assertEqual(token, b"secret")
        self.assertIn("error", json.loads(body))

    def test_windows_collects_the_reply_from_the_elevated_helper(self):
        def elevate(argv):
            return subprocess.run(argv, timeout=60).returncode, ""

        code, output, _error = ports_admin.windows_launch(
            ports_admin.helper_command(["list"]), elevate)
        self.assertEqual(code, 0)
        self.assertIn("listeners", json.loads(output))

    def test_windows_cancel_returns_without_waiting_for_a_reply(self):
        code, output, _error = ports_admin.windows_launch(
            ports_admin.helper_command(["list"]), lambda argv: (1223, "cancelled"))
        self.assertEqual((code, output), (1223, ""))


if __name__ == "__main__":
    unittest.main()
