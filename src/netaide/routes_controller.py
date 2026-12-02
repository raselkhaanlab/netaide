"""Everything the Routes page does, without a window: routes, setup, hosts entries, start and stop.

Each method may wait for a program or an administrator prompt, so the page calls them off the
interface thread.
"""

from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from cryptography import x509

from . import (
    browser_trust,
    executables,
    hosts_core,
    proxy,
    proxy_ca,
    proxy_service,
    system_ops,
    trust_admin,
)

INSTALLED_CADDY = system_ops.PROXY_PROGRAM
LOOPBACK_PAIR = ("127.0.0.1", "::1")
HOSTS_SUFFIX = ".test"
NO_PROGRAM = "The proxy program is not part of this copy of NetAide."


def caddy_candidates(platform=sys.platform, frozen=None, executable=None, source_root=None):
    name = "caddy.exe" if platform == "win32" else "caddy"
    if frozen if frozen is not None else getattr(sys, "frozen", False):
        folder = Path(executable or sys.executable).parent
        return [folder / name, folder.parent / "Resources" / name]
    root = source_root or Path(__file__).resolve().parents[2]
    found = [root / "build" / "caddy" / name]
    if platform.startswith("linux"):
        found.insert(0, INSTALLED_CADDY)
    return found


def find_caddy(candidates=None):
    for path in candidates if candidates is not None else caddy_candidates():
        if Path(path).is_file():
            return Path(path)
    return None


@dataclass(frozen=True)
class Step:
    name: str
    ok: bool
    message: str = ""
    cancelled: bool = False


@dataclass(frozen=True)
class HostsPlan:
    text: str
    added: tuple = ()
    conflicts: tuple = ()

    @property
    def changed(self):
        return bool(self.added)


@dataclass(frozen=True)
class Status:
    routes: tuple
    program_problem: str
    running: bool
    certificate: str
    certificate_problem: str
    system_trusted: bool
    browsers_supported: bool
    browsers_tool: bool
    browsers: tuple = ()
    hosts_missing: tuple = field(default=())
    hosts_conflicts: tuple = field(default=())

    @property
    def browsers_trusted(self):
        return bool(self.browsers) and all(trusted for _label, trusted in self.browsers)


