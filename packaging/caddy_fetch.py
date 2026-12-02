"""Get the Caddy build pinned in caddy.lock for one platform, and prove it is the right one.

The archive's licence is written next to the program as caddy-LICENSE.txt: it must ship with it.

Run at build time only. The archive must match the pinned SHA-512, and the extracted program must
be of the pinned kind and processor, or nothing is produced. Needs only the standard library.
"""
import argparse
import hashlib
import hmac
import json
import platform
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

PACKAGING = Path(__file__).resolve().parent
ROOT = PACKAGING.parent
sys.path.insert(0, str(ROOT / "src"))

from netaide.executables import HEADER_BYTES, binary_kind  # noqa: E402

LOCK = PACKAGING / "caddy.lock"
LICENCE_MEMBER = "LICENSE"
LICENCE_NAME = "caddy-LICENSE.txt"
MAX_BYTES = 200 * 1024 * 1024

SYSTEMS = {"linux": "linux", "darwin": "mac", "win32": "windows"}
PROCESSORS = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}


class LockError(Exception):
    pass


def load_lock(path=LOCK):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def pinned(lock, name):
    try:
        return lock["platforms"][name]
    except KeyError:
        raise LockError(f"No Caddy is pinned for {name}.") from None


def host_platform(system=sys.platform, machine=None):
    kind = SYSTEMS.get(system)
    processor = PROCESSORS.get((machine or platform.machine()).lower())
    if not kind or not processor:
        raise LockError(f"No Caddy is pinned for {system} on {machine or platform.machine()}.")
    return f"{kind}-{processor}"


def check_archive(path, name, lock):
    digest = hashlib.sha512()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    if not hmac.compare_digest(digest.hexdigest(), pinned(lock, name)["sha512"]):
        raise LockError(f"{Path(path).name} does not match the checksum pinned for {name}.")


def check_binary(path, name, lock):
    wanted = pinned(lock, name)
    with open(path, "rb") as file:
        found = binary_kind(file.read(HEADER_BYTES))
    if found != (wanted["format"], wanted["arch"]):
        raise LockError(
            f"{Path(path).name} is {found[0]}/{found[1]}, but {name} needs "
            f"{wanted['format']}/{wanted['arch']}.")


def extract_member(archive, name, lock, member, out):
    wanted = pinned(lock, name)
    try:
        if wanted["file"].endswith(".zip"):
            with zipfile.ZipFile(archive) as bundle:
                if bundle.getinfo(member).file_size > MAX_BYTES:
                    raise LockError(f"{member} in {wanted['file']} is unexpectedly large.")
                data = bundle.read(member)
        else:
            with tarfile.open(archive, "r:gz") as bundle:
                info = bundle.getmember(member)
                if not info.isfile() or info.size > MAX_BYTES:
                    raise LockError(f"{member} in {wanted['file']} is not a plain file.")
                data = bundle.extractfile(info).read()
    except KeyError:
        raise LockError(f"{wanted['file']} has no {member}.") from None
    out = Path(out)
    out.write_bytes(data)
    return out


def extract_binary(archive, name, lock, out):
    out = extract_member(archive, name, lock, pinned(lock, name)["binary"], out)
    out.chmod(0o755)
    return out


def download(url, destination):
    if not url.startswith("https://"):
        raise LockError(f"Refusing to download from {url}.")
    with urllib.request.urlopen(url, timeout=60) as reply, open(destination, "wb") as file:
        size = 0
        for block in iter(lambda: reply.read(1024 * 1024), b""):
            size += len(block)
            if size > MAX_BYTES:
                raise LockError(f"{url} is unexpectedly large.")
            file.write(block)


def fetch(name, folder, lock=None, get=download):
    lock = lock or load_lock()
    wanted = pinned(lock, name)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / wanted["file"]
    try:
        check_archive(archive, name, lock)
    except (OSError, LockError):
        url = lock["url"].format(version=lock["version"], file=wanted["file"])
        get(url, archive)
        try:
            check_archive(archive, name, lock)
        except LockError:
            archive.unlink(missing_ok=True)
            raise
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        program = extract_binary(archive, name, lock, Path(scratch) / wanted["binary"])
        check_binary(program, name, lock)
        extract_member(archive, name, lock, LICENCE_MEMBER, folder / LICENCE_NAME)
        result = folder / wanted["binary"]
        program.replace(result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", nargs="?", help="for example linux-amd64; default: this one")
    parser.add_argument("folder", nargs="?", default=ROOT / "build" / "caddy")
    arguments = parser.parse_args()
    try:
        print(fetch(arguments.platform or host_platform(), arguments.folder))
    except LockError as error:
        sys.exit(str(error))
