"""The private certificate authority of the local proxy.

It can sign certificates only for names under .test and .localhost, so a copy of its key stolen
from this computer cannot be used against any real site. The root is made once and kept in the
user's own data folder; the proxy program signs its day-to-day certificates with it.
"""

from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from .proxy import SUFFIXES

COMMON_NAME = "NetAide Local CA"
ORGANIZATION = "NetAide"
CERT_NAME = "root.crt"
KEY_NAME = "root.key"
LIFETIME = timedelta(days=3650)
RENEW_WITHIN = timedelta(days=30)
PERMITTED = frozenset(suffix.lstrip(".") for suffix in SUFFIXES)


class CaError(Exception):
    pass


def certificate_path(folder):
    return Path(folder) / CERT_NAME


def key_path(folder):
    return Path(folder) / KEY_NAME


def _utc(certificate, name):
    value = getattr(certificate, f"{name}_utc", None)
    return value if value is not None else getattr(certificate, name).replace(tzinfo=timezone.utc)


def _now(now):
    return now or datetime.now(timezone.utc)


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.parent.chmod(0o700)
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".ca-")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def create_root(folder, now=None):
    """Make a new root and its key, replacing any files there."""
    now = _now(now)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, ORGANIZATION),
        x509.NameAttribute(NameOID.COMMON_NAME, COMMON_NAME),
    ])
    start = (now - timedelta(days=1)).astimezone(timezone.utc).replace(tzinfo=None)
    end = (now + LIFETIME).astimezone(timezone.utc).replace(tzinfo=None)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(end)
        .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
        .add_extension(x509.KeyUsage(
            digital_signature=False, content_commitment=False, key_encipherment=False,
            data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True,
            encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.NameConstraints(
            permitted_subtrees=[x509.DNSName(name) for name in sorted(PERMITTED)],
            excluded_subtrees=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
                       critical=False)
        .sign(key, hashes.SHA256())
    )
    _write(key_path(folder), key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    _write(certificate_path(folder), certificate.public_bytes(serialization.Encoding.PEM))
    return certificate


def _read(folder):
    try:
        certificate = x509.load_pem_x509_certificate(certificate_path(folder).read_bytes())
        key = serialization.load_pem_private_key(key_path(folder).read_bytes(), None)
    except (OSError, ValueError, TypeError, UnsupportedAlgorithm):
        raise CaError(
            "The certificate files of the proxy cannot be read. Use 'Remove proxy setup' "
            "and set it up again.") from None
    return certificate, key


def _public(key):
    return key.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _problem(certificate, key, now):
    if _public(certificate.public_key()) != _public(key.public_key()):
        return "The certificate and key of the proxy do not belong together."
    try:
        constraints = certificate.extensions.get_extension_for_class(x509.BasicConstraints)
        names = certificate.extensions.get_extension_for_class(x509.NameConstraints)
    except x509.ExtensionNotFound:
        return "The certificate of the proxy is not limited to .test and .localhost."
    permitted = {item.value for item in names.value.permitted_subtrees or ()
                 if isinstance(item, x509.DNSName)}
    if (not constraints.value.ca or not names.critical or permitted != PERMITTED
            or len(names.value.permitted_subtrees or ()) != len(PERMITTED)
            or names.value.excluded_subtrees):
        return "The certificate of the proxy is not limited to .test and .localhost."
    if _utc(certificate, "not_valid_after") <= now:
        return "The certificate of the proxy has expired."
    return None


def load_root(folder, now=None):
    """The root certificate, after checking it is the one made here and still valid."""
    now = _now(now)
    certificate, key = _read(folder)
    problem = _problem(certificate, key, now)
    if problem:
        raise CaError(f"{problem} Use 'Remove proxy setup' and set it up again.")
    if os.name != "nt":
        if key_path(folder).stat().st_mode & 0o077:
            key_path(folder).chmod(0o600)
        if Path(folder).stat().st_mode & 0o077:
            Path(folder).chmod(0o700)
    return certificate


def ensure_root(folder, now=None):
    """The root of this folder, made first if there is none. A damaged one is never replaced."""
    if certificate_path(folder).exists() and key_path(folder).exists():
        return load_root(folder, now)
    return create_root(folder, now)


def remove_root(folder):
    for path in (key_path(folder), certificate_path(folder)):
        path.unlink(missing_ok=True)


def fingerprint(certificate):
    return certificate.fingerprint(hashes.SHA256()).hex()


def expires_soon(certificate, now=None):
    return _utc(certificate, "not_valid_after") - _now(now) < RENEW_WITHIN
