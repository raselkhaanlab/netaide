import socket
import subprocess
import sys
import unittest
from types import SimpleNamespace

from hosts_manager import ports


class Gone(Exception):
    pass


class Denied(Exception):
    pass


class Late(Exception):
    pass


def socket_of(port, ip="127.0.0.1", pid=None, status="LISTEN"):
    return SimpleNamespace(laddr=SimpleNamespace(ip=ip, port=port), status=status, pid=pid)


class FakeProcess:
    def __init__(self, pid, name="node", user="me", started=100.0, sockets=(), stubborn=False,
                 denied=(), parents=()):
        self.pid, self._name, self._user, self._started = pid, name, user, started
        self.sockets, self.stubborn, self.denied = list(sockets), stubborn, set(denied)
        self.signals, self._parents, self.zombie = [], list(parents), False

    def _read(self, key, value):
        if key in self.denied:
            raise Denied()
        return value

    def name(self):
        return self._read("name", self._name)

    def username(self):
        return self._read("username", self._user)

    def create_time(self):
        return self._read("create_time", self._started)

    def cmdline(self):
        return self._read("cmdline", [self._name, "server.js"])

    def cwd(self):
        return self._read("cwd", "/srv/api")

    def net_connections(self, kind):
        return self._read("connections", self.sockets)

    def parents(self):
        return self._parents

    def status(self):
        return "zombie" if self.zombie else "running"

    def terminate(self):
        self.signals.append("terminate")
        if "signal" in self.denied:
            raise Denied()

    def kill(self):
        self.signals.append("kill")
        self.stubborn = False

    def wait(self, timeout):
        if self.stubborn:
            raise Late()


class FakeApi:
    NoSuchProcess, AccessDenied, TimeoutExpired = Gone, Denied, Late
    ZombieProcess = type("Zombie", (Gone,), {})
    CONN_LISTEN, STATUS_ZOMBIE = "LISTEN", "zombie"

    def __init__(self, processes=(), sockets=(), restricted=False):
        self.me = FakeProcess(999, name="python", parents=[FakeProcess(998)])
        self.table = {p.pid: p for p in processes}
        self.sockets, self.restricted = list(sockets), restricted

    def Process(self, pid=None):
        if pid is None or pid == self.me.pid:
            return self.me
        if pid not in self.table:
            raise Gone()
        return self.table[pid]

    def process_iter(self):
        return list(self.table.values())

    def net_connections(self, kind):
        if self.restricted:
            raise Denied()
        return self.sockets


def source(api, platform="linux", groups=None, keep=()):
    return ports.Ports(
        api=api, platform=platform, cgroup=lambda pid: (groups or {}).get(pid, ""), keep=keep)


class ListTest(unittest.TestCase):
    def test_lists_listening_sockets_by_port_with_details(self):
        api = FakeApi(
            [FakeProcess(20, "java"), FakeProcess(10)],
            [socket_of(8080, "0.0.0.0", 20), socket_of(8080, "::", 20), socket_of(3000, pid=10),
             socket_of(55000, pid=10, status="ESTABLISHED")])
        found = source(api).listeners()
        self.assertEqual([(f.port, f.address, f.name, f.pid) for f in found],
                         [(3000, "127.0.0.1", "node", 10), (8080, "0.0.0.0, ::", "java", 20)])
        self.assertEqual((found[0].command, found[0].folder, found[0].mine, found[0].user),
                         ("node server.js", "/srv/api", True, "me"))

    def test_unknown_owner_is_listed_once_per_port(self):
        api = FakeApi(sockets=[socket_of(5432, "127.0.0.1"), socket_of(5432, "::1")])
        (found,) = source(api).listeners()
        self.assertEqual((found.pid, found.name, found.mine, found.address),
                         (None, "", False, "127.0.0.1, ::1"))

    def test_other_users_and_unreadable_details(self):
        api = FakeApi(
            [FakeProcess(10, user="postgres", denied={"cwd", "cmdline"}),
             FakeProcess(11, denied={"username", "create_time"})],
            [socket_of(1, pid=10), socket_of(2, pid=11), socket_of(3, pid=12)])
        first, second, gone = source(api).listeners()
        self.assertEqual((first.mine, first.user, first.command, first.folder),
                         (False, "postgres", "", ""))
        self.assertEqual((second.mine, second.user, second.started), (False, "", None))
        self.assertEqual((gone.pid, gone.name, gone.mine), (12, "", False))

    def test_falls_back_to_each_process_where_the_full_list_needs_admin(self):
        api = FakeApi(
            [FakeProcess(10, sockets=[socket_of(3000)]),
             FakeProcess(11, user="root", denied={"connections"})], restricted=True)
        self.assertEqual([(f.port, f.pid) for f in source(api, "darwin").listeners()],
                         [(3000, 10)])

    def test_supports_the_older_library_method_name(self):
        process = FakeProcess(10)
        old = SimpleNamespace(connections=lambda kind: [socket_of(80)])
        self.assertEqual(ports._connections_of(old)("tcp")[0].laddr.port, 80)
        self.assertEqual(ports._connections_of(process), process.net_connections)


