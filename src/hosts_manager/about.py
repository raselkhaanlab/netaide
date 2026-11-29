"""Facts shown in the About window."""

from . import __version__

VERSION = __version__
NAME = "Hosts Manager"
SUMMARY = (
    "Edit and block hosts file entries, switch profiles such as dev and prod, check where a "
    "domain points, test connections to servers, see which program holds a port and stop it, "
    "and flush the DNS cache."
)
AUTHOR = "Md Rasel Khan"
EMAIL = "mdraselkhanparla@gmail.com"
GITHUB = "https://github.com/raselkhaanlab"
LINKEDIN = ""
SOURCE = "https://github.com/raselkhaanlab/hosts-manager"
ISSUES = SOURCE + "/issues"
LICENSE = "MIT License"
YEAR = 2026


def short(address):
    """An address as people read it, without the scheme or a www prefix."""
    return address.split("://")[-1].removeprefix("www.").rstrip("/")
