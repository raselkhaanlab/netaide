from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from functools import lru_cache

BOM = "\ufeff"
BLOCK_ADDRESSES = {4: "0.0.0.0", 6: "::"}
LABEL = r"[A-Za-z0-9_](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9_])?"
HOSTNAME = re.compile(rf"{LABEL}(?:\.{LABEL})*\.?")
LINE = re.compile(r"[^\n]*\n|[^\n]+")


class HostsError(ValueError):
    pass


@dataclass(frozen=True)
class Entry:
    ip: str
    host: str
    line: int
    position: int


def _parse_ip(value: str):
    address, separator, zone = value.partition("%")
    if separator and not re.fullmatch(r"[A-Za-z0-9_.-]+", zone):
        return None
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return None
    if separator and parsed.version == 4:
        return None
    return parsed.version, f"{parsed.compressed}{separator}{zone}"


def _is_ip(value: str) -> bool:
    return _parse_ip(value) is not None


def is_valid_ip(value: str) -> bool:
    return _is_ip(value.strip())


def family(ip: str) -> int:
    return 6 if ":" in ip else 4


@lru_cache(maxsize=65536)
def normalize_ip(ip: str) -> str:
    parsed = _parse_ip(ip.strip())
    return parsed[1].lower() if parsed else ip.strip().lower()


def is_blocked(ip: str) -> bool:
    return normalize_ip(ip) in BLOCK_ADDRESSES.values()


def _same(entry, pair) -> bool:
    ip, host = pair
    return entry.host.lower() == host.lower() and normalize_ip(entry.ip) == normalize_ip(ip)


def _split(line: str):
    body = line.rstrip("\r\n")
    ending = line[len(body):]
    prefix = BOM if body.startswith(BOM) else ""
    body = body[len(prefix):]
    content, marker, comment = body.partition("#")
    return prefix, content.split(), marker + comment, ending


def _validate_host(host: str) -> str:
    host = host.strip()
    if len(host) > 253 or not HOSTNAME.fullmatch(host):
        raise HostsError(
            f"'{host}' is not a valid host name. Use one name made of letters, "
            "digits, '-', '_' and dots."
        )
    return host


def build_pairs(ipv4: str, ipv6: str, host: str) -> list[tuple[str, str]]:
    addresses = {4: ipv4.strip(), 6: ipv6.strip()}
    for version, ip in addresses.items():
        parsed = _parse_ip(ip) if ip else None
        if ip and (not parsed or parsed[0] != version):
            raise HostsError(f"'{ip}' is not a valid IPv{version} address.")
    given = [ip for ip in addresses.values() if ip]
    if not given:
        raise HostsError("Enter an IPv4 or an IPv6 address, or both.")
    blocked = [is_blocked(ip) for ip in given]
    if any(blocked):
        if not all(blocked):
            raise HostsError("A block address cannot be combined with a real address.")
        addresses = {version: addresses[version] or BLOCK_ADDRESSES[version] for version in (4, 6)}
    host = _validate_host(host)
    return [(ip, host) for ip in addresses.values() if ip]


@dataclass(frozen=True)
class Plan:
    new: list
    exists: list
    host_conflicts: list


