from __future__ import annotations

import hashlib
import subprocess
import sys

OK = 0
TAMPERED = 20
STALE = 21
WRITE_FAILED = 22
FLUSH_FAILED = 23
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


def apply(hosts_path, new_path, new_sha, old_sha):
    try:
        with open(new_path, "rb") as source:
            content = source.read()
        if _digest(content) != new_sha:
            return TAMPERED
        with open(hosts_path, "rb") as current:
            previous = current.read()
        if _digest(previous) != old_sha:
            return STALE
        with open(hosts_path + BACKUP_SUFFIX, "wb") as backup:
            backup.write(previous)
        # Written in place so the file keeps its owner, permissions and Windows ACL.
        with open(hosts_path, "wb") as target:
            target.write(content)
    except OSError as error:
        print(error, file=sys.stderr)
        return WRITE_FAILED
    return OK


def main(argv, platform=sys.platform, run=subprocess.run):
    if argv[0] == "apply":
        status = apply(*argv[1:])
        if status != OK:
            return status
    return flush(platform, run)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
