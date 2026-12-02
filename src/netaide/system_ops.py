from __future__ import annotations

import hashlib
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import privileged

WINDOWS_CANCELLED = 1223
HELPER_FLAG = "--helper"
# Installed by the Linux package. A polkit policy names these two programs, which is how the
# password prompt can say what NetAide is asking for.
INSTALLED_APP = Path("/usr/share/netaide")
HELPER_FOLDER = Path("/usr/libexec/netaide")
HOSTS_HELPER = "netaide-hosts-helper"
PORTS_HELPER = "netaide-ports-helper"
TRUST_HELPER = "netaide-trust-helper"
PROXY_PROGRAM = HELPER_FOLDER / "caddy"
HOSTS_PROMPT = "NetAide needs administrator rights to change the hosts file or flush DNS"
PORTS_PROMPT = "NetAide needs administrator rights to see or stop programs that use ports"
TRUST_PROMPT = "NetAide needs administrator rights to trust or remove its local certificate"
# Read once at start, so editing the file while the app runs cannot change what runs as
# administrator. A packaged app has no source file to read.
_HELPER_SOURCE = (
    None if getattr(sys, "frozen", False)
    else Path(privileged.__file__).read_text(encoding="utf-8")
)


class SystemOpError(Exception):
    pass


class Cancelled(SystemOpError):
    pass


class StaleHosts(SystemOpError):
    pass


class FlushFailed(SystemOpError):
    pass


def hosts_path(platform=sys.platform, environ=os.environ):
    if platform == "win32":
        root = environ.get("SystemRoot", r"C:\Windows")
        return root + r"\System32\drivers\etc\hosts"
    return "/etc/hosts"


def is_admin():
    if os.name == "nt":
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    return os.geteuid() == 0


def _applescript_string(value):
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def installed_helper(name):
    """The helper program of an installed package, or None when running any other way."""
    path = HELPER_FOLDER / name
    if Path(__file__).resolve().is_relative_to(INSTALLED_APP) and path.is_file():
        return str(path)
    return None


def helper_command(args):
    # A packaged app has neither a separate Python nor source files, so it re-runs itself.
    if getattr(sys, "frozen", False):
        return [sys.executable, HELPER_FLAG, *args]
    helper = installed_helper(HOSTS_HELPER)
    if helper:
        return [helper, *args]
    return [sys.executable, "-I", "-c", _HELPER_SOURCE, *args]


def elevated_command(argv, platform, which=shutil.which, prompt=HOSTS_PROMPT):
    if platform == "darwin":
        shell = _applescript_string(shlex.join(argv))
        return ["osascript", "-e", f"do shell script {shell} with prompt "
                f"{_applescript_string(prompt)} with administrator privileges"]
    pkexec = which("pkexec")
    if not pkexec:
        raise SystemOpError(
            "pkexec was not found. Install polkit, or start this app with sudo."
        )
    return [pkexec, *argv]


def _run_windows_elevated(argv):
    import ctypes
    from ctypes import wintypes

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", wintypes.ULONG),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hIcon", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040 | 0x00000100  # NOCLOSEPROCESS | NOASYNC
    info.lpVerb = "runas"
    info.lpFile = argv[0]
    info.lpParameters = subprocess.list2cmdline(argv[1:])
    info.lpDirectory = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    info.nShow = 0
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        code = ctypes.get_last_error()
        return code, ctypes.FormatError(code)
    try:
        kernel32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return code.value, ""
    finally:
        kernel32.CloseHandle(info.hProcess)


def launch(argv, platform=sys.platform):
    needs_elevation = not is_admin() and not (platform == "win32" and argv[-1] == "flush")
    if needs_elevation:
        if platform == "win32":
            return _run_windows_elevated(argv)
        argv = elevated_command(argv, platform)
    result = subprocess.run(
        argv,
        capture_output=True,
        text=True,
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return result.returncode, result.stderr


def exit_code(code, platform, stderr):
    """The exit code of the helper itself; the prompt being cancelled raises Cancelled."""
    if platform == "darwin" and code:
        if "(-128)" in stderr:
            raise Cancelled("Administrator prompt was cancelled.")
        tail = stderr.strip().rsplit("(", 1)[-1].rstrip(")")
        if tail.isdigit():
            code = int(tail)
    if (platform == "win32" and code == WINDOWS_CANCELLED) or (
        platform.startswith("linux") and code == 126
    ):
        raise Cancelled("Administrator prompt was cancelled.")
    return code


def check(code, platform, stderr):
    code = exit_code(code, platform, stderr)
    if code == privileged.OK:
        return
    if code == privileged.STALE:
        raise StaleHosts("The hosts file was changed by something else. Nothing was saved.")
    if code == privileged.FLUSH_FAILED:
        raise FlushFailed("The DNS cache could not be flushed.")
    reasons = {
        privileged.TAMPERED: "The pending content changed before it was written. "
        "Nothing was saved.",
        privileged.WRITE_FAILED: "The hosts file could not be written. "
        "Security software or a read-only file system may be blocking it.",
        privileged.FORBIDDEN: "Only the system hosts file may be written as administrator.",
    }
    message = reasons.get(code, f"The administrator command failed (code {code}).")
    raise SystemOpError(f"{message}\n{stderr}".strip())


class System:
    def __init__(self, path=None, platform=sys.platform, launcher=None):
        self.path = path or hosts_path(platform)
        self.platform = platform
        self._launcher = launcher or (lambda argv: launch(argv, platform))

    def read(self):
        return Path(self.path).read_bytes().decode("utf-8", "surrogateescape")

    def _helper(self, *args):
        try:
            argv = helper_command(args)
            code, stderr = self._launcher(argv)
        except OSError as error:
            raise SystemOpError(str(error)) from error
        check(code, self.platform, stderr)

    def flush(self):
        self._helper("flush")

    def save(self, new_text, old_text):
        new = new_text.encode("utf-8", "surrogateescape")
        old = old_text.encode("utf-8", "surrogateescape")
        handle, temp = tempfile.mkstemp(prefix="netaide-")
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(new)
            arguments = (
                os.path.abspath(self.path),
                temp,
                hashlib.sha256(new).hexdigest(),
                hashlib.sha256(old).hexdigest(),
            )
            if self._is_system_file():
                self._helper("apply", *arguments)
            else:
                self._save_as_user(arguments)
        finally:
            os.unlink(temp)

    def _is_system_file(self):
        system = os.path.abspath(hosts_path(self.platform))
        return os.path.normcase(os.path.abspath(self.path)) == os.path.normcase(system)

    def _save_as_user(self, arguments):
        """Another file is written with the user's own rights; only the flush is elevated."""
        check(privileged.apply(*arguments), "linux", "")
        try:
            self.flush()
        except SystemOpError as error:
            raise FlushFailed(str(error)) from error
