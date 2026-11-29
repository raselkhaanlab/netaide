"""Named sets of hosts entries, one of which can be switched into the hosts file.

The active profile is a marked block. A line outside it that names one of the same hosts is
commented out while the profile is active, because systems use the first match, and is restored
exactly when the profile is switched off.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import hosts_core

BEGIN = "# >>> NetAide profile:"
END = "# <<< NetAide profile"
OFF = "# [NetAide off] "
KEPT = "# kept by NetAide"
# Markers written before the app was renamed; they are read and replaced with the ones above.
FORMER = (
    ("# >>> Hosts Manager profile:", BEGIN),
    ("# <<< Hosts Manager profile", END),
    ("# [Hosts Manager off] ", OFF),
    ("# kept by Hosts Manager", KEPT),
)
# Notes on the opening marker that the file had no final newline before the block was added.
NO_NEWLINE = " [no final newline]"
NAME = re.compile(r"[A-Za-z0-9 _.\-]+")


class ProfileError(ValueError):
    pass


@dataclass(frozen=True)
class State:
    active: str | None
    lines: frozenset
    broken: bool
    leftover: bool


@dataclass(frozen=True)
class Change:
    text: str
    disabled: list
    restored: list


def _entry(number, line):
    content, marker, comment = line.partition("#")
    tokens = content.split()
    if not tokens:
        return marker + comment.rstrip(), []
    ip, hosts = tokens[0], tokens[1:]
    if not hosts_core.is_valid_ip(ip):
        raise ProfileError(f"Line {number}: '{ip}' is not a valid IP address.")
    if not hosts:
        raise ProfileError(f"Line {number}: add at least one host name after the address.")
    for host in hosts:
        if len(host) > 253 or not hosts_core.HOSTNAME.fullmatch(host):
            raise ProfileError(f"Line {number}: '{host}' is not a valid host name.")
        if host.lower().rstrip(".") == "localhost":
            raise ProfileError(f"Line {number}: localhost cannot be part of a profile.")
    note = f" {marker}{comment.rstrip()}" if marker else ""
    return f"{ip}\t{' '.join(hosts)}{note}", hosts


def _parse(text):
    parsed = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if any(marker.strip() in line for marker in (BEGIN, END, OFF, KEPT)):
            raise ProfileError(f"Line {number}: this comment is reserved by NetAide.")
        parsed.append(_entry(number, line))
    return parsed


def _upgrade(text):
    for former, current in FORMER:
        text = text.replace(former, current)
    return text


def render(text: str) -> list[str]:
    """The lines a profile puts in the hosts file; raises ProfileError naming a bad line."""
    return [line for line, _hosts in _parse(text)]


def count(text: str) -> int:
    return sum(len(hosts) for _line, hosts in _parse(text))


def check_name(name: str, others) -> str:
    name = name.strip()
    if not 1 <= len(name) <= 40:
        raise ProfileError("A profile name needs 1 to 40 characters.")
    if not NAME.fullmatch(name):
        raise ProfileError("Use letters, digits, spaces, '.', '_' or '-' in a profile name.")
    if name.lower() == "none":
        raise ProfileError("'None' is reserved.")
    if name.lower() in {other.lower() for other in others}:
        raise ProfileError(f"A profile called {name} already exists.")
    return name


def _bare(line):
    return line.rstrip("\r\n").lstrip(hosts_core.BOM)


def _locate(lines):
    """(first, last) line of the block, None without one, or raise for damaged markers."""
    begins = [i for i, line in enumerate(lines) if _bare(line).startswith(BEGIN)]
    ends = [i for i, line in enumerate(lines) if _bare(line) == END]
    if not begins and not ends:
        return None
    if len(begins) != 1 or len(ends) != 1 or ends[0] < begins[0]:
        raise ProfileError(
            "The profile markers in the hosts file are damaged. Fix or remove the lines that "
            f"start with '{BEGIN}' and '{END}'.")
    return begins[0], ends[0]


def _title(line):
    return _bare(line)[len(BEGIN):].replace(NO_NEWLINE, "").strip()


def read(text: str) -> State:
    lines = hosts_core.LINE.findall(_upgrade(text))
    disabled = any(_bare(line).startswith(OFF) for line in lines)
    try:
        found = _locate(lines)
    except ProfileError:
        return State(None, frozenset(), True, False)
    if not found:
        return State(None, frozenset(), False, disabled)
    first, last = found
    return State(_title(lines[first]), frozenset(range(first, last + 1)), False, False)


def block_text(text: str) -> str:
    """The active block as profile text, without the names carried over from disabled lines."""
    lines = hosts_core.LINE.findall(_upgrade(text))
    found = _locate(lines)
    if not found:
        return ""
    inside = (_bare(line) for line in lines[found[0] + 1:found[1]])
    return "".join(f"{line}\n" for line in inside if not line.endswith(KEPT))


def _switch_off(lines):
    """(lines without the block and with disabled lines restored, where the block was)."""
    found = _locate(lines)
    position = None
    if found:
        first, last = found
        position = first
        added_newline = NO_NEWLINE in lines[first]
        at_end = last == len(lines) - 1
        lines = lines[:first] + lines[last + 1:]
        if added_newline and at_end and lines:
            lines[-1] = lines[-1].rstrip("\r\n")
    restored = []
    for index, line in enumerate(lines):
        mark = hosts_core.BOM if line.startswith(hosts_core.BOM) else ""
        if line[len(mark):].startswith(OFF):
            lines[index] = mark + line[len(mark) + len(OFF):]
            restored.append(_bare(lines[index]))
    return lines, position, restored


def switch(text: str, name: str | None, profile: str = "") -> Change:
    """The hosts file with profile name active, or with no profile when name is None."""
    text = _upgrade(text)
    original = hosts_core.LINE.findall(text)
    newline = "\r\n" if "\r\n" in text else "\n"
    was_off = {_bare(line)[len(OFF):] for line in original if _bare(line).startswith(OFF)}
    lines, position, restored = _switch_off(list(original))
    if name is None:
        return Change("".join(lines), [], restored)

    parsed = _parse(profile)
    wanted = {host.lower() for _line, hosts in parsed for host in hosts}
    disabled, kept = [], []
    for index, line in enumerate(lines):
        mark = hosts_core.BOM if line.startswith(hosts_core.BOM) else ""
        tokens = _bare(line).partition("#")[0].split()
        if len(tokens) < 2 or not hosts_core.is_valid_ip(tokens[0]):
            continue
        if not any(host.lower() in wanted for host in tokens[1:]):
            continue
        disabled.append(_bare(line))
        lines[index] = mark + OFF + line[len(mark):]
        others = [host for host in tokens[1:] if host.lower() not in wanted]
        if others:
            kept.append(f"{tokens[0]}\t{' '.join(others)} {KEPT}")

    if position is None or position > len(lines):
        position = len(lines)
    suffix = ""
    if position == len(lines) and lines and not lines[-1].endswith("\n"):
        lines[-1] += newline
        suffix = NO_NEWLINE
    block = [f"{BEGIN} {name}{suffix}", *(line for line, _hosts in parsed), *kept, END]
    lines[position:position] = [line + newline for line in block]
    return Change(
        "".join(lines),
        [line for line in disabled if line not in was_off],
        [line for line in restored if line not in disabled],
    )


def modified(text: str, profile: str) -> bool:
    """Whether the hosts file differs from what switching the active profile on would write."""
    state = read(text)
    return bool(state.active) and switch(text, state.active, profile).text != _upgrade(text)


class Store:
    """The saved profiles, in the order they were made."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self._profiles = {}
        if not self.path:
            return
        try:
            raw = self.path.read_bytes()
        except OSError:
            return
        try:
            stored = json.loads(raw.decode("utf-8"))
            if not isinstance(stored, list):
                raise ValueError("not a list")
            for item in stored:
                name, text = item["name"], item["text"]
                if not isinstance(name, str) or not isinstance(text, str):
                    raise ValueError("not text")
                self._profiles[name] = text
        except (ValueError, TypeError, KeyError):
            self._profiles = {}
            try:
                os.replace(self.path, str(self.path) + ".bad")
            except OSError:
                pass

    def names(self):
        return list(self._profiles)

    def get(self, name):
        return self._profiles.get(name)

    def save(self, name, text, previous=None):
        """Add a profile, or replace the one called previous, keeping its place."""
        others = [n for n in self._profiles if n != previous]
        name = check_name(name, others)
        render(text)
        if previous in self._profiles:
            self._profiles = {
                (name if n == previous else n): (text if n == previous else t)
                for n, t in self._profiles.items()
            }
        else:
            self._profiles[name] = text
        self._write()
        return name

    def duplicate(self, name):
        copy, number = f"{name[:33]} copy", 2
        while copy.lower() in {n.lower() for n in self._profiles}:
            copy, number = f"{name[:30]} copy {number}", number + 1
        return self.save(copy, self._profiles[name])

    def delete(self, name):
        self._profiles.pop(name, None)
        self._write()

    def _write(self):
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(dir=self.path.parent, prefix=".profiles-")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump([{"name": n, "text": t} for n, t in self._profiles.items()], file)
            os.replace(temp, self.path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)
