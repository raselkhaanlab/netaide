import tempfile
import time
import unittest
from pathlib import Path

from netaide import history


class SuggestTest(unittest.TestCase):
    def setUp(self):
        self.history = history.History()
        self.history.record([
            ("add", "10.0.0.5", "api.example.test"),
            ("block", "0.0.0.0", "ads.example.test"),
            ("add", "10.0.0.6", "my-api.test"),
        ])

    def hosts(self, query, **kwargs):
        return [r.host for r in self.history.suggest_hosts(query, **kwargs)]

    def test_empty_query_lists_newest_first(self):
        self.assertEqual(self.hosts(""), ["my-api.test", "ads.example.test", "api.example.test"])

    def test_prefix_matches_come_before_other_matches(self):
        self.assertEqual(self.hosts("API"), ["api.example.test", "my-api.test"])

    def test_limit(self):
        self.assertEqual(self.hosts("", limit=1), ["my-api.test"])

    def test_reusing_a_pair_moves_it_up_without_duplicating(self):
        self.history.record([("unblock", "0.0.0.0", "ADS.example.test")])
        first = self.history.suggest_hosts("")[0]
        self.assertEqual((first.host, first.action, first.uses), ("ADS.example.test", "unblock", 2))
        self.assertEqual(len(self.hosts("")), 3)

    def test_unique_by_host_for_blocking(self):
        self.history.record([("add", "1.1.1.1", "api.example.test")])
        self.assertEqual(self.hosts("api.ex", unique_hosts=True), ["api.example.test"])
        self.assertEqual(len(self.hosts("api.ex")), 2)

    def test_ip_suggestions_are_unique_and_partial(self):
        self.history.record([("add", "10.0.0.5", "other.test")])
        self.assertEqual(self.history.suggest_ips("10.0"), ["10.0.0.5", "10.0.0.6"])

    def test_ip_suggestions_by_family(self):
        self.history.record([("block", "::", "ads.example.test")])
        self.assertEqual(self.history.suggest_ips("", family=6), ["::"])
        self.assertNotIn("::", self.history.suggest_ips("", family=4))

    def test_addresses_of_a_host_follow_the_chosen_record(self):
        self.history.record([
            ("add", "1.1.1.1", "x"), ("block", "0.0.0.0", "x"), ("block", "::", "x"),
        ])
        newest = self.history.suggest_hosts("x", unique_hosts=True)[0]
        self.assertEqual(self.history.addresses(newest), {4: "0.0.0.0", 6: "::"})

    def test_oldest_records_are_dropped_at_the_limit(self):
        small = history.History(limit=2)
        small.record([("add", "1.1.1.1", name) for name in "abc"])
        self.assertEqual([r.host for r in small.suggest_hosts("")], ["c", "b"])

    def test_stays_fast_when_full(self):
        full = history.History()
        full.record([("add", "10.0.0.1", f"host{i}.test") for i in range(history.LIMIT)])
        start = time.perf_counter()
        for _ in range(20):
            full.suggest_hosts("no-such-host")
        self.assertLess((time.perf_counter() - start) / 20, 0.05)


class StorageTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "sub" / "history.json"

    def test_survives_restart_in_order(self):
        history.History(self.path).record([("add", "1.1.1.1", "a"), ("block", "0.0.0.0", "b")])
        again = history.History(self.path)
        self.assertEqual([r.host for r in again.suggest_hosts("")], ["b", "a"])
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["history.json"])

    def test_damaged_file_is_set_aside(self):
        for content in ("{not json", '{"a": 1}', '[{"ip": 1}]'):
            with self.subTest(content=content):
                self.path.parent.mkdir(exist_ok=True)
                self.path.write_text(content, encoding="utf-8")
                self.assertEqual(history.History(self.path).suggest_hosts(""), [])
                self.assertEqual(Path(str(self.path) + ".bad").read_text(), content)

    def test_write_failure_raises_but_keeps_memory(self):
        blocker = self.folder / "file"
        blocker.write_text("x")
        store = history.History(blocker / "history.json")
        with self.assertRaises(OSError):
            store.record([("add", "1.1.1.1", "a")])
        self.assertEqual(len(store.suggest_hosts("")), 1)

    def test_default_path_per_platform(self):
        home = Path("/home/u")
        self.assertEqual(history.default_path("linux", {}, home),
                         home / ".local/share/netaide/history.json")
        self.assertEqual(history.default_path("linux", {"XDG_DATA_HOME": "/d"}, home),
                         Path("/d/netaide/history.json"))
        self.assertEqual(history.default_path("darwin", {}, home),
                         home / "Library/Application Support/NetAide/history.json")
        self.assertEqual(history.default_path("win32", {"APPDATA": "/r"}, home),
                         Path("/r/NetAide/history.json"))


class FormerDataTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)

    def test_copies_the_old_folder_once_and_keeps_it(self):
        for platform, old, new in (("linux", "hosts-manager", "netaide"),
                                   ("win32", "HostsManager", "NetAide")):
            with self.subTest(platform=platform):
                former = self.base / old
                former.mkdir()
                (former / "profiles.json").write_text("[1]")
                history.adopt_former_data(self.base / new, platform)
                self.assertEqual((self.base / new / "profiles.json").read_text(), "[1]")
                (former / "profiles.json").write_text("[2]")
                history.adopt_former_data(self.base / new, platform)
                self.assertEqual((self.base / new / "profiles.json").read_text(), "[1]")
                self.assertTrue(former.is_dir())

    def test_nothing_to_copy(self):
        history.adopt_former_data(self.base / "netaide", "linux")
        self.assertFalse((self.base / "netaide").exists())


if __name__ == "__main__":
    unittest.main()