class StopTest(unittest.TestCase):
    def listener(self, process, platform="linux", api=None):
        api = api or FakeApi([process], [socket_of(3000, pid=process.pid)])
        src = source(api, platform)
        return src, src.listeners()[0]

    def test_asks_the_process_to_end_and_forces_only_when_told(self):
        process = FakeProcess(10, stubborn=True)
        src, listener = self.listener(process)
        self.assertEqual(src.stop(listener), ports.RUNNING)
        self.assertEqual(src.stop(listener, force=True), ports.STOPPED)
        self.assertEqual(process.signals, ["terminate", "kill"])

    def test_a_zombie_counts_as_stopped(self):
        process = FakeProcess(10, stubborn=True)
        process.zombie = True
        src, listener = self.listener(process)
        self.assertEqual(src.stop(listener), ports.STOPPED)

    def test_an_ended_process_counts_as_stopped(self):
        api = FakeApi([FakeProcess(10)], [socket_of(3000, pid=10)])
        src, listener = self.listener(api.table[10], api=api)
        del api.table[10]
        self.assertEqual(src.stop(listener), ports.STOPPED)

    def test_never_signals_a_reused_pid(self):
        process = FakeProcess(10)
        src, listener = self.listener(process)
        process._started = 200.0
        with self.assertRaisesRegex(ports.StopError, "another process"):
            src.stop(listener)
        self.assertEqual(process.signals, [])

    def test_refuses_protected_foreign_and_own_processes(self):
        for process, platform, words in (
            (FakeProcess(1, "init"), "linux", "operating system"),
            (FakeProcess(10, "systemd"), "linux", "operating system"),
            (FakeProcess(4, "System"), "win32", "operating system"),
            (FakeProcess(10, "svchost.exe"), "win32", "operating system"),
            (FakeProcess(10, "launchd"), "darwin", "operating system"),
            (FakeProcess(10, user="root"), "linux", "another user"),
            (FakeProcess(10, denied={"create_time"}), "linux", "another user"),
            (FakeProcess(998), "linux", "Hosts Manager"),
            (FakeProcess(999), "linux", "Hosts Manager"),
        ):
            with self.subTest(pid=process.pid, name=process._name):
                api = FakeApi([process], [socket_of(3000, pid=process.pid)])
                if process.pid == 999:
                    api.me = process
                    process._parents = []
                src = source(api, platform)
                listener = src.listeners()[0]
                self.assertIn(words, src.refusal(listener))
                with self.assertRaises(ports.StopError):
                    src.stop(listener, force=True)
                self.assertEqual(process.signals, [])

    def test_unknown_owner_cannot_be_stopped(self):
        src = source(FakeApi(sockets=[socket_of(80)]))
        self.assertIn("not visible", src.refusal(src.listeners()[0]))

    def test_denied_signal_is_explained(self):
        src, listener = self.listener(FakeProcess(10, denied={"signal"}))
        with self.assertRaisesRegex(ports.StopError, "not allowed"):
            src.stop(listener)

    def test_warns_about_the_airplay_receiver(self):
        src, listener = self.listener(FakeProcess(10, "ControlCenter"), "darwin")
        self.assertIn("AirPlay", src.warning(listener))
        src, listener = self.listener(FakeProcess(10))
        self.assertEqual(src.warning(listener), "")


