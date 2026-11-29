from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

THEMES = ("system", "light", "dark", "contrast")
ZOOMS = (100, 115, 130, 150)
TIMEOUTS = (2, 5, 10, 20, 30, 60)
DEFAULT_TIMEOUT = 5


def _output(command):
    return subprocess.run(
        command, capture_output=True, text=True, timeout=3,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout


def system_theme(platform=sys.platform, run=_output):
    """Return "light" or "dark" as the desktop is set, or None if it cannot be read."""
    def read(command):
        try:
            return run(command).strip().lower()
        except (OSError, subprocess.SubprocessError):
            return ""

    if platform == "win32":
        value = read(["reg", "query",
                      r"HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                      "/v", "AppsUseLightTheme"])
        if not value:
            return None
        return "dark" if "0x0" in value else "light"
    if platform == "darwin":
        # The key is absent in light mode, so empty output is an answer and only errors are not.
        try:
            return "dark" if "dark" in run(
                ["defaults", "read", "-g", "AppleInterfaceStyle"]).lower() else "light"
        except (OSError, subprocess.SubprocessError):
            return None
    schema = ["gsettings", "get", "org.gnome.desktop.interface"]
    scheme = read([*schema, "color-scheme"])
    if "prefer-dark" in scheme:
        return "dark"
    if "prefer-light" in scheme:
        return "light"
    # Older desktops only switch the GTK theme name.
    gtk = read([*schema, "gtk-theme"])
    if "dark" in gtk:
        return "dark"
    return "light" if scheme or gtk else None


class Settings:
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.theme = "system"
        self.zoom = ZOOMS[0]
        self.timeout = DEFAULT_TIMEOUT
        if not self.path:
            return
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(stored, dict):
            if stored.get("theme") in THEMES:
                self.theme = stored["theme"]
            if stored.get("zoom") in ZOOMS:
                self.zoom = stored["zoom"]
            if stored.get("timeout") in TIMEOUTS:
                self.timeout = stored["timeout"]

    def save(self, theme, zoom):
        self.theme, self.zoom = theme, zoom
        self._write()

    def save_timeout(self, timeout):
        self.timeout = timeout
        self._write()

    def _write(self):
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            stored = {"theme": self.theme, "zoom": self.zoom, "timeout": self.timeout}
            self.path.write_text(json.dumps(stored), encoding="utf-8")
