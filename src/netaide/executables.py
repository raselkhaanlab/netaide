"""Telling what a program file is made for, from its first bytes."""

from __future__ import annotations

import platform
import struct
import sys

HEADER_BYTES = 4096
PROCESSORS = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
FORMATS = {"linux": "elf", "darwin": "macho", "win32": "pe"}


def binary_kind(head):
    """Name the executable format and processor from the first bytes of a program."""
    try:
        if head[:4] == b"\x7fELF" and head[4] == 2 and head[5] == 1:
            machine = struct.unpack_from("<H", head, 18)[0]
            return "elf", {62: "amd64", 183: "arm64"}.get(machine)
        if head[:2] == b"MZ":
            offset = struct.unpack_from("<I", head, 0x3C)[0]
            if head[offset:offset + 4] == b"PE\0\0":
                machine = struct.unpack_from("<H", head, offset + 4)[0]
                return "pe", {0x8664: "amd64", 0xAA64: "arm64"}.get(machine)
        if head[:4] == b"\xcf\xfa\xed\xfe":
            cpu = struct.unpack_from("<I", head, 4)[0]
            return "macho", {0x01000007: "amd64", 0x0100000C: "arm64"}.get(cpu)
    except (IndexError, struct.error):
        pass
    return None, None


def problem_here(path, system=sys.platform, machine=None):
    """Why this file cannot run on this system and processor, or an empty string."""
    kind = FORMATS.get("linux" if system.startswith("linux") else system)
    arch = PROCESSORS.get((machine or platform.machine()).lower())
    try:
        with open(path, "rb") as file:
            found = binary_kind(file.read(HEADER_BYTES))
    except OSError as error:
        return f"It cannot be read: {error}"
    if found != (kind, arch):
        return f"It is made for {found[0]}/{found[1]}, but this system needs {kind}/{arch}."
    return ""
