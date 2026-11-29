import time
import unittest

from hosts_manager import hosts_core as core

SAMPLE = (
    "127.0.0.1 localhost\n"
    "# a comment\n"
    "\n"
    "10.0.0.5\tapi.example.test web.example.test # team box\n"
    "::1     ip6-localhost ip6-loopback\n"
    "#10.0.0.9 disabled.example.test\n"
)


def pairs(doc):
    return [(e.ip, e.host) for e in doc.entries()]


class ParseTest(unittest.TestCase):
    def test_lists_one_entry_per_hostname_and_skips_comments(self):
        self.assertEqual(
            pairs(core.HostsDocument(SAMPLE)),
            [
                ("127.0.0.1", "localhost"),
                ("10.0.0.5", "api.example.test"),
                ("10.0.0.5", "web.example.test"),
                ("::1", "ip6-localhost"),
                ("::1", "ip6-loopback"),
            ],
        )

    def test_unchanged_document_renders_identically(self):
        for text in (SAMPLE, SAMPLE.replace("\n", "\r\n"), "1.1.1.1 a", "", "﻿1.1.1.1 a\r\n"):
            self.assertEqual(core.HostsDocument(text).text(), text)

    def test_byte_order_mark_does_not_hide_first_entry(self):
        self.assertEqual(pairs(core.HostsDocument("﻿1.1.1.1 a\n")), [("1.1.1.1", "a")])

    def test_non_ip_lines_are_not_entries(self):
        self.assertEqual(pairs(core.HostsDocument("garbage line\n999.1.1.1 x\n")), [])


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.entries = core.HostsDocument(SAMPLE).entries()

    def hosts(self, query):
        return [e.host for e in core.search(self.entries, query)]

    def test_partial_ip(self):
        self.assertEqual(self.hosts("0.0.5"), ["api.example.test", "web.example.test"])

    def test_partial_host_ignores_case_and_spaces(self):
        self.assertEqual(self.hosts("  WEB.exam "), ["web.example.test"])

    def test_empty_query_returns_all(self):
        self.assertEqual(len(self.hosts("")), 5)

    def test_no_match(self):
        self.assertEqual(self.hosts("nothing"), [])


class FilterTest(unittest.TestCase):
    def setUp(self):
        self.entries = core.HostsDocument(
            "1.1.1.1 a\n::2 b\n0.0.0.0 ads\n0:0:0:0:0:0:0:0 ads\n"
        ).entries()

    def hosts(self, **filters):
        return [(e.ip, e.host) for e in core.search(self.entries, "", **filters)]

    def test_by_family(self):
        self.assertEqual(self.hosts(family=4), [("1.1.1.1", "a"), ("0.0.0.0", "ads")])
        self.assertEqual(self.hosts(family=6), [("::2", "b"), ("0:0:0:0:0:0:0:0", "ads")])

    def test_by_blocked_state_including_long_ipv6_form(self):
        self.assertEqual([h for _, h in self.hosts(blocked=True)], ["ads", "ads"])
        self.assertEqual([h for _, h in self.hosts(blocked=False)], ["a", "b"])

    def test_filters_combine_with_query(self):
        self.assertEqual(len(core.search(self.entries, "ads", family=6, blocked=True)), 1)
        self.assertEqual(core.search(self.entries, "a", family=6, blocked=False), [])


class BuildPairsTest(unittest.TestCase):
    def test_either_family_alone_or_both(self):
        self.assertEqual(core.build_pairs("1.1.1.1", "", "a"), [("1.1.1.1", "a")])
        self.assertEqual(core.build_pairs("", " ::2 ", " a "), [("::2", "a")])
        self.assertEqual(core.build_pairs("1.1.1.1", "fe80::1%lo0", "a"),
                         [("1.1.1.1", "a"), ("fe80::1%lo0", "a")])

    def test_blocking_one_family_adds_the_other(self):
        both = [("0.0.0.0", "a"), ("::", "a")]
        self.assertEqual(core.build_pairs("0.0.0.0", "", "a"), both)
        self.assertEqual(core.build_pairs("", "::", "a"), both)
        self.assertEqual(core.build_pairs("0.0.0.0", "::", "a"), both)

    def test_rejects_invalid_values(self):
        bad = [
            ("", "", "a"),
            ("300.1.1.1", "", "a"),
            ("::1", "", "a"),
            ("", "1.1.1.1", "a"),
            ("1.1.1.1", "nope", "a"),
            ("0.0.0.0", "::5", "a"),
            ("1.1.1.1", "::", "a"),
            ("1.1.1.1", "", ""),
            ("1.1.1.1", "", "two words"),
            ("1.1.1.1", "", "a#b"),
            ("1.1.1.1", "", "-a"),
            ("1.1.1.1", "", "a..b"),
            ("1.1.1.1", "", "x" * 64),
            ("1.1.1.1", "", "a\n6.6.6.6 evil"),
            ("", "fe80::1%a b", "a"),
            ("", "fe80::1%x\n6.6.6.6", "a"),
        ]
        for ipv4, ipv6, host in bad:
            with self.subTest(values=(ipv4, ipv6, host)), self.assertRaises(core.HostsError):
                core.build_pairs(ipv4, ipv6, host)