class RemedyTest(unittest.TestCase):
    def one(self, process, group="", platform="linux"):
        api = FakeApi([process], [socket_of(3306, pid=process.pid)])
        src = source(api, platform, {process.pid: group})
        return src, src.listeners()[0]

    def test_docker_and_services_are_stopped_with_their_own_command(self):
        for process, group, command in (
            (FakeProcess(10, "docker-proxy", "root"), "0::/system.slice/docker.service\n",
             "docker ps --filter publish=3306"),
            (FakeProcess(10, "com.docker.backend"), "", "docker ps --filter publish=3306"),
            (FakeProcess(10, "mysqld", "999"),
             "0::/system.slice/docker-0123456789abcdef0123.scope\n", "docker stop 0123456789ab"),
            (FakeProcess(10, "mysqld", "mysql"), "0::/system.slice/mysql.service\n",
             "sudo systemctl stop mysql.service"),
            (FakeProcess(10, "postgres", "postgres"),
             "0::/system.slice/system-postgresql.slice/postgresql@16-main.service\n",
             "sudo systemctl stop postgresql@16-main.service"),
        ):
            with self.subTest(command=command):
                src, listener = self.one(process, group)
                self.assertEqual(src.remedy(listener)[1], command)
                for admin in (False, True):
                    self.assertTrue(src.refusal(listener, admin=admin))
                    with self.assertRaises(ports.StopError):
                        src.stop(listener, force=True, admin=admin)
                self.assertEqual(process.signals, [])

    def test_your_own_process_under_a_service_stays_stoppable(self):
        src, listener = self.one(FakeProcess(10), "0::/system.slice/cron.service\n")
        self.assertIsNone(src.remedy(listener))
        self.assertEqual(src.refusal(listener), "")

    def test_your_session_is_not_mistaken_for_a_service(self):
        group = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/x.scope\n"
        src, listener = self.one(FakeProcess(10, user="root"), group)
        self.assertIsNone(src.remedy(listener))

    def test_administrator_may_stop_another_users_process_but_not_the_system(self):
        src, listener = self.one(FakeProcess(10, "java", "ci"))
        self.assertIn("another user", src.refusal(listener))
        self.assertEqual(src.refusal(listener, admin=True), "")
        self.assertEqual(src.stop(listener, admin=True), ports.STOPPED)
        for name, platform in (
            ("systemd-resolve", "linux"), ("mDNSResponder", "darwin"), ("lsass.exe", "win32"),
        ):
            src, listener = self.one(FakeProcess(10, name, "root"), platform=platform)
            self.assertIn("operating system", src.refusal(listener, admin=True))

    def test_the_app_given_to_the_helper_is_protected(self):
        app_process = FakeProcess(50, "python", parents=[FakeProcess(40)])
        api = FakeApi([app_process, FakeProcess(40, "bash")],
                      [socket_of(1, pid=50), socket_of(2, pid=40)])
        src = source(api, keep=[50])
        for listener in src.listeners():
            self.assertIn("Hosts Manager", src.refusal(listener, admin=True))


class AdminCommandTest(unittest.TestCase):
    def setUp(self):
        self.process = FakeProcess(10, "java", "ci")
        self.api = FakeApi([self.process], [socket_of(8080, pid=10)])
        self.api.pid_exists = lambda pid: pid in self.api.table
        self.source = source(self.api)

    def test_lists_everything(self):
        reply = ports.admin(["list"], self.source)
        self.assertEqual(reply["listeners"][0]["name"], "java")

    def test_stops_after_checking_again_and_lists_the_result(self):
        reply = ports.admin(["stop", "10", "100.0", "0", "0"], self.source)
        self.assertEqual(reply["result"], ports.STOPPED)
        self.assertEqual(self.process.signals, ["terminate"])
        self.assertIn("listeners", reply)

    def test_forces_when_asked(self):
        ports.admin(["stop", "10", "100.0", "1", "0"], self.source)
        self.assertEqual(self.process.signals, ["kill"])

    def test_refuses_a_reused_pid_a_silent_process_and_bad_input(self):
        silent = FakeProcess(11, "cron", "root")
        self.api.table[11] = silent
        for arguments, words in (
            (["stop", "10", "99.0", "1", "0"], "another process"),
            (["stop", "11", "100.0", "1", "0"], "no longer listening"),
            (["stop", "x", "100.0", "1", "0"], "not understood"),
            (["stop", "10"], "not understood"),
            (["remove", "10"], "not understood"),
        ):
            with self.subTest(arguments=arguments):
                with self.assertRaisesRegex(ports.StopError, words):
                    ports.admin(arguments, self.source)
        self.assertEqual((self.process.signals, silent.signals), ([], []))

    def test_a_root_service_is_refused_although_the_helper_runs_as_root(self):
        daemon = FakeProcess(12, "mysqld", "root")
        api = FakeApi([daemon], [socket_of(3306, pid=12)])
        api.me = FakeProcess(999, "python", "root")
        helper = source(api, groups={12: "0::/system.slice/mysql.service\n"})
        with self.assertRaisesRegex(ports.StopError, "mysql.service"):
            ports.admin(["stop", "12", "100.0", "1", "0"], helper)
        self.assertEqual(daemon.signals, [])

    def test_an_ended_process_counts_as_stopped(self):
        reply = ports.admin(["stop", "77", "100.0", "0", "0"], self.source)
        self.assertEqual(reply["result"], ports.STOPPED)


class RealPortTest(unittest.TestCase):
    def test_finds_and_stops_a_real_server(self):
        server = subprocess.Popen(
            [sys.executable, "-c",
             "import socket,time; s=socket.socket(); s.bind(('127.0.0.1',0)); s.listen(); "
             "print(s.getsockname()[1], flush=True); time.sleep(60)"],
            stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        port = int(server.stdout.readline())
        src = ports.Ports()
        found = [f for f in src.listeners() if f.port == port]
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].mine)
        self.assertEqual(src.refusal(found[0]), "")
        self.assertTrue(src.in_use(port))
        self.assertEqual(src.stop(found[0]), ports.STOPPED)
        server.wait(10)
        self.assertFalse(src.in_use(port))

    def test_a_bound_port_counts_as_in_use(self):
        with socket.socket() as held:
            held.bind(("0.0.0.0", 0))
            held.listen()
            self.assertTrue(ports.Ports().in_use(held.getsockname()[1]))


if __name__ == "__main__":
    unittest.main()
