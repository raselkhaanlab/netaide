import hashlib
import importlib.util
import io
import re
import struct
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

PACKAGING = Path(__file__).resolve().parent.parent / "packaging"


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fetcher = load(PACKAGING / "caddy_fetch.py")

ELF = {"amd64": 62, "arm64": 183}
PE = {"amd64": 0x8664, "arm64": 0xAA64}
MACHO = {"amd64": 0x01000007, "arm64": 0x0100000C}


def elf(arch):
    head = bytearray(64)
    head[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<H", head, 18, ELF[arch])
    return bytes(head)


def pe(arch):
    head = bytearray(0x100)
    head[:2] = b"MZ"
    struct.pack_into("<I", head, 0x3C, 0x80)
    head[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", head, 0x84, PE[arch])
    return bytes(head)


def macho(arch):
    head = bytearray(32)
    head[:4] = b"\xcf\xfa\xed\xfe"
    struct.pack_into("<I", head, 4, MACHO[arch])
    return bytes(head)


MAKERS = {"elf": elf, "pe": pe, "macho": macho}


def archive_of(entry, content, folder, licence=True):
    path = Path(folder) / entry["file"]
    if entry["file"].endswith(".zip"):
        with zipfile.ZipFile(path, "w") as bundle:
            bundle.writestr(entry["binary"], content)
            if licence:
                bundle.writestr("LICENSE", b"Apache licence text")
    else:
        with tarfile.open(path, "w:gz") as bundle:
            info = tarfile.TarInfo(entry["binary"])
            info.size = len(content)
            bundle.addfile(info, io.BytesIO(content))
            if licence:
                text = tarfile.TarInfo("LICENSE")
                text.size = len(b"Apache licence text")
                bundle.addfile(text, io.BytesIO(b"Apache licence text"))
    return path


def lock_for(name, entry, content, folder, licence=True):
    path = archive_of(entry, content, folder, licence)
    pinned = dict(entry, sha512=hashlib.sha512(path.read_bytes()).hexdigest())
    return {"version": "9.9.9", "url": "https://example.test/{version}/{file}",
            "platforms": {name: pinned}}


class LockFileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lock = fetcher.load_lock()

    def test_every_supported_platform_is_pinned(self):
        self.assertEqual(
            set(self.lock["platforms"]),
            {"linux-amd64", "linux-arm64", "mac-amd64", "mac-arm64",
             "windows-amd64", "windows-arm64"})

    def test_each_entry_agrees_with_its_name_and_file(self):
        kinds = {"linux": "elf", "mac": "macho", "windows": "pe"}
        for name, entry in self.lock["platforms"].items():
            system, arch = name.split("-")
            with self.subTest(name):
                self.assertEqual(entry["format"], kinds[system])
                self.assertEqual(entry["arch"], arch)
                self.assertEqual(
                    entry["file"],
                    f"caddy_{self.lock['version']}_{system}_{arch}."
                    + ("zip" if system == "windows" else "tar.gz"))
                self.assertEqual(entry["binary"], "caddy.exe" if system == "windows" else "caddy")
                self.assertRegex(entry["sha512"], re.compile(r"^[0-9a-f]{128}$"))

    def test_downloads_come_from_the_release_page_over_https(self):
        self.assertTrue(self.lock["url"].startswith(
            "https://github.com/caddyserver/caddy/releases/download/"))


class BinaryKindTest(unittest.TestCase):
    def test_names_format_and_processor(self):
        for kind, make in MAKERS.items():
            for arch in ("amd64", "arm64"):
                with self.subTest(kind=kind, arch=arch):
                    self.assertEqual(fetcher.binary_kind(make(arch)), (kind, arch))

    def test_unknown_processor_has_no_name(self):
        head = bytearray(elf("amd64"))
        struct.pack_into("<H", head, 18, 3)
        self.assertEqual(fetcher.binary_kind(bytes(head)), ("elf", None))

    def test_truncated_or_foreign_data_is_not_a_program(self):
        for data in (b"", b"MZ", b"\x7fELF", b"#!/bin/sh\n"):
            with self.subTest(data=data):
                self.assertEqual(fetcher.binary_kind(data)[1], None)

    def test_a_pe_header_pointing_outside_the_data_is_not_a_program(self):
        head = bytearray(0x50)
        head[:2] = b"MZ"
        struct.pack_into("<I", head, 0x3C, 0x4000)
        self.assertEqual(fetcher.binary_kind(bytes(head))[1], None)


class FetchTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.source = self.folder / "source"
        self.source.mkdir()
        self.out = self.folder / "out"

    def pinned(self, name="linux-amd64", content=None, arch=None, licence=True):
        entry = dict(fetcher.load_lock()["platforms"][name])
        content = content or MAKERS[entry["format"]](arch or entry["arch"]) + b"program"
        return lock_for(name, entry, content, self.source, licence), content

    def serve(self, lock, name="linux-amd64"):
        source = self.source / lock["platforms"][name]["file"]

        def get(url, destination):
            self.urls.append(url)
            Path(destination).write_bytes(source.read_bytes())
        self.urls = []
        return get

    def test_downloads_checks_and_extracts_for_every_platform(self):
        for name in fetcher.load_lock()["platforms"]:
            with self.subTest(name):
                lock, content = self.pinned(name)
                result = fetcher.fetch(name, self.out / name, lock, self.serve(lock, name))
                self.assertEqual(result.read_bytes(), content)
                self.assertEqual(result.name, lock["platforms"][name]["binary"])
                self.assertEqual(
                    (self.out / name / fetcher.LICENCE_NAME).read_bytes(),
                    b"Apache licence text")
                self.assertEqual(
                    self.urls, [f"https://example.test/9.9.9/{lock['platforms'][name]['file']}"])

    def test_a_download_with_the_wrong_checksum_is_refused_and_removed(self):
        lock, _content = self.pinned()
        lock["platforms"]["linux-amd64"]["sha512"] = "0" * 128
        with self.assertRaisesRegex(fetcher.LockError, "checksum"):
            fetcher.fetch("linux-amd64", self.out, lock, self.serve(lock))
        self.assertEqual(list(self.out.iterdir()), [])

    def test_a_program_for_another_processor_is_refused(self):
        lock, _content = self.pinned(arch="arm64")
        with self.assertRaisesRegex(fetcher.LockError, "elf/arm64.*needs elf/amd64"):
            fetcher.fetch("linux-amd64", self.out, lock, self.serve(lock))
        self.assertFalse((self.out / "caddy").exists())

    def test_a_program_of_another_system_is_refused(self):
        lock, _content = self.pinned(content=macho("amd64"))
        with self.assertRaisesRegex(fetcher.LockError, "macho/amd64.*needs elf/amd64"):
            fetcher.fetch("linux-amd64", self.out, lock, self.serve(lock))

    def test_an_archive_without_its_licence_is_refused(self):
        lock, _content = self.pinned(licence=False)
        with self.assertRaisesRegex(fetcher.LockError, "no LICENSE"):
            fetcher.fetch("linux-amd64", self.out, lock, self.serve(lock))
        self.assertFalse((self.out / "caddy").exists())

    def test_an_archive_without_the_program_is_refused(self):
        entry = dict(fetcher.load_lock()["platforms"]["linux-amd64"], binary="other")
        lock = lock_for("linux-amd64", entry, elf("amd64"), self.source)
        lock["platforms"]["linux-amd64"]["binary"] = "caddy"
        with self.assertRaisesRegex(fetcher.LockError, "has no caddy"):
            fetcher.fetch("linux-amd64", self.out, lock, self.serve(lock))

    def test_a_good_archive_already_there_is_not_downloaded_again(self):
        lock, content = self.pinned()
        fetcher.fetch("linux-amd64", self.out, lock, self.serve(lock))
        result = fetcher.fetch("linux-amd64", self.out, lock, self.serve(lock))
        self.assertEqual(self.urls, [])
        self.assertEqual(result.read_bytes(), content)

    def test_a_damaged_archive_already_there_is_downloaded_again(self):
        lock, content = self.pinned()
        self.out.mkdir()
        (self.out / lock["platforms"]["linux-amd64"]["file"]).write_bytes(b"damaged")
        result = fetcher.fetch("linux-amd64", self.out, lock, self.serve(lock))
        self.assertEqual(len(self.urls), 1)
        self.assertEqual(result.read_bytes(), content)

    def test_only_https_is_downloaded(self):
        with self.assertRaisesRegex(fetcher.LockError, "Refusing"):
            fetcher.download("http://example.test/caddy.tar.gz", self.folder / "x")

    def test_an_unpinned_platform_is_named(self):
        with self.assertRaisesRegex(fetcher.LockError, "freebsd-amd64"):
            fetcher.pinned(fetcher.load_lock(), "freebsd-amd64")


class HostPlatformTest(unittest.TestCase):
    def test_maps_this_machine_to_a_pinned_name(self):
        cases = [("linux", "x86_64", "linux-amd64"), ("linux", "aarch64", "linux-arm64"),
                 ("darwin", "arm64", "mac-arm64"), ("darwin", "x86_64", "mac-amd64"),
                 ("win32", "AMD64", "windows-amd64"), ("win32", "ARM64", "windows-arm64")]
        for system, machine, expected in cases:
            with self.subTest(system=system, machine=machine):
                self.assertEqual(fetcher.host_platform(system, machine), expected)

    def test_other_systems_and_processors_are_refused(self):
        for system, machine in (("freebsd13", "amd64"), ("linux", "riscv64")):
            with self.subTest(system=system, machine=machine), \
                    self.assertRaises(fetcher.LockError):
                fetcher.host_platform(system, machine)
