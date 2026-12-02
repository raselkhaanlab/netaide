"""Routes of the local HTTPS proxy: which name goes to which port on this computer.

Only names under .test and .localhost are accepted, because the private certificate authority is
limited to those two. Nothing here starts a program or touches the system, so it runs anywhere.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

SUFFIXES = (".test", ".localhost")
HTTP_PORT = 80
HTTPS_PORT = 443
PROXY_PORTS = (HTTP_PORT, HTTPS_PORT)
CA_NAME = "netaide"
LOOPBACK = frozenset({"127.0.0.1", "::1", "::ffff:127.0.0.1"})
WILDCARD = frozenset({"0.0.0.0", "::", "*"})
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
UNSAFE_IN_CADDYFILE = re.compile(r'["{}\\\n\r\0]')
STORE_VERSION = 1


class ProxyError(ValueError):
    pass


@dataclass(frozen=True)
class Route:
    host: str
    port: int
    enabled: bool = True


def parse_host(value):
    host = str(value).strip().lower()
    if not host.endswith(SUFFIXES):
        raise ProxyError("Use a name that ends in .test or .localhost, for example app.test.")
    labels = host.split(".")
    if len(host) > 253 or not all(LABEL.fullmatch(label) for label in labels):
        raise ProxyError(
            f"'{value}' is not a valid name. Use letters, digits and '-', separated by dots.")
    return host


def parse_port(value):
    usable = isinstance(value, (int, str)) and not isinstance(value, bool)
    text = str(value).strip() if usable else ""
    if not text.isascii() or not text.isdigit() or not 1 <= int(text) <= 65535:
        raise ProxyError("The port must be a number from 1 to 65535.")
    port = int(text)
    if port in PROXY_PORTS:
        raise ProxyError(
            f"Port {port} is used by the proxy itself. Enter the port of your own service.")
    return port


def make_route(host, port, enabled=True):
    return Route(parse_host(host), parse_port(port), bool(enabled))


def with_route(routes, route, replacing=None):
    """The routes with this one added, or put in place of the one named by replacing."""
    others = [other for other in routes if other.host != replacing]
    if any(other.host == route.host for other in others):
        raise ProxyError(f"{route.host} already has a route.")
    return sorted([*others, route], key=lambda item: item.host)


def without(routes, host):
    return [route for route in routes if route.host != host]


def _quoted(path):
    text = Path(path).as_posix()
    if UNSAFE_IN_CADDYFILE.search(text):
        raise ProxyError(f"The folder name {text!r} has characters the proxy cannot use.")
    return f'"{text}"'


def caddyfile(routes, root_cert, root_key, data_folder, https_port=HTTPS_PORT, http_port=HTTP_PORT):
    """The whole configuration of the private Caddy, listening on this computer only."""
    lines = [
        "{",
        "\tadmin off",
        "\tskip_install_trust",
        "\tdefault_bind 127.0.0.1 [::1]",
        f"\thttp_port {int(http_port)}",
        f"\thttps_port {int(https_port)}",
        f"\tstorage file_system {_quoted(data_folder)}",
        "\tpki {",
        f"\t\tca {CA_NAME} {{",
        '\t\t\tname "NetAide Local CA"',
        "\t\t\troot {",
        f"\t\t\t\tcert {_quoted(root_cert)}",
        f"\t\t\t\tkey {_quoted(root_key)}",
        "\t\t\t}",
        "\t\t}",
        "\t}",
    ]
    if https_port != HTTPS_PORT:
        lines.append("\tauto_https disable_redirects")
    lines.append("}")
    for route in sorted(routes, key=lambda item: item.host):
        if not route.enabled:
            continue
        host, port = parse_host(route.host), parse_port(route.port)
        lines += [
            "",
            f"{host} {{",
            "\ttls {",
            "\t\tissuer internal {",
            f"\t\t\tca {CA_NAME}",
            "\t\t}",
            "\t}",
            f"\treverse_proxy 127.0.0.1:{port}",
            "}",
        ]
    return "\n".join(lines) + "\n"


def _reaches_loopback(address):
    return bool({part.strip() for part in address.split(",")} & (LOOPBACK | WILDCARD))


def conflicts(listeners, wanted=PROXY_PORTS, own_pids=()):
    """Listeners that would stop the proxy from taking its ports. A hidden owner counts too."""
    return [
        found for found in listeners
        if found.port in wanted and found.pid not in own_pids and _reaches_loopback(found.address)
    ]


class RouteStore:
    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
            rows = stored["routes"]
        except (OSError, ValueError, KeyError, TypeError):
            return []
        routes = []
        for row in rows if isinstance(rows, list) else []:
            try:
                route = make_route(row["host"], row["port"], row.get("enabled", True))
                routes = with_route(routes, route)
            except (ProxyError, KeyError, TypeError, AttributeError):
                continue
        return routes

    def save(self, routes):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        stored = {
            "version": STORE_VERSION,
            "routes": [
                {"host": route.host, "port": route.port, "enabled": route.enabled}
                for route in sorted(routes, key=lambda item: item.host)
            ],
        }
        handle, temp = tempfile.mkstemp(dir=self.path.parent, prefix=".routes-")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(stored, file)
            os.replace(temp, self.path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)
