"""Try a connection to one address as a named server, step by step, with the standard library."""

from __future__ import annotations

import http.client
import socket
import ssl
import time
from dataclasses import dataclass

from . import __version__, hosts_core

# Listed in this order in the app: everyday services first.
PORTS = (
    (443, "HTTPS"), (80, "HTTP"), (8080, "HTTP alternate"), (8443, "HTTPS alternate"),
    (25, "SMTP"), (465, "SMTP over TLS"), (587, "SMTP submission"),
    (9092, "Kafka"), (5432, "PostgreSQL"), (3306, "MySQL / MariaDB"), (27017, "MongoDB"),
    (6379, "Redis"), (22, "SSH / SFTP"), (21, "FTP"), (3389, "Remote Desktop (RDP)"),
    (993, "IMAP over TLS"), (995, "POP3 over TLS"), (143, "IMAP"), (110, "POP3"),
    (2525, "SMTP alternate"), (53, "DNS"), (389, "LDAP"), (636, "LDAP over TLS"),
    (1433, "SQL Server"), (1521, "Oracle"), (9042, "Cassandra"), (9200, "Elasticsearch"),
    (11211, "Memcached"), (5672, "RabbitMQ"), (15672, "RabbitMQ management"),
    (2181, "ZooKeeper"), (6443, "Kubernetes API"), (2375, "Docker"), (2376, "Docker over TLS"),
    (3000, "Dev server / Grafana"), (4200, "Angular dev server"), (5173, "Vite dev server"),
    (8000, "Dev server"), (8081, "HTTP alternate"), (9000, "SonarQube / PHP-FPM"),
    (9090, "Prometheus"), (445, "SMB file sharing"), (2049, "NFS"), (990, "FTP over TLS"),
    (5900, "VNC"), (23, "Telnet"),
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


def _names(certificate, shown=5):
    """The names and addresses a certificate was issued for."""
    names = [value for _kind, value in certificate.get("subjectAltName", ())]
    if not names:
        return "Not listed"
    more = f" and {len(names) - shown} more" if len(names) > shown else ""
    return ", ".join(names[:shown]) + more


def _certificate(secured, now, named):
    certificate = secured.getpeercert()
    issuer = dict(item[0] for item in certificate.get("issuer", ()))
    left = int((ssl.cert_time_to_seconds(certificate["notAfter"]) - now()) // 86400)
    date = " ".join(certificate["notAfter"].split()[i] for i in (1, 0, 3))
    text = f"{'Valid' if named else 'Trusted'}, {left} days left (until {date})"
    if left < RENEW_DAYS:
        text = f"{left} days left, renew soon (until {date})"
    rows = [
        Row("Certificate", text, left >= RENEW_DAYS),
        Row("Issued by", issuer.get("organizationName") or issuer.get("commonName") or "Unknown"),
    ]
    if not named:
        rows.append(Row("Issued for", _names(certificate)))
    return rows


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
    """Connect to address: TCP, then TLS and HTTP when the port calls for them.

    host is the name to present. With None the address is tested on its own: the certificate
    chain is still verified, but no name is matched against it.
    """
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
            if host is None:
                # A certificate is normally issued for names, so only its chain is checked.
                context.check_hostname = False
            connection = context.wrap_socket(connection, server_hostname=host)
            timings["TLS"] = _since(started)
            rows.append(Row("TLS", connection.version() or "Connected"))
            rows += _certificate(connection, now, named=host is not None)
        if kind in ("https", "http"):
            step = "HTTP"
            started = time.monotonic()
            name = host or address.split("%")[0]
            if host is None and ":" in name:
                name = f"[{name}]"
            rows += _http(connection, name, port, 443 if kind == "https" else 80)
            timings["Server"] = _since(started)
    except ssl.SSLCertVerificationError as error:
        rows.append(Row("Certificate", f"Not trusted: {error.verify_message}", False))
    except (OSError, http.client.HTTPException, ValueError) as error:
        rows.append(Row(step, _reason(error, timeout), False))
    finally:
        connection.close()
    return Report(rows, timings)