def listed(entries):
    return [(e.ip, e.host) for e in entries]


class PlanTest(unittest.TestCase):
    def doc(self, text):
        return core.HostsDocument(text)

    def test_new_host(self):
        plan = self.doc("1.1.1.1 a\n").plan([("2.2.2.2", "b")])
        self.assertEqual((plan.new, plan.exists, plan.host_conflicts), ([("2.2.2.2", "b")], [], []))

    def test_exact_pair_exists_ignoring_case_and_ipv6_spelling(self):
        plan = self.doc("0:0::1 Abc\n").plan([("::1", "abc")])
        self.assertEqual((plan.new, plan.exists), ([], [("::1", "abc")]))

    def test_same_host_same_family_conflicts(self):
        plan = self.doc("1.1.1.1 a\n::5 a\n").plan([("2.2.2.2", "A")])
        self.assertEqual(listed(plan.host_conflicts), [("1.1.1.1", "a")])

    def test_other_family_is_not_a_conflict(self):
        self.assertEqual(self.doc("1.1.1.1 a\n").plan([("::5", "a")]).host_conflicts, [])

    def test_blocking_conflicts_with_every_real_mapping(self):
        plan = self.doc("1.1.1.1 a\n::5 a\n0.0.0.0 a\n").plan(core.build_pairs("0.0.0.0", "", "a"))
        self.assertEqual(listed(plan.host_conflicts), [("1.1.1.1", "a"), ("::5", "a")])
        self.assertEqual(plan.new, [("::", "a")])

    def test_mapping_a_blocked_host_conflicts_with_both_block_lines(self):
        plan = self.doc("0.0.0.0 a\n:: a\n").plan([("1.1.1.1", "a")])
        self.assertEqual(len(plan.host_conflicts), 2)

    def test_edited_entries_are_ignored(self):
        doc = self.doc("1.1.1.1 a\n::5 a\n")
        plan = doc.plan([("2.2.2.2", "a"), ("::5", "a")], doc.entries())
        self.assertEqual((plan.new, plan.host_conflicts), ([("2.2.2.2", "a")], []))

    def test_ip_conflicts_only_for_new_real_addresses(self):
        doc = self.doc("1.1.1.1 a b\n0.0.0.0 x\n")
        self.assertEqual(listed(doc.ip_conflicts([("1.1.1.1", "c")])),
                         [("1.1.1.1", "a"), ("1.1.1.1", "b")])
        self.assertEqual(doc.ip_conflicts([("0.0.0.0", "y")]), [])
        self.assertEqual(doc.ip_conflicts([("1.1.1.1", "z")], [doc.entries()[0]]), [])

    def test_ip_conflicts_skip_entries_being_removed(self):
        doc = self.doc("1.1.1.1 a\n")
        self.assertEqual(doc.ip_conflicts([("1.1.1.1", "c")], removals=doc.entries()), [])


class ApplyTest(unittest.TestCase):
    def apply(self, text, pairs, originals=(), removals=()):
        doc = core.HostsDocument(text)
        entries = doc.entries()
        doc.apply(pairs, [entries[i] for i in originals], [entries[i] for i in removals])
        return doc.text()

    def test_appends_lines(self):
        self.assertEqual(
            self.apply("1.1.1.1 a\n", [("2.2.2.2", "b"), ("::2", "b")]),
            "1.1.1.1 a\n2.2.2.2\tb\n::2\tb\n",
        )

    def test_handles_missing_final_newline_and_crlf(self):
        self.assertEqual(
            self.apply("# x\r\n1.1.1.1 a", [("2.2.2.2", "b")]),
            "# x\r\n1.1.1.1 a\r\n2.2.2.2\tb\r\n",
        )

    def test_skips_pairs_already_present(self):
        self.assertEqual(
            self.apply("0.0.0.0 a\n", [("0.0.0.0", "a"), ("::", "a")]),
            "0.0.0.0 a\n::\ta\n",
        )

    def test_update_keeps_position_and_comment(self):
        self.assertEqual(
            self.apply("1.1.1.1 a # note\n2.2.2.2 b\n", [("3.3.3.3", "z")], [0]),
            "3.3.3.3\tz # note\n2.2.2.2 b\n",
        )

    def test_renaming_on_shared_line_replaces_only_that_name(self):
        self.assertEqual(
            self.apply("1.1.1.1 a b c\n", [("1.1.1.1", "z")], [1]), "1.1.1.1\ta z c\n")

    def test_changing_ip_on_shared_line_moves_name_to_new_line(self):
        self.assertEqual(
            self.apply("1.1.1.1 a b\n9.9.9.9 q", [("2.2.2.2", "a")], [0]),
            "1.1.1.1\tb\n2.2.2.2\ta\n9.9.9.9 q",
        )

    def test_unchanged_entry_is_left_byte_for_byte(self):
        self.assertEqual(
            self.apply("1.1.1.1    a\n", [("1.1.1.1", "a"), ("::2", "a")], [0]),
            "1.1.1.1    a\n::2\ta\n",
        )

    def test_cleared_family_is_removed(self):
        self.assertEqual(
            self.apply("1.1.1.1 a\n::2 a\n", [("1.1.1.1", "a")], [0, 1]), "1.1.1.1 a\n")

    def test_updates_pair_and_removes_overridden_entry(self):
        self.assertEqual(
            self.apply("1.1.1.1 a\n::2 a\n3.3.3.3 b\n4.4.4.4 c\n",
                       [("5.5.5.5", "b"), ("::6", "b")], [0, 1], [2]),
            "5.5.5.5\tb\n::6\tb\n4.4.4.4 c\n",
        )

    def test_override_on_shared_line_while_adding(self):
        self.assertEqual(
            self.apply("1.1.1.1 a b\n", [("2.2.2.2", "a")], removals=[0]),
            "1.1.1.1\tb\n2.2.2.2\ta\n",
        )


