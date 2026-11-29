"""Find which DNS server the computer uses, with the tools each system ships.

No system reports for certain which server produced a given answer, so this describes the
servers set up for the network that handles the name.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from . import hosts_core

WINDOWS_SCRIPT = (
    "$r = Get-NetRoute -DestinationPrefix '0.0.0.0/0','::/0' -ErrorAction SilentlyContinue | "
    "Sort-Object {$_.RouteMetric + $_.InterfaceMetric} | Select-Object -First 1; "
    "Get-DnsClientServerAddress -InterfaceIndex $r.ifIndex | "
    "Select-Object InterfaceAlias,ServerAddresses | ConvertTo-Json -Compress"
)
# Windows lists these when no IPv6 server was ever set.
PLACEHOLDER = "fec0:0:0:ffff:"
LABEL = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 ]*):(?:\s|$)(.*)")


@dataclass(frozen=True)
class Servers:
    addresses: list
    interface: str


def _run(command, timeout):
    result = subprocess.run(
        command, capture_output=True, text=True, errors="replace", timeout=timeout,
        env={**os.environ, "LC_ALL": "C"}, check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return result.stdout


def _read(path):
    return Path(path).read_text(encoding="utf-8", errors="replace")


def _addresses(tokens):
    found = []
    for token in tokens:
        address = str(token).split("#")[0]
        valid = hosts_core._is_ip(address) and not address.lower().startswith(PLACEHOLDER)
        if valid and address not in found:
            found.append(address)
    return found


def origin(host, timeout, platform=sys.platform, run=_run):
    """(network interface, "from cache" or "from network"). Linux with systemd only.

    Ask before looking the name up, because the lookup itself fills the cache.
    """
    if not platform.startswith("linux"):
        return "", ""
    try:
        output = run(["resolvectl", "query", "--", host], timeout)
    except (OSError, subprocess.SubprocessError):
        return "", ""
    link = re.search(r"-- link: (\S+)", output)
    data = re.search(r"Data from: (.+)", output)
    words = data.group(1).split() if data else []
    source = "from network" if "network" in words else "from cache" if "cache" in words else ""
    return (link.group(1) if link else ""), source


def _links(output):
    """The sections of `resolvectl status` as (interface, fields)."""
    sections, fields, current = [], None, None
    for line in output.splitlines():
        header = re.match(r"^(?:Link \d+ \((.+)\)|Global)\s*$", line)
        if header:
            fields, current = {}, None
            sections.append((header.group(1) or "", fields))
        elif fields is not None:
            label = LABEL.match(line)
            if label:
                current = label.group(1).strip()
                fields[current] = label.group(2).split()
            elif current and line.strip():
                fields[current] += line.split()
    return sections


def _linux(interface, timeout, run, read):
    command = ["resolvectl", "status"] + (["--", interface] if interface not in ("", "lo") else [])
    try:
        sections = _links(run(command, timeout))
    except (OSError, subprocess.SubprocessError):
        sections = []
    # The link that carries default traffic comes first.
    sections.sort(key=lambda s: "+DefaultRoute" not in s[1].get("Protocols", []))
    for name, fields in sections:
        found = _addresses(fields.get("Current DNS Server", []) + fields.get("DNS Servers", []))
        if found:
            return Servers(found, name)
    try:
        lines = read("/etc/resolv.conf").splitlines()
    except OSError:
        return Servers([], "")
    listed = [line.split()[1] for line in lines if line.split()[:1] == ["nameserver"]
              and len(line.split()) > 1]
    return Servers(_addresses(listed), "")


def _mac(host, timeout, run):
    try:
        output = run(["scutil", "--dns"], timeout)
    except (OSError, subprocess.SubprocessError):
        return Servers([], "")
    best, best_length = Servers([], ""), -1
    for block in output.split("(for scoped queries)")[0].split("resolver #")[1:]:
        found = _addresses(re.findall(r"nameserver\[\d+\]\s*:\s*(\S+)", block))
        domain = re.search(r"^\s*domain\s*:\s*(\S+)", block, re.MULTILINE)
        suffix = domain.group(1).rstrip(".").lower() if domain else ""
        matches = not suffix or host == suffix or host.endswith("." + suffix)
        if found and matches and len(suffix) > best_length:
            interface = re.search(r"if_index\s*:\s*\d+ \((\S+)\)", block)
            best = Servers(found, interface.group(1) if interface else "")
            best_length = len(suffix)
    return best


def _windows(timeout, run):
    command = ["powershell", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_SCRIPT]
    try:
        data = json.loads(run(command, timeout))
        rows = data if isinstance(data, list) else [data]
        found = _addresses(a for row in rows for a in (row.get("ServerAddresses") or []))
        name = next((row.get("InterfaceAlias") or "" for row in rows), "")
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError, TypeError):
        return Servers([], "")
    return Servers(found, name if found else "")


def servers(host, interface, timeout, platform=sys.platform, run=_run, read=_read):
    """DNS servers set up for the network that handles host, the one in use first."""
    if platform == "win32":
        return _windows(timeout, run)
    if platform == "darwin":
        return _mac(host, timeout, run)
    return _linux(interface, timeout, run, read)


def host_name(address, timeout, reverse=socket.gethostbyaddr):
    """The name registered for a server address, or "" if there is none in time."""
    found = []

    def work():
        try:
            found.append(reverse(address)[0].rstrip("."))
        except (OSError, UnicodeError):
            pass

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(timeout)
    return found[0] if found and found[0] != address else ""
