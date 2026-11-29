from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .hosts_core import is_blocked

LIMIT = 5000


@dataclass(frozen=True)
class Record:
    ip: str
    host: str
    action: str
    at: int
    uses: int


def default_path(platform=sys.platform, environ=os.environ, home=None):
    home = home or Path.home()
    if platform == "win32":
        base = Path(environ.get("APPDATA") or home / "AppData/Roaming")
        return base / "NetAide" / "history.json"
    if platform == "darwin":
        return home / "Library/Application Support/NetAide/history.json"
    base = Path(environ.get("XDG_DATA_HOME") or home / ".local/share")
    return base / "netaide" / "history.json"


def adopt_former_data(folder, platform=sys.platform):
    """Copy what was saved under the app's former name, the first time the new one starts."""
    name = "HostsManager" if platform in ("win32", "darwin") else "hosts-manager"
    former = folder.with_name(name)
    if folder.exists() or not former.is_dir():
        return
    try:
        shutil.copytree(former, folder)
    except OSError:
        pass


def _key(ip, host):
    return ip.lower(), host.lower()


class RecentNames:
    """Domain names looked up before, newest first."""

    def __init__(self, path=None, limit=100):
        self.path = Path(path) if path else None
        self.limit = limit
        self._names = []
        if not self.path:
            return
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(stored, list) and all(isinstance(name, str) for name in stored):
            self._names = stored[:limit]

    def add(self, name):
        self._names = [name, *(n for n in self._names if n != name)][: self.limit]
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._names), encoding="utf-8")

    def suggest(self, query):
        needle = query.strip().lower()
        return [name for name in self._names if needle in name.lower()]


class History:
    def __init__(self, path=None, limit=LIMIT):
        self.path = Path(path) if path else None
        self.limit = limit
        self._records = {}
        self._load()

    def _load(self):
        if not self.path:
            return
        try:
            raw = self.path.read_bytes()
        except OSError:
            return
        try:
            for item in json.loads(raw.decode("utf-8")):
                record = Record(**item)
                self._records[_key(record.ip, record.host)] = record
        except (ValueError, TypeError, AttributeError):
            self._records = {}
            try:
                os.replace(self.path, str(self.path) + ".bad")
            except OSError:
                pass

    def record(self, events):
        now = int(time.time())
        for action, ip, host in events:
            key = _key(ip, host)
            # Re-inserting keeps the dictionary ordered from oldest to newest use.
            previous = self._records.pop(key, None)
            uses = previous.uses + 1 if previous else 1
            self._records[key] = Record(ip, host, action, now, uses)
        while len(self._records) > self.limit:
            del self._records[next(iter(self._records))]
        self._save()

    def _save(self):
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(dir=self.path.parent, prefix=".history-")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump([asdict(r) for r in self._records.values()], file,
                          separators=(",", ":"))
            os.replace(temp, self.path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def _suggest(self, field, query, limit, unique, accept=None):
        needle = query.strip().lower()
        starts, contains, seen = [], [], set()
        for record in reversed(self._records.values()):
            value = getattr(record, field).lower()
            if needle not in value or (unique and value in seen) or (accept and not accept(record)):
                continue
            seen.add(value)
            if value.startswith(needle):
                starts.append(record)
                if len(starts) == limit:
                    break
            elif len(contains) < limit:
                contains.append(record)
        return (starts + contains)[:limit]

    def suggest_hosts(self, query, limit=50, unique_hosts=False):
        return self._suggest("host", query, limit, unique_hosts)

    def suggest_ips(self, query, limit=50, family=None):
        accept = None if family is None else lambda r: (":" in r.ip) == (family == 6)
        return [r.ip for r in self._suggest("ip", query, limit, True, accept)]

    def addresses(self, record):
        """Latest address per family for a host, of the same kind (blocked or not)."""
        host = record.host.lower()
        blocked = is_blocked(record.ip)
        found = {}
        for other in reversed(self._records.values()):
            if other.host.lower() == host and is_blocked(other.ip) == blocked:
                found.setdefault(6 if ":" in other.ip else 4, other.ip)
        return found
