"""Which processes listen on TCP ports, and stopping the ones this user started."""

from __future__ import annotations

import errno
import socket
import sys
from dataclasses import dataclass

import psutil

STOPPED = "stopped"
RUNNING = "running"
WAIT = 3
PROTECTED = {
    "linux": {"init", "systemd"},
    "darwin": {"launchd", "kernel_task"},
    "win32": {"system", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe",
              "services.exe", "lsass.exe", "svchost.exe"},
}


class StopError(Exception):
    pass


@dataclass(frozen=True)
class Listener:
    port: int
    address: str
    pid: int | None
    name: str = ""
    user: str = ""
    command: str = ""
    folder: str = ""
    started: float | None = None
    mine: bool = False


def _connections_of(process):
    # psutil before 6.0, as shipped by older Linux releases, calls this connections().
    return getattr(process, "net_connections", None) or process.connections


class Ports:
    def __init__(self, api=psutil, platform=sys.platform):
        self.api = api
        self.platform = platform

    def _gone(self):
        return (self.api.NoSuchProcess, self.api.ZombieProcess)

    def _sockets(self):
        """(pid or None, connection) for every TCP socket this user may see."""
        try:
            return [(c.pid, c) for c in self.api.net_connections("tcp")]
        except self.api.AccessDenied:
            pass
        # macOS gives the full list only to administrators, but lets users read their own.
        found = []
        for process in self.api.process_iter():
            try:
                found += [(process.pid, c) for c in _connections_of(process)("tcp")]
            except (self.api.AccessDenied, *self._gone()):
                continue
        return found

    def _read(self, process, name, default):
        try:
            return getattr(process, name)()
        except (self.api.AccessDenied, OSError, *self._gone()):
            return default

    def _describe(self, pid, me):
        try:
            process = self.api.Process(pid)
        except (self.api.AccessDenied, *self._gone()):
            return {}
        user = self._read(process, "username", "")
        return {
            "name": self._read(process, "name", ""),
            "user": user,
            "command": " ".join(self._read(process, "cmdline", [])),
            "folder": self._read(process, "cwd", ""),
            "started": self._read(process, "create_time", None),
            "mine": bool(user) and user == me,
        }

    def listeners(self):
        addresses = {}
        for pid, connection in self._sockets():
            if connection.status == self.api.CONN_LISTEN:
                found = addresses.setdefault((connection.laddr.port, pid), [])
                if connection.laddr.ip not in found:
                    found.append(connection.laddr.ip)
        me = self._read(self.api.Process(), "username", "")
        details = {pid: self._describe(pid, me) for _port, pid in addresses if pid is not None}
        return [
            Listener(port, ", ".join(sorted(found)), pid, **details.get(pid, {}))
            for (port, pid), found in sorted(
                addresses.items(), key=lambda item: (item[0][0], item[0][1] or 0))
        ]

    def in_use(self, port):
        """Whether the port is taken, even by a process this user cannot see."""
        for family, address in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
            try:
                with socket.socket(family, socket.SOCK_STREAM) as probe:
                    if family == socket.AF_INET6:
                        probe.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                    if self.platform != "win32":
                        # Ignores connections that are only finishing; a listener still fails.
                        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    probe.bind((address, port))
            except OSError as error:
                if error.errno == errno.EADDRINUSE:
                    return True
        for address in ("127.0.0.1", "::1"):
            try:
                socket.create_connection((address, port), timeout=0.2).close()
                return True
            except OSError:
                continue
        return False

    def refusal(self, listener):
        """Why this process must not be stopped from here, or an empty string."""
        if listener.pid is None:
            return "Its process is not visible without administrator rights."
        system = "win32" if self.platform == "win32" else self.platform
        protected = PROTECTED.get(system, PROTECTED["linux"])
        if (listener.pid <= 1 or (system == "win32" and listener.pid == 4)
                or listener.name.lower() in protected):
            return "This is part of the operating system and cannot be stopped here."
        own = self.api.Process()
        if listener.pid in {own.pid, *(p.pid for p in self._read(own, "parents", []))}:
            return "This process runs Hosts Manager."
        if not listener.mine or listener.started is None:
            return "It belongs to another user or the system. Administrator rights are needed."
        return ""

    def warning(self, listener):
        name = listener.name.lower()
        if "docker" in name:
            return ("This port belongs to Docker. Stop the container instead; ending this "
                    "process can stop Docker itself.")
        if self.platform == "darwin" and name == "controlcenter":
            return ("This is the AirPlay Receiver of macOS. Turn it off in System Settings "
                    "instead; macOS starts it again.")
        return ""

    def stop(self, listener, force=False, wait=WAIT):
        """End the process. Returns STOPPED, or RUNNING when it ignored a polite request."""
        reason = self.refusal(listener)
        if reason:
            raise StopError(reason)
        try:
            process = self.api.Process(listener.pid)
            if process.create_time() != listener.started:
                raise StopError(
                    f"PID {listener.pid} now belongs to another process. Refresh the list.")
            if force:
                process.kill()
            else:
                process.terminate()
            try:
                process.wait(wait)
            except self.api.TimeoutExpired:
                if process.status() != self.api.STATUS_ZOMBIE:
                    return RUNNING
        except self._gone():
            return STOPPED
        except self.api.AccessDenied:
            raise StopError("The system says you are not allowed to stop this process.") from None
        return STOPPED
