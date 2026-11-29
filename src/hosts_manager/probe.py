"""Try a connection to one address as a named server, step by step, with the standard library."""

from __future__ import annotations

import http.client
import socket
import ssl
import time
from dataclasses import dataclass

from . import __version__, hosts_core

PORTS = (
    (443, "HTTPS"), (80, "HTTP"), (8443, "HTTPS"), (8080, "HTTP"), (22, "SSH"), (21, "FTP"),
    (25, "SMTP"), (3306, "MySQL"), (5432, "PostgreSQL"), (6379, "Redis"), (27017, "MongoDB"),
)
RENEW_DAYS = 14


@dataclass(frozen=True)
class Row:
    label: str
    value: str
    ok: bool = True


@dataclass(frozen=True)
class Report:
    rows: list
    timings: dict


def parse_port(text: str) -> int:
    text = text.strip()
    if not text.isascii() or not text.isdigit() or not 1 <= int(text) <= 65535:
        raise ValueError("The port must be a number between 1 and 65535.")
    return int(text)


def kind_of(port: int) -> str:
    return "https" if port in (443, 8443) else "http" if port in (80, 8080) else "tcp"


def _reason(error, timeout):
    if isinstance(error, TimeoutError):
        return f"No answer within {timeout} seconds"
    if isinstance(error, ConnectionRefusedError):
        return "Closed (connection refused)"
    return getattr(error, "strerror", None) or str(error) or type(error).__name__


def _since(start):
    return round((time.monotonic() - start) * 1000)


def _certificate(secured, now):
    certificate = secured.getpeercert()
    issuer = dict(item[0] for item in certificate.get("issuer", ()))
    left = int((ssl.cert_time_to_seconds(certificate["notAfter"]) - now()) // 86400)
    date = " ".join(certificate["notAfter"].split()[i] for i in (1, 0, 3))
    text = f"Valid, {left} days left (until {date})"
    if left < RENEW_DAYS:
        text = f"{left} days left, renew soon (until {date})"
    return [
        Row("Certificate", text, left >= RENEW_DAYS),
        Row("Issued by", issuer.get("organizationName") or issuer.get("commonName") or "Unknown"),
    ]


def _http(connection, host, port, default_port):
    client = http.client.HTTPConnection(host, port)
    client.sock = connection
    name = host if port == default_port else f"{host}:{port}"
    client.request("HEAD", "/", headers={
        "Host": name, "User-Agent": f"HostsManager/{__version__}", "Connection": "close"})
    response = client.getresponse()
    rows = [Row("HTTP", f"{response.status} {response.reason}".strip(), response.status < 400)]
    location = response.getheader("Location")
    if location and 300 <= response.status < 400:
        rows.append(Row("Redirects to", location[:200]))
    return rows


def check(host, address, port, timeout, kind=None, connect=socket.create_connection,
          context=None, now=time.time) -> Report:
    """Connect to address as host: TCP, then TLS and HTTP when the port calls for them."""
    if hosts_core.is_blocked(address):
        # Connecting to 0.0.0.0 would reach this computer, which is not what was asked.
        return Report([Row("TCP", "This name is blocked, so there is nothing to connect to.",
                           False)], {})
    kind = kind or kind_of(port)
    rows, timings = [], {}
    started = time.monotonic()
    try:
        connection = connect((address, port), timeout=timeout)
    except OSError as error:
        return Report([Row("TCP", _reason(error, timeout), False)], timings)
    timings["TCP"] = _since(started)
    rows.append(Row("TCP", "Open"))
    step = "TLS"
    try:
        if kind == "https":
            started = time.monotonic()
            context = context or ssl.create_default_context()
            connection = context.wrap_socket(connection, server_hostname=host)
            timings["TLS"] = _since(started)
            rows.append(Row("TLS", connection.version() or "Connected"))
            rows += _certificate(connection, now)
        if kind in ("https", "http"):
            step = "HTTP"
            started = time.monotonic()
            rows += _http(connection, host, port, 443 if kind == "https" else 80)
            timings["Server"] = _since(started)
    except ssl.SSLCertVerificationError as error:
        rows.append(Row("Certificate", f"Not trusted: {error.verify_message}", False))
    except (OSError, http.client.HTTPException, ValueError) as error:
        rows.append(Row(step, _reason(error, timeout), False))
    finally:
        connection.close()
    return Report(rows, timings)
