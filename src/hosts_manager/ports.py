"""Which processes listen on TCP ports, and stopping them.

This file also runs on its own, from source text, as the administrator helper for the Ports page,
so it must not import anything else from this package.
"""

from __future__ import annotations

import errno
import json
import re
import socket
import sys
import time
from dataclasses import asdict, dataclass

import psutil

STOPPED = "stopped"
RUNNING = "running"
WAIT = 3
PROTECTED = {
    "linux": {"init", "systemd"},
    "darwin": {"launchd", "kernel_task", "mdnsresponder", "configd", "windowserver",
               "loginwindow", "opendirectoryd"},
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
    service: str = ""
    container: str = ""


def _read_cgroup(pid):
    try:
        with open(f"/proc/{pid}/cgroup", encoding="utf-8", errors="replace") as file:
            return file.read()
    except OSError:
        return ""


def _group_details(text):
    """The system service and Docker container named by a Linux control group."""
    container = re.search(r"docker[-/]([0-9a-f]{12,64})", text)
    service = re.search(r":/system\.slice/(?:[^\n]*/)?([A-Za-z0-9@_.\-]+\.service)", text)
    return {
        "service": service.group(1) if service else "",
        "container": container.group(1)[:12] if container else "",
    }


def _connections_of(process):
    # psutil before 6.0, as shipped by older Linux releases, calls this connections().
    return getattr(process, "net_connections", None) or process.connections


class Ports:
    def __init__(self, api=psutil, platform=sys.platform, cgroup=_read_cgroup, keep=()):
        self.api = api
        self.platform = platform
        self._cgroup = cgroup
        # Processes that must survive besides this one: the app, when this is its helper.
        self.keep = tuple(keep)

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
        group = _group_details(self._cgroup(pid)) if self.platform.startswith("linux") else {}
        return {
            **group,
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

    def _protected(self, listener):
        system = self.platform if self.platform in PROTECTED else "linux"
        name = listener.name.lower()
        return (
            listener.pid <= 1 or (system == "win32" and listener.pid == 4)
            or name in PROTECTED[system] or (system == "linux" and name.startswith("systemd"))
        )

    def _own(self):
        found = set()
        for pid in (None, *self.keep):
            try:
                process = self.api.Process(pid)
            except (self.api.AccessDenied, *self._gone()):
                continue
            found |= {process.pid, *(p.pid for p in self._read(process, "parents", []))}
        return found | set(self.keep)

    def remedy(self, listener, admin=False):
        """(reason, command) when something else should be stopped than this process."""
        if listener.container:
            return ("This runs in a Docker container. Stop the container instead.",
                    f"docker stop {listener.container}")
        if "docker" in listener.name.lower():
            return ("This port belongs to Docker. Stop the container that publishes it.",
                    f"docker ps --filter publish={listener.port}")
        # A program this user started stays theirs even when a service such as cron ran it. As
        # administrator "mine" would mean root's, so every service counts.
        if listener.service and (admin or not listener.mine):
            return (f"This is the service {listener.service}. Stop the service, or it may "
                    "start again.", f"sudo systemctl stop {listener.service}")
        return None

    def refusal(self, listener, admin=False):
        """Why this process must not be stopped, or an empty string."""
        if listener.pid is None:
            return "Its process is not visible without administrator rights."
        if self._protected(listener):
            return "This is part of the operating system and cannot be stopped here."
        if listener.pid in self._own():
            return "This process runs Hosts Manager."
        other = self.remedy(listener, admin)
        if other:
            return other[0]
        if not admin and (not listener.mine or listener.started is None):
            return "It belongs to another user or the system. Administrator rights are needed."
        if listener.started is None:
            return "The process cannot be identified safely."
        return ""

    def warning(self, listener):
        if self.platform == "darwin" and listener.name.lower() == "controlcenter":
            return ("This is the AirPlay Receiver of macOS. Turn it off in System Settings "
                    "instead; macOS starts it again.")
        return ""

    def stop(self, listener, force=False, wait=WAIT, admin=False):
        """End the process. Returns STOPPED, or RUNNING when it ignored a polite request."""
        reason = self.refusal(listener, admin)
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


def admin(arguments, source):
    """The only two things done as administrator: list the ports, or stop one listener.

    Nothing the caller says about the process is trusted: it is looked up and checked again.
    """
    unclear = StopError("The administrator request was not understood.")
    if arguments == ["list"]:
        return {"listeners": [asdict(f) for f in source.listeners()]}
    if len(arguments) != 5 or arguments[0] != "stop":
        raise unclear
    try:
        pid, started = int(arguments[1]), float(arguments[2])
        force, settle = arguments[3] == "1", min(max(float(arguments[4]), 0), 5)
    except ValueError:
        raise unclear from None
    found = next((f for f in source.listeners() if f.pid == pid), None)
    if found is None:
        if source.api.pid_exists(pid):
            raise StopError(f"PID {pid} is no longer listening. Refresh the list.")
        result = STOPPED
    elif found.started != started:
        raise StopError(f"PID {pid} now belongs to another process. Refresh the list.")
    else:
        result = source.stop(found, force=force, admin=True)
    if result == STOPPED:
        time.sleep(settle)
    return {"result": result, "listeners": [asdict(f) for f in source.listeners()]}


def main(argv):
    arguments, keep, reply = list(argv), [], None
    try:
        if arguments[:1] == ["--reply"]:
            reply = (int(arguments[1]), arguments[2])
            del arguments[:3]
        if arguments[:1] == ["--app"]:
            keep = [int(arguments[1])]
            del arguments[:2]
        answer = admin(arguments, Ports(keep=keep))
    except Exception as error:
        answer = {"error": str(error) or type(error).__name__}
    body = json.dumps(answer)
    if reply is None:
        print(body)
    else:
        # Windows gives an elevated program no output pipe back to the one that started it.
        with socket.create_connection(("127.0.0.1", reply[0]), timeout=10) as connection:
            connection.sendall(f"{reply[1]}\n{body}".encode())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
