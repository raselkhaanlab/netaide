import struct
import tempfile
import unittest
from pathlib import Path

from netaide import executables


def elf(machine):
    head = bytearray(64)
    head[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<H", head, 18, machine)
    return bytes(head)


class ProblemHereTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def check(self, data, system="linux", machine="x86_64"):
        path = self.folder / "program"
        path.write_bytes(data)
        return executables.problem_here(path, system, machine)

    def test_a_program_for_this_system_and_processor_has_no_problem(self):
        self.assertEqual(self.check(elf(62)), "")
        self.assertEqual(self.check(elf(183), machine="aarch64"), "")
        self.assertEqual(self.check(elf(183), machine="arm64"), "")

    def test_the_wrong_processor_or_system_is_named(self):
        self.assertIn("elf/arm64", self.check(elf(183)))
        self.assertIn("needs elf/amd64", self.check(elf(183)))
        self.assertIn("needs pe/amd64", self.check(elf(62), system="win32"))
        self.assertIn("needs macho/arm64", self.check(elf(62), "darwin", "arm64"))

    def test_a_script_or_an_empty_file_is_not_a_program(self):
        self.assertIn("None/None", self.check(b"#!/bin/sh\n"))
        self.assertIn("None/None", self.check(b""))

    def test_an_unreadable_file_is_reported(self):
        self.assertIn("cannot be read", executables.problem_here(self.folder / "nothing"))

    def test_an_unknown_processor_never_matches(self):
        self.assertIn("needs elf/None", self.check(elf(62), machine="riscv64"))
