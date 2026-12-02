"""Whether the Routes page can work here, and what to show when it cannot.

Everything behind the page needs the cryptography package. NetAide starts without it and the rest
of the program works; only this page then says what to install.
"""

from __future__ import annotations

import sys
from pathlib import Path
from tkinter import ttk

MINIMUM = 41
TRUST_FLAG = "--helper-trust"
INSTALL = (
    "Install it with your package manager (Debian and Ubuntu: sudo apt install "
    "python3-cryptography) or with pip, then start NetAide again."
)


def problem():
    """Why the Routes page cannot work, or an empty string."""
    try:
        import cryptography
    except ImportError:
        return f"The Routes page needs the Python package cryptography. {INSTALL}"
    try:
        major = int(cryptography.__version__.split(".")[0])
    except (AttributeError, ValueError):
        return ""
    if major < MINIMUM:
        return (f"The Routes page needs cryptography {MINIMUM} or later; this computer has "
                f"{cryptography.__version__}. {INSTALL}")
    return ""


def make_controller(folder):
    if problem():
        return None
    from .routes_controller import RoutesController

    return RoutesController(folder)


def make_panel(theme, parent, app):
    reason = problem()
    if reason:
        return Unavailable(theme, parent, reason)
    from .routes_panel import RoutesPanel

    return RoutesPanel(theme, parent, app)


def run_trust_helper(argv):
    """Entry of the packaged app when it is asked to act as the certificate helper."""
    if problem():
        print(problem(), file=sys.stderr)
        return 1
    from . import trust

    return trust.main(argv)


class Unavailable:
    """The page when it cannot work: one explanation, nothing to press."""

    def __init__(self, theme, parent, reason):
        self.theme = theme
        self.tree = ttk.Label(parent, text=reason, style="Muted.TLabel",
                              wraplength=theme.px(700), justify="left")
        self.tree.pack(anchor="nw", pady=(theme.px(16), 0))

    def retheme(self, theme):
        self.theme = theme

    def refresh(self):
        pass

    def show(self):
        pass


def folder_of(data):
    return Path(data) / "proxy"
