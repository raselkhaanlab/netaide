from __future__ import annotations

import errno
import hashlib
import os
import subprocess
import sys
import tempfile

OK = 0
TAMPERED = 20
STALE = 21
WRITE_FAILED = 22
FLUSH_FAILED = 23
FORBIDDEN = 24
BACKUP_SUFFIX = ".hosts-manager.bak"


def _succeeds(command, run):
    try:
        result = run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        return False
    return result.returncode == 0


def flush(platform, run=subprocess.run):
    if platform == "win32":
        commands, combine = [["ipconfig", "/flushdns"]], all
    elif platform == "darwin":
        commands = [["dscacheutil", "-flushcache"], ["killall", "-HUP", "mDNSResponder"]]
        combine = all
    else:
        commands, combine = [
            ["resolvectl", "flush-caches"],
            ["nscd", "-i", "hosts"],
            ["pkill", "-HUP", "-x", "dnsmasq"],
        ], any
    results = [_succeeds(command, run) for command in commands]
    return OK if combine(results) else FLUSH_FAILED


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def system_hosts_path(platform=sys.platform):
    """The one file the helper may write. Taken from the system, never from the environment."""
    if platform != "win32":
        return "/etc/hosts"
    folder = r"C:\Windows\System32"
    if sys.platform == "win32":
        import ctypes

        buffer = ctypes.create_unicode_buffer(260)
        if ctypes.windll.kernel32.GetSystemDirectoryW(buffer, len(buffer)):
            folder = buffer.value
    return folder + r"\drivers\etc\hosts"


def _copy_ownership(source, target):
    details = os.stat(source)
    os.chmod(target, details.st_mode & 0o7777)
    if hasattr(os, "chown"):
        os.chown(target, details.st_uid, details.st_gid)
    if hasattr(os, "listxattr"):
        for name in os.listxattr(source):
            try:
                os.setxattr(target, name, os.getxattr(source, name))
            except OSError:
                pass


def _swap(temp, path):
    if sys.platform == "win32" and os.path.exists(path) and not os.path.islink(path):
        import ctypes

        # ReplaceFileW keeps the access rules of the file being replaced.
        if ctypes.windll.kernel32.ReplaceFileW(path, temp, None, 0, None, None):
            return
        raise ctypes.WinError()
    os.replace(temp, path)


def _write_whole(path, content, like):
    """Replace path in one step. A symlink at path is replaced, never written through."""
    handle, temp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".hosts-manager-")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        _copy_ownership(like, temp)
        _swap(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def apply(hosts_path, new_path, new_sha, old_sha):
    try:
        with open(new_path, "rb") as source:
            content = source.read()
        if _digest(content) != new_sha:
            return TAMPERED
        target = os.path.realpath(hosts_path)
        with open(target, "rb") as current:
            previous = current.read()
        if _digest(previous) != old_sha:
            return STALE
        _write_whole(hosts_path + BACKUP_SUFFIX, previous, target)
        try:
            _write_whole(target, content, target)
        except OSError as error:
            # A hosts file mounted into a container cannot be renamed over, only rewritten.
            if error.errno != errno.EBUSY:
                raise
            with open(target, "wb") as file:
                file.write(content)
    except OSError as error:
        print(error, file=sys.stderr)
        return WRITE_FAILED
    return OK


def _same_path(first, second):
    return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def main(argv, platform=sys.platform, run=subprocess.run, allowed=None):
    if argv[0] == "apply":
        if not _same_path(argv[1], allowed or system_hosts_path(platform)):
            print("Only the system hosts file may be written.", file=sys.stderr)
            return FORBIDDEN
        status = apply(*argv[1:])
        if status != OK:
            return status
    return flush(platform, run)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
