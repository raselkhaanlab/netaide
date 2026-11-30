"""Asking the administrator helper in ports.py for the full list, or to stop a process."""

from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path

import psutil

from . import ports, system_ops

HELPER_FLAG = "--helper-ports"
# Read once at start, so editing the file while the app runs cannot change what runs as
# administrator. A packaged app has no source file to read.
_HELPER_SOURCE = (
    None if getattr(sys, "frozen", False)
    else Path(ports.__file__).read_text(encoding="utf-8")
)


def helper_command(args):
    if getattr(sys, "frozen", False):
        return [sys.executable, HELPER_FLAG, *args]
    helper = system_ops.installed_helper(system_ops.PORTS_HELPER)
    if helper:
        return [helper, *args]
    return [sys.executable, "-I", "-c", _HELPER_SOURCE, *args]


def windows_launch(argv, elevate):
    """Run the elevated helper and receive its answer over a connection on this computer."""
    token = secrets.token_hex(16)
    received = []
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(0.2)
        finished = threading.Event()

        def receive():
            while not received:
                try:
                    connection, _address = server.accept()
                except TimeoutError:
                    if finished.is_set():
                        return
                    continue
                except OSError:
                    return
                with connection:
                    connection.settimeout(10)
                    try:
                        with connection.makefile("rb") as stream:
                            sender, _newline, body = stream.read().partition(b"\n")
                    except OSError:
                        continue
                if secrets.compare_digest(sender, token.encode()):
                    received.append(body.decode("utf-8", "replace"))

        reader = threading.Thread(target=receive, daemon=True)
        reader.start()
        # The reply options go ahead of the command, after the program and its own arguments.
        start = argv.index(HELPER_FLAG) + 1 if HELPER_FLAG in argv else 4
        full = [*argv[:start], "--reply", str(server.getsockname()[1]), token, *argv[start:]]
        try:
            code, error = elevate(full)
        finally:
            finished.set()
            reader.join(15)
    return code, received[0] if received else "", error


def launch(argv, platform=sys.platform):
    if platform == "win32":
        return windows_launch(argv, lambda full: system_ops.launch(full, platform))
    if not system_ops.is_admin():
        argv = system_ops.elevated_command(argv, platform, prompt=system_ops.PORTS_PROMPT)
    result = subprocess.run(argv, capture_output=True, text=True, errors="replace")
    return result.returncode, result.stdout, result.stderr


class AdminPorts:
    def __init__(self, platform=sys.platform, launcher=None, me=None):
        self.platform = platform
        self._launcher = launcher or (lambda argv: launch(argv, platform))
        self._me = me

    def _user(self):
        if self._me is None:
            self._me = psutil.Process(os.getpid()).username()
        return self._me

    def _ask(self, *args):
        try:
            argv = helper_command(["--app", str(os.getpid()), *args])
            code, output, error = self._launcher(argv)
        except OSError as problem:
            raise system_ops.SystemOpError(str(problem)) from problem
        system_ops.check(code, self.platform, error)
        try:
            answer = json.loads(output)
            if "error" in answer:
                raise ports.StopError(answer["error"])
            me = self._user()
            found = [ports.Listener(**row) for row in answer["listeners"]]
        except (ValueError, TypeError, KeyError):
            raise system_ops.SystemOpError(
                "The answer of the administrator command could not be read.") from None
        # The helper ran as administrator, so "mine" is decided again for this user.
        found = [replace(f, mine=bool(f.user) and f.user == me) for f in found]
        return answer.get("result"), found

    def listeners(self):
        return self._ask("list")[1]

    def stop(self, listener, force=False, settle=1.0):
        return self._ask(
            "stop", str(listener.pid), repr(listener.started), "1" if force else "0", str(settle))
