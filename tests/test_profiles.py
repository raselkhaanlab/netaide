import tempfile
import unittest
from pathlib import Path

from netaide import hosts_core, profiles

BASE = (
    "127.0.0.1\tlocalhost\n"
    "# my notes\n"
    "10.9.9.9   api.shop.test   # old server\n"
    "::5 api.shop.test\n"
    "10.8.8.8 keep.test db.shop.test other.test\n"
    "1.1.1.1 untouched.test\n"
)
DEV = "# dev servers\n10.0.0.5 api.shop.test\n10.0.0.6\tdb.shop.test www.shop.test\n"
PROD = "10.2.0.5 api.shop.test\n"


def names(text):
    return [(e.ip, e.host) for e in hosts_core.HostsDocument(text).entries()]


class ParseTest(unittest.TestCase):
    def test_keeps_comments_and_normalises_entries(self):
        self.assertEqual(
            profiles.render("\n  10.0.0.5   a.test  b.test # why\n#note\n\n"),
            ["10.0.0.5\ta.test b.test # why", "#note"])

    def test_counts_names(self):
        self.assertEqual(profiles.count(DEV), 3)
        self.assertEqual(profiles.count(""), 0)

    def test_errors_name_the_line(self):
        for text, words in (
            ("10.0.0.5 a.test\nbad line here", "Line 2: 'bad' is not a valid IP"),
            ("10.0.0.5", "Line 1: add at least one host name"),
            ("10.0.0.5 a_b!.test", "Line 1: 'a_b!.test' is not a valid host name"),
            ("127.0.0.1 LocalHost", "Line 1: localhost cannot be part of a profile"),
            (f"{profiles.BEGIN} x", "Line 1: this comment is reserved"),
            (f"{profiles.OFF}1.1.1.1 a", "Line 1: this comment is reserved"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(profiles.ProfileError, words):
                profiles.render(text)

    def test_profile_names(self):
        self.assertEqual(profiles.check_name("  Dev 2.0_x-y ", []), "Dev 2.0_x-y")
        for name, words in (("", "1 to 40"), ("x" * 41, "1 to 40"), ("a\nb", "letters"),
                            ("a#b", "letters"), ("none", "reserved"), ("DEV", "already")):
            with self.subTest(name=name), self.assertRaisesRegex(profiles.ProfileError, words):
                profiles.check_name(name, ["dev"])


class ActivateTest(unittest.TestCase):
    def test_adds_a_marked_block_at_the_end(self):
        change = profiles.switch(BASE, "dev", DEV)
        self.assertIn(f"{profiles.BEGIN} dev\n# dev servers\n10.0.0.5\tapi.shop.test\n",
                      change.text)
        self.assertTrue(change.text.endswith(profiles.END + "\n"))

    def test_disables_outside_lines_that_name_the_same_host_in_either_family(self):
        change = profiles.switch(BASE, "dev", DEV)
        self.assertEqual(
            change.disabled,
            ["10.9.9.9   api.shop.test   # old server", "::5 api.shop.test",
             "10.8.8.8 keep.test db.shop.test other.test"])
        found = names(change.text)
        self.assertNotIn(("10.9.9.9", "api.shop.test"), found)
        self.assertNotIn(("::5", "api.shop.test"), found)
        self.assertNotIn(("10.8.8.8", "db.shop.test"), found)

    def test_keeps_the_other_names_of_a_disabled_line_working(self):
        found = names(profiles.switch(BASE, "dev", DEV).text)
        for expected in (("10.8.8.8", "keep.test"), ("10.8.8.8", "other.test"),
                         ("127.0.0.1", "localhost"), ("1.1.1.1", "untouched.test")):
            self.assertIn(expected, found)

    def test_a_line_with_localhost_keeps_localhost(self):
        found = names(profiles.switch("127.0.0.1 localhost api.shop.test\n", "p", PROD).text)
        self.assertCountEqual(found, [("127.0.0.1", "localhost"), ("10.2.0.5", "api.shop.test")])

    def test_turning_off_restores_every_byte(self):
        for text in (BASE, BASE.replace("\n", "\r\n"), BASE.rstrip("\n"), "", "﻿1.1.1.1 a\n",
                     "10.9.9.9 api.shop.test"):
            with self.subTest(text=text):
                active = profiles.switch(text, "dev", DEV).text
                self.assertEqual(profiles.switch(active, None).text, text)

    def test_uses_the_files_line_ending(self):
        active = profiles.switch(BASE.replace("\n", "\r\n"), "dev", DEV).text
        self.assertEqual(active.count("\n"), active.count("\r\n"))

    def test_switching_restores_the_old_profiles_lines_first(self):
        dev = profiles.switch(BASE, "dev", DEV).text
        change = profiles.switch(dev, "prod", PROD)
        self.assertEqual(change.text, profiles.switch(BASE, "prod", PROD).text)
        self.assertEqual(change.restored, ["10.8.8.8 keep.test db.shop.test other.test"])
        self.assertEqual(change.disabled, [])
        self.assertEqual(names(change.text).count(("10.2.0.5", "api.shop.test")), 1)

    def test_applying_again_changes_nothing_even_with_later_lines(self):
        active = profiles.switch(BASE, "dev", DEV).text + "2.2.2.2 later.test\n"
        self.assertEqual(profiles.switch(active, "dev", DEV).text, active)


class StateTest(unittest.TestCase):
    def test_reads_the_active_profile_and_its_lines(self):
        active = profiles.switch(BASE, "dev", DEV).text
        state = profiles.read(active)
        self.assertEqual((state.active, state.broken, state.leftover), ("dev", False, False))
        inside = {
            e.host for e in hosts_core.HostsDocument(active).entries()
            if e.line in state.lines}
        self.assertEqual(
            inside, {"api.shop.test", "db.shop.test", "www.shop.test", "keep.test",
                     "other.test"})

    def test_nothing_active(self):
        state = profiles.read(BASE)
        self.assertEqual((state.active, state.lines, state.broken), (None, frozenset(), False))

    def test_detects_changes_made_outside(self):
        active = profiles.switch(BASE, "dev", DEV).text
        self.assertFalse(profiles.modified(active, DEV))
        self.assertTrue(profiles.modified(active.replace("10.0.0.5", "10.0.0.50"), DEV))
        self.assertTrue(profiles.modified(active + "9.9.9.9 api.shop.test\n", DEV))

    def test_takes_the_block_into_the_profile_without_carried_names(self):
        active = profiles.switch(BASE, "dev", DEV).text.replace("10.0.0.5", "10.0.0.50")
        taken = profiles.block_text(active)
        self.assertIn("10.0.0.50\tapi.shop.test", taken)
        self.assertNotIn("keep.test", taken)
        profiles.render(taken)

    def test_broken_markers_are_never_rewritten(self):
        for text in (f"{profiles.BEGIN} dev\n1.1.1.1 a\n", f"{profiles.END}\n",
                     f"{profiles.BEGIN} a\n{profiles.END}\n{profiles.BEGIN} b\n{profiles.END}\n",
                     f"{profiles.END}\n{profiles.BEGIN} a\n"):
            with self.subTest(text=text):
                self.assertTrue(profiles.read(text).broken)
                with self.assertRaisesRegex(profiles.ProfileError, "markers"):
                    profiles.switch(text, "dev", DEV)

    def test_disabled_lines_without_a_block_can_be_restored(self):
        text = f"{profiles.OFF}10.9.9.9 a.test\n1.1.1.1 b.test\n"
        self.assertTrue(profiles.read(text).leftover)
        self.assertEqual(
            profiles.switch(text, None).text, "10.9.9.9 a.test\n1.1.1.1 b.test\n")


class FormerNameTest(unittest.TestCase):
    """A block written before the rename keeps working."""

    def former(self):
        text = profiles.switch(BASE, "dev", DEV).text
        for old, new in profiles.FORMER:
            text = text.replace(new, old)
        self.assertIn("Hosts Manager", text)
        return text

    def test_is_read_as_the_active_profile_and_unchanged(self):
        text = self.former()
        state = profiles.read(text)
        self.assertEqual((state.active, state.broken), ("dev", False))
        self.assertFalse(profiles.modified(text, DEV))
        self.assertNotIn("kept by", profiles.block_text(text))

    def test_switching_off_restores_the_original_file(self):
        self.assertEqual(profiles.switch(self.former(), None).text, BASE)

    def test_switching_writes_the_new_markers_only(self):
        text = profiles.switch(self.former(), "prod", PROD).text
        self.assertNotIn("Hosts Manager", text)
        self.assertEqual(text, profiles.switch(BASE, "prod", PROD).text)


class StoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, "sub", "profiles.json")

    def test_saves_renames_duplicates_and_deletes(self):
        store = profiles.Store(self.path)
        store.save("dev", DEV)
        store.save("prod", PROD)
        store.save("Dev server", DEV, previous="dev")
        self.assertEqual(store.names(), ["Dev server", "prod"])
        self.assertEqual(store.duplicate("prod"), "prod copy")
        self.assertEqual(store.duplicate("prod"), "prod copy 2")
        store.delete("prod copy")
        again = profiles.Store(self.path)
        self.assertEqual(again.names(), ["Dev server", "prod", "prod copy 2"])
        self.assertEqual(again.get("Dev server"), DEV)
        self.assertIsNone(again.get("dev"))

    def test_rejects_invalid_profiles_without_changing_anything(self):
        store = profiles.Store(self.path)
        store.save("dev", DEV)
        for name, text, previous in (("dev", PROD, None), ("x", "bad", None),
                                     ("dev", "bad", "dev")):
            with self.assertRaises(profiles.ProfileError):
                store.save(name, text, previous=previous)
        self.assertEqual(store.get("dev"), DEV)
        self.assertEqual(store.names(), ["dev"])

    def test_damaged_file_is_set_aside(self):
        self.path.parent.mkdir()
        for content in ("nope", "{}", '[{"name": 1}]'):
            self.path.write_text(content, encoding="utf-8")
            self.assertEqual(profiles.Store(self.path).names(), [])
            self.assertEqual(Path(str(self.path) + ".bad").read_text(), content)


if __name__ == "__main__":
    unittest.main()
