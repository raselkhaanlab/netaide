"""Putting the root certificate of the local proxy into the system's trust list, or taking it out.

This file runs on its own, as administrator, from source text, so it must not import anything
else from this package. It installs one kind of certificate only, the NetAide Local CA limited to
.test and .localhost, and it decides that itself from the certificate, not from what it is told.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

OK = 0
BAD_REQUEST = 30
NOT_ACCEPTABLE = 31
TOOL_MISSING = 32
TOOL_FAILED = 33
WRITE_FAILED = 34

NAME = "NetAide Local CA"
PERMITTED = frozenset({"test", "localhost"})
MAX_BYTES = 16 * 1024
MAC_KEYCHAIN = "/Library/Keychains/System.keychain"
DEBIAN_FOLDER = "/usr/local/share/ca-certificates"
RED_HAT_FOLDERS = ("/etc/pki/ca-trust/source/anchors", "/etc/ca-certificates/trust-source/anchors")
FINGERPRINT = re.compile(r"[0-9a-f]{64}")


class Refusal(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _utc(certificate, name):
    value = getattr(certificate, f"{name}_utc", None)
    return value if value is not None else getattr(certificate, name).replace(tzinfo=timezone.utc)


def problem(certificate, now=None, expired_ok=False):
    """Why this is not the NetAide root, or None when it is."""
    try:
        basic = certificate.extensions.get_extension_for_class(x509.BasicConstraints)
        names = certificate.extensions.get_extension_for_class(x509.NameConstraints)
        usage = certificate.extensions.get_extension_for_class(x509.KeyUsage)
        common = certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        key = certificate.public_key()
    except (x509.ExtensionNotFound, ValueError):
        return "it does not have the settings of the NetAide root"
    permitted = list(names.value.permitted_subtrees or ())
    if (not basic.critical or not basic.value.ca or not usage.value.key_cert_sign
            or not names.critical or names.value.excluded_subtrees
            or {getattr(item, "value", None) for item in permitted} != PERMITTED
            or len(permitted) != len(PERMITTED)
            or [item.value for item in common] != [NAME]
            or certificate.issuer != certificate.subject):
        return "it is not the NetAide root limited to .test and .localhost"
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        return "it does not use the key type of the NetAide root"
    try:
        key.verify(certificate.signature, certificate.tbs_certificate_bytes,
                   ec.ECDSA(certificate.signature_hash_algorithm))
    except (InvalidSignature, TypeError, ValueError):
        return "it is not signed by its own key"
    if not expired_ok and _utc(certificate, "not_valid_after") <= (
            now or datetime.now(timezone.utc)):
        return "it has expired"
    return None


def load(path, expected, now=None, expired_ok=False):
    try:
        # Not a link, not a pipe or device: this runs as administrator and must never wait on or
        # follow what a caller points it at.
        descriptor = os.open(
            path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(descriptor, "rb") as file:
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                raise Refusal(BAD_REQUEST, "The certificate file is not a plain file.")
            data = file.read(MAX_BYTES + 1)
    except OSError:
        raise Refusal(BAD_REQUEST, "The certificate file cannot be read.") from None
    if len(data) > MAX_BYTES:
        raise Refusal(BAD_REQUEST, "The certificate file is too large.")
    try:
        certificate = x509.load_pem_x509_certificate(data)
    except ValueError:
        raise Refusal(NOT_ACCEPTABLE, "The file is not a certificate.") from None
    why = problem(certificate, now, expired_ok)
    if why:
        raise Refusal(NOT_ACCEPTABLE, f"Refused: {why}.")
    if certificate.fingerprint(hashes.SHA256()).hex() != expected:
        raise Refusal(NOT_ACCEPTABLE, "The certificate is not the one that was announced.")
    return certificate


def _run(command, run):
    try:
        result = run(
            command, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as error:
        raise Refusal(TOOL_FAILED, f"{command[0]} could not be run: {error}") from None
    if result.returncode != 0:
        raise Refusal(TOOL_FAILED, f"{command[0]} failed: "
                      f"{(result.stderr or result.stdout).strip()[-300:]}")


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".netaide-")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        os.chmod(temp, 0o644)
        os.replace(temp, path)
    except OSError as error:
        raise Refusal(WRITE_FAILED, f"The certificate could not be saved: {error}") from None
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def linux_target(folder=None, which=shutil.which, isdir=os.path.isdir):
    """The folder of trusted roots and the command that rebuilds the list, for this Linux."""
    if which("update-ca-certificates"):
        return Path(folder or DEBIAN_FOLDER), ["update-ca-certificates"]
    if which("update-ca-trust"):
        found = folder or next((item for item in RED_HAT_FOLDERS if isdir(item)), None)
        if found:
            return Path(found), ["update-ca-trust"]
    raise Refusal(TOOL_MISSING, "No tool to update the system's trusted certificates was found.")


def anchor_path(folder, certificate):
    return folder / f"netaide-local-ca-{certificate.fingerprint(hashes.SHA256()).hex()[:16]}.crt"


def pem_bytes(certificate):
    return certificate.public_bytes(serialization.Encoding.PEM)


def _sha1(certificate):
    return certificate.fingerprint(hashes.SHA1()).hex()


def _with_file(certificate, action):
    with tempfile.TemporaryDirectory(prefix="netaide-") as folder:
        path = Path(folder, "netaide-local-ca.crt")
        path.write_bytes(pem_bytes(certificate))
        action(str(path))


def install(certificate, platform, run, folder=None, which=shutil.which):
    if platform == "win32":
        _with_file(certificate, lambda path: _run(
            ["certutil", "-addstore", "-f", "Root", path], run))
    elif platform == "darwin":
        _with_file(certificate, lambda path: _run(
            ["security", "add-trusted-cert", "-d", "-r", "trustRoot", "-k", MAC_KEYCHAIN, path],
            run))
    else:
        target, update = linux_target(folder, which)
        _write(anchor_path(target, certificate), pem_bytes(certificate))
        _run(update, run)


def remove(certificate, platform, run, folder=None, which=shutil.which):
    if platform == "win32":
        _run(["certutil", "-delstore", "Root", _sha1(certificate)], run)
    elif platform == "darwin":
        _with_file(certificate, lambda path: _run(
            ["security", "remove-trusted-cert", "-d", path], run))
        _run(["security", "delete-certificate", "-Z", _sha1(certificate).upper(),
              "-t", MAC_KEYCHAIN], run)
    else:
        target, update = linux_target(folder, which)
        anchor = anchor_path(target, certificate)
        if anchor.exists():
            anchor.unlink()
            _run([*update, "--fresh"] if update[0] == "update-ca-certificates" else update, run)


def main(argv, platform=sys.platform, run=subprocess.run, now=None, folder=None,
         which=shutil.which):
    try:
        valid = (len(argv) == 3 and argv[0] in ("install", "remove")
                 and FINGERPRINT.fullmatch(argv[2]))
        if not valid:
            raise Refusal(BAD_REQUEST, "The administrator request was not understood.")
        certificate = load(argv[1], argv[2], now, expired_ok=argv[0] == "remove")
        action = install if argv[0] == "install" else remove
        action(certificate, platform, run, folder, which)
    except Refusal as refusal:
        print(refusal, file=sys.stderr)
        return refusal.code
    return OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