class HostsDocument:
    def __init__(self, text: str):
        self._lines = LINE.findall(text)
        self._newline = "\r\n" if "\r\n" in text else "\n"
        self._forget()

    def _forget(self):
        self._entries = None
        self._indexes = None

    def text(self) -> str:
        return "".join(self._lines)

    def entries(self) -> list[Entry]:
        if self._entries is None:
            found = []
            for number, line in enumerate(self._lines):
                _, tokens, _, _ = _split(line)
                if len(tokens) < 2 or not _is_ip(tokens[0]):
                    continue
                found.extend(
                    Entry(tokens[0], host, number, position)
                    for position, host in enumerate(tokens[1:])
                )
            self._entries = found
        return list(self._entries)

    def _index(self):
        """Entries grouped by host name and by address, for large files such as block lists."""
        if self._indexes is None:
            hosts, addresses = {}, {}
            for e in self.entries():
                hosts.setdefault(e.host.lower(), []).append(e)
                addresses.setdefault(normalize_ip(e.ip), []).append(e)
            self._indexes = hosts, addresses
        return self._indexes

    def related(self, entry: Entry) -> list[Entry]:
        """The entries edited or unblocked together with the given one."""
        same_host = self._index()[0].get(entry.host.lower(), [])
        if is_blocked(entry.ip):
            return [e for e in same_host if is_blocked(e.ip)]
        other = next(
            (e for e in same_host
             if family(e.ip) != family(entry.ip) and not is_blocked(e.ip)),
            None,
        )
        return sorted(filter(None, (entry, other)), key=lambda e: family(e.ip))

    def _unchanged(self, pairs, originals):
        kept, matched = [], set()
        for entry in originals:
            for pair in pairs:
                ip, host = pair
                if pair not in matched and entry.host == host and _same(entry, pair):
                    kept.append(entry)
                    matched.add(pair)
                    break
        return kept, matched

    def plan(self, pairs, originals=()) -> Plan:
        others = [e for e in self.entries() if e not in originals]
        _, matched = self._unchanged(pairs, originals)
        wanted = [p for p in pairs if p not in matched]
        exists = [p for p in wanted if any(_same(e, p) for e in others)]
        blocking = is_blocked(pairs[0][0])
        families = {family(ip) for ip, _ in wanted}
        conflicts = []
        for e in others:
            if e.host.lower() != pairs[0][1].lower() or any(_same(e, p) for p in pairs):
                continue
            if blocking:
                clashes = bool(wanted) and not is_blocked(e.ip)
            elif is_blocked(e.ip):
                clashes = bool(wanted)
            else:
                clashes = family(e.ip) in families
            if clashes:
                conflicts.append(e)
        return Plan([p for p in wanted if p not in exists], exists, conflicts)

    def ip_conflicts(self, pairs, originals=(), removals=()) -> list[Entry]:
        kept_addresses = {normalize_ip(e.ip) for e in originals}
        wanted = {
            normalize_ip(ip): host.lower() for ip, host in pairs
            if not is_blocked(ip) and normalize_ip(ip) not in kept_addresses
        }
        found = []
        for e in self.entries():
            host = wanted.get(normalize_ip(e.ip))
            if host and host != e.host.lower() and e not in originals and e not in removals:
                found.append(e)
        return found

    def matches(self, ipv4: str, ipv6: str, host: str, originals=()):
        """Existing entries that share the typed host or address, for live warnings."""
        host = host.strip().lower()
        typed = {
            normalize_ip(ip) for ip in (ipv4, ipv6)
            if _is_ip(ip.strip()) and not is_blocked(ip)
        }
        typed -= {normalize_ip(e.ip) for e in originals}
        own_hosts = {e.host.lower() for e in originals}
        hosts, addresses = self._index()
        same_host = [] if host in own_hosts else [
            e for e in hosts.get(host, []) if e not in originals
        ]
        shown = set(same_host)
        same_ip = sorted(
            (e for address in typed for e in addresses.get(address, [])
             if e not in originals and e not in shown),
            key=lambda e: (e.line, e.position),
        )
        return same_host, same_ip

    def _append(self, ip: str, host: str):
        had_final_newline = not self._lines or self._lines[-1].endswith("\n")
        self._insert(len(self._lines), ip, host)
        if not had_final_newline:
            self._lines[-1] += self._newline
            self._forget()

    def _insert(self, index: int, ip: str, host: str):
        if index and not self._lines[index - 1].endswith("\n"):
            self._lines[index - 1] += self._newline
            ending = ""
        else:
            ending = self._newline
        self._lines.insert(index, f"{ip}\t{host}{ending}")
        self._forget()

    def _rewrite(self, number: int, ip: str, hosts: list[str]):
        prefix, _, comment, ending = _split(self._lines[number])
        line = f"{ip}\t{' '.join(hosts)}"
        if comment:
            line += f" {comment}"
        self._lines[number] = prefix + line + ending
        self._forget()

    def _change(self, updates: dict, removals):
        changes: dict[int, dict[int, tuple | None]] = {}
        for e in removals:
            changes.setdefault(e.line, {})[e.position] = None
        for e, pair in updates.items():
            changes.setdefault(e.line, {})[e.position] = pair
        # Bottom-up, so inserting or removing a line does not shift the ones still to change.
        for number in sorted(changes, reverse=True):
            tokens = _split(self._lines[number])[1]
            kept, moved = [], []
            for position, host in enumerate(tokens[1:]):
                if position not in changes[number]:
                    kept.append(host)
                    continue
                pair = changes[number][position]
                if pair is None:
                    continue
                if pair[0] == tokens[0]:
                    kept.append(pair[1])
                else:
                    moved.append(pair)
            if kept:
                self._rewrite(number, tokens[0], kept)
            elif moved:
                ip, host = moved.pop(0)
                self._rewrite(number, ip, [host])
            else:
                del self._lines[number]
                self._forget()
                continue
            for offset, (ip, host) in enumerate(moved, 1):
                self._insert(number + offset, ip, host)

    def apply(self, pairs, originals=(), removals=()):
        """Turn the edited entries into the wanted pairs and drop overridden entries."""
        others = [e for e in self.entries() if e not in originals and e not in removals]
        kept, matched = self._unchanged(pairs, originals)
        wanted = [
            p for p in pairs
            if p not in matched and not any(_same(e, p) for e in others)
        ]
        updates, dropped = {}, list(removals)
        for entry in originals:
            if entry in kept:
                continue
            pair = next((p for p in wanted if family(p[0]) == family(entry.ip)), None)
            if pair:
                wanted.remove(pair)
                updates[entry] = pair
            else:
                dropped.append(entry)
        self._change(updates, dropped)
        for ip, host in wanted:
            self._append(ip, host)

    def delete(self, entries: list[Entry]):
        self._change({}, entries)


def search(entries: list[Entry], query: str, family: int | None = None,
           blocked: bool | None = None) -> list[Entry]:
    needle = query.strip().lower()
    return [
        e for e in entries
        if (needle in e.ip.lower() or needle in e.host.lower())
        and (family is None or (6 if ":" in e.ip else 4) == family)
        and (blocked is None or is_blocked(e.ip) == blocked)
    ]