class RelatedTest(unittest.TestCase):
    def related(self, text, index):
        doc = core.HostsDocument(text)
        return listed(doc.related(doc.entries()[index]))

    def test_pairs_the_other_family(self):
        text = "1.1.1.1 a\n2.2.2.2 a\n::5 a\n::6 b\n"
        self.assertEqual(self.related(text, 1), [("2.2.2.2", "a"), ("::5", "a")])

    def test_blocked_entry_brings_every_block_line_of_the_host(self):
        text = "0.0.0.0 a\n:: a\n1.1.1.1 a\n:: b\n"
        self.assertEqual(self.related(text, 1), [("0.0.0.0", "a"), ("::", "a")])

    def test_real_entry_does_not_pair_with_block_line(self):
        self.assertEqual(self.related("1.1.1.1 a\n:: a\n", 0), [("1.1.1.1", "a")])


class MatchTest(unittest.TestCase):
    def matches(self, *values, originals=()):
        doc = core.HostsDocument("1.1.1.1 a\n0.0.0.0 x\n")
        host, ip = doc.matches(*values, [doc.entries()[i] for i in originals])
        return listed(host), listed(ip)

    def test_reports_existing_host_and_ip_while_typing(self):
        self.assertEqual(self.matches("1.1.1.1", "", "X"),
                         ([("0.0.0.0", "x")], [("1.1.1.1", "a")]))

    def test_ignores_partial_input_block_addresses_and_edited_entry(self):
        self.assertEqual(self.matches("1.1.", "zz", ""), ([], []))
        self.assertEqual(self.matches("0.0.0.0", "", ""), ([], []))
        self.assertEqual(self.matches("1.1.1.1", "", "a", originals=[0]), ([], []))


class LargeFileTest(unittest.TestCase):
    def setUp(self):
        self.doc = core.HostsDocument(
            "".join(f"0.0.0.0 ad{i}.test\n10.1.{i % 250}.1 real{i}.test\n" for i in range(20000)))

    def test_grouping_many_hosts_is_fast(self):
        entries = self.doc.entries()[:1000]
        start = time.perf_counter()
        for entry in entries:
            self.doc.related(entry)
        self.assertLess(time.perf_counter() - start, 2)

    def test_live_warnings_are_fast(self):
        self.doc.matches("10.1.1.1", "", "ad5.test")
        start = time.perf_counter()
        for _ in range(200):
            host, address = self.doc.matches("10.1.1.1", "", "AD5.test")
        self.assertLess(time.perf_counter() - start, 2)
        self.assertEqual((len(host), len(address)), (1, 80))

    def test_cache_follows_edits(self):
        doc = core.HostsDocument("1.1.1.1 a\n2.2.2.2 b\n")
        first = doc.entries()[0]
        self.assertEqual(len(doc.related(first)), 1)
        doc.apply([("3.3.3.3", "c")])
        self.assertEqual([e.host for e in doc.entries()], ["a", "b", "c"])
        doc.delete([doc.entries()[0]])
        self.assertEqual([e.host for e in doc.entries()], ["b", "c"])
        self.assertEqual(doc.matches("", "", "a"), ([], []))


class DeleteTest(unittest.TestCase):
    def test_removes_whole_line_for_single_host(self):
        doc = core.HostsDocument("1.1.1.1 a\n2.2.2.2 b\n")
        doc.delete([doc.entries()[0]])
        self.assertEqual(doc.text(), "2.2.2.2 b\n")

    def test_keeps_other_hosts_and_comment_on_shared_line(self):
        doc = core.HostsDocument("1.1.1.1\ta b c # note\n")
        doc.delete([doc.entries()[1]])
        self.assertEqual(doc.text(), "1.1.1.1\ta c # note\n")

    def test_deletes_several_at_once(self):
        doc = core.HostsDocument("1.1.1.1 a b\n# keep\n2.2.2.2 c\n3.3.3.3 d\n")
        entries = doc.entries()
        doc.delete([entries[0], entries[1], entries[3]])
        self.assertEqual(doc.text(), "# keep\n2.2.2.2 c\n")


if __name__ == "__main__":
    unittest.main()
