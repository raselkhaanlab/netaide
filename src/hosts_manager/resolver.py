"""Ask the operating system which addresses a domain resolves to."""

from __future__ import annotations

import socket
from urllib.parse import urlsplit

from . import hosts_core

MESSAGES = {
    "EAI_NONAME": "No address found for this name.",
    "EAI_NODATA": "No address found for this name.",
    "EAI_AGAIN": "The DNS server did not answer. Check your connection and try again.",
}


class LookupFailed(Exception):
    pass


def extract_host(typed: str) -> str:
    """The domain name in what was typed, which may be a whole address bar URL."""
    text = typed.strip()
    if not text:
        raise LookupFailed("Enter a domain name, such as example.com.")
    if hosts_core.normalize_ip(text) and _is_address(text):
        raise LookupFailed(f"{text} is already an IP address.")
    try:
        host = urlsplit(text if "://" in text else f"//{text}").hostname or ""
    except ValueError:
        host = ""
    if _is_address(host):
        raise LookupFailed(f"{host} is already an IP address.")
    host = host.rstrip(".")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        host = ""
    if len(host) > 253 or not hosts_core.HOSTNAME.fullmatch(host):
        raise LookupFailed(f"'{text}' is not a valid domain name.")
    return host.lower()


def _is_address(text: str) -> bool:
    try:
        socket.inet_pton(socket.AF_INET6 if ":" in text else socket.AF_INET, text)
    except (OSError, ValueError):
        return False
    return True


def lookup(host: str, getaddrinfo=socket.getaddrinfo) -> list[str]:
    """Addresses in the order the system gives them, as programs on this computer see them."""
    try:
        answers = getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        known = {getattr(socket, name, None): text for name, text in MESSAGES.items()}
        raise LookupFailed(known.get(error.errno) or f"Lookup failed: {error.strerror or error}") \
            from error
    except (OSError, UnicodeError) as error:
        raise LookupFailed(f"Lookup failed: {error}") from error
    return list(dict.fromkeys(answer[4][0] for answer in answers))


def source(document: hosts_core.HostsDocument, host: str, addresses: list[str]):
    """Where the answer came from, judged against the hosts file, and a note if they differ."""
    listed = [
        e.ip for e in document.entries() if e.host.lower().rstrip(".") == host.lower()
    ]
    if listed and all(hosts_core.is_blocked(ip) for ip in listed) and all(
            hosts_core.is_blocked(ip) for ip in addresses):
        return "Blocked", ""
    if not listed:
        return "DNS", ""
    known = {hosts_core.normalize_ip(ip) for ip in listed}
    matching = [a for a in addresses if hosts_core.normalize_ip(a) in known]
    if addresses and len(matching) == len(addresses):
        return "Hosts file", ""
    if matching:
        return "Hosts file and DNS", ""
    wanted = ", ".join(dict.fromkeys(listed))
    return "DNS", (f"The hosts file lists {wanted} for this name, but the system answered "
                   "differently. Try Flush DNS.")
