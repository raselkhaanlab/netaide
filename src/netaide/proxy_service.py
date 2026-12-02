"""Running the private Caddy of the local proxy: start, stop, and recognising its own process.

NetAide only ever starts the Caddy it ships, with its own configuration and data folders, and only
ever stops a process that it can show is the one it started.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

from . import ports, proxy, proxy_ca

START_WAIT = 15
STOP_WAIT = 2
SETTLE = 0.3
CREATE_TIME_SLACK = 1.0
LOG_TAIL = 400


class ProxyServiceError(Exception):
    pass


class PortsBusy(ProxyServiceError):
    def __init__(self, listeners):
        self.listeners = listeners
        super().__init__("Another program already uses a port the proxy needs.")


class Layout:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.ca = self.folder / "ca"
        self.work = self.folder / "caddy"
        self.caddyfile = self.work / "Caddyfile"
        self.store = self.work / "store"
        self.xdg = self.work / "xdg"
        self.pidfile = self.work / "caddy.pid"
        self.log = self.work / "caddy.log"
        self.routes = self.folder / "routes.json"


def reason(log):
    """The most useful line of what Caddy printed before it stopped."""
    lines = [line.strip() for line in log.splitlines() if line.strip()]
    text = ""
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("level") in ("error", "fatal") and row.get("msg"):
            text = str(row["msg"])
            break
    text = text or (lines[-1] if lines else "It printed nothing.")
    if "permission denied" in log.lower():
        text += (" Ports below 1024 need extra permission on this system; "
                 "the installed NetAide sets that up.")
    return text[:LOG_TAIL]


def _atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(data)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _listening(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


class Proxy:
    def __init__(self, folder, caddy, http_port=proxy.HTTP_PORT, https_port=proxy.HTTPS_PORT,
                 command=None, listeners=None, wait=START_WAIT):
        self.layout = Layout(folder)
        self.http_port = http_port
        self.https_port = https_port
        self._command = command or (lambda args: [str(caddy), *args])
        self._listeners = listeners or (lambda: ports.Ports().listeners())
        self._wait = wait
        self._child = None

    def _identity(self):
        try:
            stored = json.loads(self.layout.pidfile.read_text(encoding="utf-8"))
            return int(stored["pid"]), float(stored["started"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _process(self):
        """The running Caddy of this folder, or None. A reused process number is not accepted."""
        identity = self._identity()
        if identity is None:
            return None
        pid, started = identity
        if self._child is not None and self._child.pid == pid and self._child.poll() is not None:
            return None
        try:
            process = psutil.Process(pid)
            if (abs(process.create_time() - started) > CREATE_TIME_SLACK
                    or process.status() == psutil.STATUS_ZOMBIE
                    or str(self.layout.caddyfile) not in process.cmdline()):
                return None
        except (psutil.Error, OSError):
            return None
        return process

    def running(self):
        return self._process() is not None

    def start(self, routes):
        if self.running():
            raise ProxyServiceError("The proxy is already running.")
        if not any(route.enabled for route in routes):
            raise ProxyServiceError("Turn on at least one route first.")
        busy = proxy.conflicts(self._listeners(), wanted=(self.http_port, self.https_port))
        if busy:
            raise PortsBusy(busy)
        layout = self.layout
        try:
            proxy_ca.ensure_root(layout.ca)
        except proxy_ca.CaError as error:
            raise ProxyServiceError(str(error)) from error
        layout.store.mkdir(parents=True, exist_ok=True)
        (layout.xdg / "data").mkdir(parents=True, exist_ok=True)
        (layout.xdg / "config").mkdir(parents=True, exist_ok=True)
        try:
            text = proxy.caddyfile(
                routes, proxy_ca.certificate_path(layout.ca), proxy_ca.key_path(layout.ca),
                layout.store, self.https_port, self.http_port)
        except proxy.ProxyError as error:
            raise ProxyServiceError(str(error)) from error
        _atomic_write(layout.caddyfile, text)
        environment = {
            **os.environ,
            "XDG_DATA_HOME": str(layout.xdg / "data"),
            "XDG_CONFIG_HOME": str(layout.xdg / "config"),
        }
        self._validate(environment)
        return self._spawn(environment)

    def _arguments(self, verb):
        return self._command([verb, "--config", str(self.layout.caddyfile), "--adapter",
                              "caddyfile"])

    def _validate(self, environment):
        try:
            result = subprocess.run(
                self._arguments("validate"), capture_output=True, text=True, errors="replace",
                timeout=30, env=environment, stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError) as error:
            raise ProxyServiceError(f"The proxy program could not be run: {error}") from error
        if result.returncode != 0:
            raise ProxyServiceError(
                f"The proxy configuration was refused: {reason(result.stderr + result.stdout)}")

    def _spawn(self, environment):
        layout = self.layout
        options = {}
        if sys.platform == "win32":
            options["creationflags"] = (
                subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        else:
            options["start_new_session"] = True
        with open(layout.log, "wb") as log:
            try:
                child = subprocess.Popen(
                    self._arguments("run"), stdin=subprocess.DEVNULL, stdout=log,
                    stderr=subprocess.STDOUT, env=environment, cwd=layout.work, **options)
            except OSError as error:
                raise ProxyServiceError(f"The proxy program could not be run: {error}") from error
        self._child = child
        try:
            started = psutil.Process(child.pid).create_time()
        except psutil.Error:
            raise ProxyServiceError(f"The proxy stopped at once: {self._log_reason()}") from None
        _atomic_write(layout.pidfile, json.dumps({"pid": child.pid, "started": started}))
        deadline = time.monotonic() + self._wait
        while time.monotonic() < deadline:
            if child.poll() is not None:
                layout.pidfile.unlink(missing_ok=True)
                raise ProxyServiceError(f"The proxy stopped at once: {self._log_reason()}")
            if _listening(self.https_port):
                # Another program already on the port also answers; wait to see this one stay up.
                time.sleep(SETTLE)
                if child.poll() is not None:
                    layout.pidfile.unlink(missing_ok=True)
                    raise ProxyServiceError(f"The proxy stopped at once: {self._log_reason()}")
                return child.pid
            time.sleep(0.1)
        self._end(child.pid)
        raise ProxyServiceError("The proxy did not start listening in time.")

    def _log_reason(self):
        try:
            return reason(self.layout.log.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return "Its log could not be read."

    def _end(self, pid):
        try:
            process = psutil.Process(pid)
            process.terminate()
            try:
                process.wait(STOP_WAIT)
            except psutil.TimeoutExpired:
                process.kill()
                process.wait(STOP_WAIT)
        except psutil.NoSuchProcess:
            pass
        except psutil.Error as error:
            raise ProxyServiceError(f"The proxy could not be stopped: {error}") from error
        if self._child is not None and self._child.pid == pid:
            self._child.poll()
        self.layout.pidfile.unlink(missing_ok=True)

    def stop(self):
        process = self._process()
        if process is None:
            self.layout.pidfile.unlink(missing_ok=True)
            return False
        self._end(process.pid)
        return True

    def restart(self, routes):
        self.stop()
        return self.start(routes)
