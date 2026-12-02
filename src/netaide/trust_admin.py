"""Asking the administrator helper in trust.py to trust the proxy's root certificate, or to stop."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes

from . import system_ops, trust

HELPER_FLAG = "--helper-trust"
REASONS = {
    trust.BAD_REQUEST: "The administrator request was not understood.",
    trust.NOT_ACCEPTABLE: "The certificate was not accepted by the administrator command.",
    trust.TOOL_MISSING: "This system has no tool to update its trusted certificates.",
    trust.TOOL_FAILED: "The system's certificate tool failed.",
    trust.WRITE_FAILED: "The certificate could not be saved.",
}
# Read once at start, so editing the file while the app runs cannot change what runs as
# administrator. A packaged app has no source file to read.
_HELPER_SOURCE = (
    None if getattr(sys, "frozen", False)
    else Path(trust.__file__).read_text(encoding="utf-8")
)


def helper_command(args):
    if getattr(sys, "frozen", False):
        return [sys.executable, HELPER_FLAG, *args]
    helper = system_ops.installed_helper(system_ops.TRUST_HELPER)
    if helper:
        return [helper, *args]
    return [sys.executable, "-I", "-c", _HELPER_SOURCE, *args]


def launch(argv, platform=sys.platform):
    if platform == "win32":
        return system_ops.launch(argv, platform)
    if not system_ops.is_admin():
        argv = system_ops.elevated_command(argv, platform, prompt=system_ops.TRUST_PROMPT)
    result = subprocess.run(argv, capture_output=True, text=True, errors="replace")
    return result.returncode, result.stderr


def check(code, platform, stderr):
    code = system_ops.exit_code(code, platform, stderr)
    if code == trust.OK:
        return
    reason = REASONS.get(code, f"The administrator command failed (code {code}).")
    detail = stderr.strip()
    raise system_ops.SystemOpError(f"{reason}\n{detail}" if detail else reason)


class AdminTrust:
    def __init__(self, platform=sys.platform, launcher=None):
        self.platform = platform
        self._launcher = launcher or (lambda argv: launch(argv, platform))

    def _ask(self, verb, certificate, fingerprint):
        try:
            code, stderr = self._launcher(
                helper_command([verb, str(Path(certificate).resolve()), fingerprint]))
        except OSError as error:
            raise system_ops.SystemOpError(str(error)) from error
        check(code, self.platform, stderr)

    def install(self, certificate, fingerprint):
        self._ask("install", certificate, fingerprint)

    def remove(self, certificate, fingerprint):
        self._ask("remove", certificate, fingerprint)


def is_trusted(certificate_path, platform=sys.platform, run=subprocess.run,
               which=shutil.which, folder=None):
    """Whether the system trusts this root. Asks without administrator rights; False if unsure."""
    try:
        certificate = x509.load_pem_x509_certificate(Path(certificate_path).read_bytes())
        if platform == "win32":
            command = ["certutil", "-store", "Root",
                       certificate.fingerprint(hashes.SHA1()).hex()]
        elif platform == "darwin":
            command = ["security", "verify-cert", "-c", str(certificate_path), "-p", "ssl"]
        else:
            target, _update = trust.linux_target(folder, which)
            anchor = trust.anchor_path(target, certificate)
            return anchor.is_file() and anchor.read_bytes() == trust.pem_bytes(certificate)
        result = run(command, stdin=subprocess.DEVNULL, capture_output=True,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=20)
    except (OSError, ValueError, subprocess.SubprocessError, trust.Refusal):
        return False
    return result.returncode == 0
