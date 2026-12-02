"""Trusting the proxy's root certificate in the browsers that keep their own list (Linux only).

Chrome and Chromium on Linux read the NSS database in the user's folder, and Firefox reads one in
each profile. Both are changed with the NSS tool certutil, with the user's own rights. On macOS and
Windows the browsers named here use the system list, which trust.py handles.
"""

from __future__ import annotations

import hashlib
import shutil
import ssl
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

NICKNAME = "NetAide Local CA"
FLAGS = "C,,"
TIMEOUT = 20
INSTALL_HINT = "Install the NSS tools (Debian and Ubuntu: libnss3-tools) to trust it in browsers."


class BrowserTrustError(Exception):
    pass


@dataclass(frozen=True)
class Store:
    path: Path
    kind: str

    @property
    def label(self):
        if self.kind == "firefox":
            return f"Firefox ({self.path.name})"
        return "Chrome and Chromium"


@dataclass(frozen=True)
class Result:
    store: Store
    ok: bool
    message: str = ""


def stores(home=None):
    """Every NSS database of a browser that exists in the user's folder."""
    home = Path(home) if home else Path.home()
    found = []
    for pattern in (".pki/nssdb", "snap/chromium/current/.pki/nssdb", ".var/app/*/.pki/nssdb"):
        found += [Store(path, "chrome") for path in sorted(home.glob(pattern))]
    for pattern in (".mozilla/firefox/*", "snap/firefox/common/.mozilla/firefox/*",
                    ".var/app/org.mozilla.firefox/.mozilla/firefox/*"):
        found += [Store(path, "firefox") for path in sorted(home.glob(pattern))]
    return [store for store in found if (store.path / "cert9.db").is_file()]


def read_pem(path):
    try:
        return Path(path).read_text(encoding="ascii")
    except (OSError, ValueError):
        raise BrowserTrustError("The certificate file cannot be read.") from None


def fingerprint(pem):
    try:
        der = ssl.PEM_cert_to_DER_cert(pem)
    except ValueError:
        raise BrowserTrustError("The file is not a certificate.") from None
    return hashlib.sha256(der).hexdigest()


def nickname(print_):
    return f"{NICKNAME} {print_[:12]}"


class BrowserTrust:
    def __init__(self, platform=sys.platform, run=subprocess.run, which=shutil.which, home=None):
        self.platform = platform
        self._run = run
        self._which = which
        self._home = home

    def supported(self):
        return self.platform.startswith("linux")

    def available(self):
        return self.supported() and bool(self._which("certutil"))

    def stores(self):
        return stores(self._home) if self.supported() else []

    def _certutil(self, store, *args):
        return self._run(
            ["certutil", "-d", f"sql:{store.path}", *args], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, errors="replace", timeout=TIMEOUT)

    def _ready(self):
        """False when there is nothing to do on this system; an error when the tool is missing."""
        if not self.supported():
            return False
        if not self.available():
            raise BrowserTrustError(INSTALL_HINT)
        return True

    def _holds(self, store, print_):
        done = self._certutil(store, "-L", "-n", nickname(print_), "-a")
        return done.returncode == 0 and fingerprint(done.stdout.strip()) == print_

    def _each(self, action):
        if not self._ready():
            return []
        results = []
        for store in self.stores():
            try:
                done = action(store)
            except (OSError, subprocess.SubprocessError) as error:
                results.append(Result(store, False, str(error)))
                continue
            results.append(Result(store, done.returncode == 0,
                                  "" if done.returncode == 0 else done.stderr.strip()[-300:]))
        return results

    def install(self, certificate):
        print_ = fingerprint(read_pem(certificate))

        def add(store):
            if self._holds(store, print_):
                return subprocess.CompletedProcess([], 0, "", "")
            return self._certutil(
                store, "-A", "-t", FLAGS, "-n", nickname(print_), "-i", str(certificate))
        return self._each(add)

    def remove(self, certificate):
        name = nickname(fingerprint(read_pem(certificate)))
        return self._each(lambda store: self._certutil(store, "-D", "-n", name))

    def status(self, certificate):
        """Which stores trust exactly this certificate: a list of (store, trusted)."""
        pem = read_pem(certificate)
        print_ = fingerprint(pem)
        found = []
        for store in self.stores():
            try:
                trusted = self._holds(store, print_)
            except (OSError, subprocess.SubprocessError, BrowserTrustError):
                trusted = False
            found.append((store, trusted))
        return found

    def names(self, store):
        """The nicknames of every NetAide root in a store, whichever certificate they hold."""
        done = self._certutil(store, "-L")
        if done.returncode != 0:
            return []
        return [line.rsplit(None, 1)[0] for line in done.stdout.splitlines()
                if line.startswith(NICKNAME) and len(line.rsplit(None, 1)) == 2]

    def remove_all(self):
        """Take every NetAide root out of every store, including ones of earlier setups."""
        if not self._ready():
            return []
        results = []
        for store in self.stores():
            try:
                names = self.names(store)
                failed = [name for name in names
                          if self._certutil(store, "-D", "-n", name).returncode != 0]
            except (OSError, subprocess.SubprocessError) as error:
                results.append(Result(store, False, str(error)))
                continue
            results.append(Result(store, not failed, f"Could not remove: {', '.join(failed)}"
                                  if failed else ""))
        return results