class RoutesController:
    def __init__(self, folder, platform=sys.platform, caddy="find", service=None,
                 admin_trust=None, browser=None, trusted=trust_admin.is_trusted):
        self.platform = platform
        self.caddy = find_caddy() if caddy == "find" else caddy
        self.service = service or proxy_service.Proxy(folder, self.caddy or "caddy-is-missing")
        self.store = proxy.RouteStore(self.service.layout.routes)
        self.admin_trust = admin_trust or trust_admin.AdminTrust(platform)
        self.browser = browser or browser_trust.BrowserTrust(platform)
        self._trusted = trusted

    @property
    def certificate_path(self):
        return proxy_ca.certificate_path(self.service.layout.ca)

    def routes(self):
        return self.store.load()

    def add(self, host, port):
        route = proxy.make_route(host, port)
        self.store.save(proxy.with_route(self.routes(), route))
        return route

    def update(self, old_host, host, port, enabled=True):
        route = proxy.make_route(host, port, enabled)
        self.store.save(proxy.with_route(self.routes(), route, replacing=old_host))
        return route

    def remove(self, host):
        self.store.save(proxy.without(self.routes(), host))

    def set_enabled(self, host, enabled):
        route = next((item for item in self.routes() if item.host == host), None)
        if route is None:
            raise proxy.ProxyError(f"There is no route for {host}.")
        self.store.save(proxy.with_route(
            self.routes(), proxy.Route(route.host, route.port, bool(enabled)), replacing=host))

    def url(self, host):
        port = self.service.https_port
        return f"https://{host}{'' if port == proxy.HTTPS_PORT else f':{port}'}/"

    def program_problem(self):
        if not self.caddy:
            return NO_PROGRAM
        problem = executables.problem_here(self.caddy, self.platform)
        return f"The proxy program cannot run here. {problem}" if problem else ""

    def running(self):
        return self.service.running()

    def start(self):
        problem = self.program_problem()
        if problem:
            raise proxy_service.ProxyServiceError(problem)
        return self.service.start(self.routes())

    def stop(self):
        return self.service.stop()

    def apply(self):
        """Make a running proxy follow the routes: restart it, or stop it when none is on."""
        if not self.service.running():
            return False
        routes = self.routes()
        if any(route.enabled for route in routes):
            self.service.restart(routes)
        else:
            self.service.stop()
        return True

    def hosts_plan(self, hosts_text):
        """The hosts file with the entries the enabled .test routes still need, in one text."""
        document = hosts_core.HostsDocument(hosts_text)
        added, conflicts = [], []
        for route in self.routes():
            if not route.enabled or not route.host.endswith(HOSTS_SUFFIX):
                continue
            pairs = hosts_core.build_pairs(*LOOPBACK_PAIR, route.host)
            plan = document.plan(pairs)
            if plan.host_conflicts:
                conflicts.append(route.host)
            elif plan.new:
                document.apply(plan.new)
                added.append(route.host)
        return HostsPlan(document.text(), tuple(added), tuple(conflicts))

    def status(self, hosts_text=""):
        routes = tuple(self.routes())
        layout = self.service.layout
        certificate, why = "missing", ""
        has_files = (proxy_ca.certificate_path(layout.ca).exists()
                     and proxy_ca.key_path(layout.ca).exists())
        if has_files:
            try:
                proxy_ca.load_root(layout.ca)
                certificate = "ok"
            except proxy_ca.CaError as error:
                certificate, why = "problem", str(error)
        usable = certificate == "ok"
        system = usable and self._trusted(self.certificate_path, self.platform)
        browsers = ()
        if usable and self.browser.available():
            browsers = tuple((store.label, trusted)
                             for store, trusted in self.browser.status(self.certificate_path))
        plan = self.hosts_plan(hosts_text)
        return Status(
            routes, self.program_problem(), self.service.running(), certificate, why,
            bool(system), self.browser.supported(),
            self.browser.available() if self.browser.supported() else False,
            browsers, plan.added, plan.conflicts)

    def set_up(self):
        """Make the certificate and trust it in the system and the browsers: a step each."""
        steps = []
        try:
            root = proxy_ca.ensure_root(self.service.layout.ca)
        except proxy_ca.CaError as error:
            return [Step("Certificate", False, str(error))]
        steps.append(Step("Certificate", True))
        if self._trusted(self.certificate_path, self.platform):
            steps.append(Step("System trust", True, "Already trusted."))
        else:
            try:
                self.admin_trust.install(self.certificate_path, proxy_ca.fingerprint(root))
                steps.append(Step("System trust", True))
            except system_ops.Cancelled as error:
                steps.append(Step("System trust", False, str(error), cancelled=True))
            except system_ops.SystemOpError as error:
                steps.append(Step("System trust", False, str(error)))
        steps.append(self._trust_browsers())
        return steps

    def _trust_browsers(self):
        if not self.browser.supported():
            return Step("Browser trust", True, "Browsers here use the system's list.")
        try:
            results = self.browser.install(self.certificate_path)
        except browser_trust.BrowserTrustError as error:
            return Step("Browser trust", False, str(error))
        failed = [f"{result.store.label}: {result.message}" for result in results if not result.ok]
        if failed:
            return Step("Browser trust", False, "\n".join(failed))
        if not results:
            return Step("Browser trust", True, "No Chrome or Firefox profile was found.")
        return Step("Browser trust", True)

    def remove_setup(self):
        """Take the proxy, the trust in its certificate and the certificate itself away.

        The routes and the hosts lines stay. The certificate and its key are kept when the system
        still trusts it, so that removing can be tried again.
        """
        layout = self.service.layout
        try:
            self.service.stop()
        except proxy_service.ProxyServiceError as error:
            return [Step("Proxy", False, str(error))]
        steps = [Step("Proxy", True)]
        system = self._untrust_system()
        steps += [system, self._untrust_browsers()]
        if not system.ok:
            return steps + [Step("Certificate", False, "Kept, so that removing can be tried again.",
                                 cancelled=system.cancelled)]
        try:
            proxy_ca.remove_root(layout.ca)
            shutil.rmtree(layout.work, ignore_errors=True)
            try:
                layout.ca.rmdir()
            except OSError:
                pass
            if layout.work.exists():
                raise OSError(f"{layout.work} could not be removed.")
        except OSError as error:
            return steps + [Step("Certificate", False, str(error))]
        return steps + [Step("Certificate", True)]

    def _untrust_system(self):
        try:
            certificate = x509.load_pem_x509_certificate(self.certificate_path.read_bytes())
        except (OSError, ValueError):
            return Step("System trust", True, "There is no certificate of NetAide here.")
        try:
            self.admin_trust.remove(self.certificate_path, proxy_ca.fingerprint(certificate))
        except system_ops.Cancelled as error:
            return Step("System trust", False, str(error), cancelled=True)
        except system_ops.SystemOpError as error:
            return Step("System trust", False, str(error))
        return Step("System trust", True)

    def _untrust_browsers(self):
        name = "Browser trust"
        if not self.browser.supported():
            return Step(name, True, "Browsers here use the system's list.")
        if not self.browser.available():
            return Step(name, False, browser_trust.INSTALL_HINT)
        try:
            results = self.browser.remove_all()
        except browser_trust.BrowserTrustError as error:
            return Step(name, False, str(error))
        failed = [f"{result.store.label}: {result.message}" for result in results if not result.ok]
        return Step(name, False, "\n".join(failed)) if failed else Step(name, True)
