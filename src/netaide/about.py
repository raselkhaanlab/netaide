"""Facts shown in the About window."""

from . import __version__

VERSION = __version__
NAME = "NetAide"
SUMMARY = (
    "A desktop toolkit that helps developers manage and troubleshoot local networking, from "
    "host mappings and DNS to connections, ports and local HTTPS names."
)
AUTHOR = "Md Rasel Khan"
EMAIL = "mdraselkhanparla@gmail.com"
GITHUB = "https://github.com/raselkhaanlab"
LINKEDIN = ""
SOURCE = "https://github.com/raselkhaanlab/netaide"
ISSUES = SOURCE + "/issues"
LICENSE = "MIT License"
YEAR = 2026


def short(address):
    """An address as people read it, without the scheme or a www prefix."""
    return address.split("://")[-1].removeprefix("www.").rstrip("/")
