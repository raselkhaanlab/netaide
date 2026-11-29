"""Build the Debian/Ubuntu package. Needs only dpkg-deb and Python."""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PACKAGING = Path(__file__).resolve().parent
ROOT = PACKAGING.parent
NAME = "hosts-manager"

PACKAGE = ROOT / "src" / "hosts_manager"

sys.path[:0] = [str(PACKAGE.parent), str(PACKAGING)]
import make_icons  # noqa: E402

from hosts_manager import __version__ as VERSION  # noqa: E402

CONTROL = f"""Package: {NAME}
Version: {VERSION}
Section: admin
Priority: optional
Architecture: all
Depends: python3 (>= 3.10), python3-tk, python3-psutil (>= 5.9), pkexec | policykit-1
Maintainer: Md Rasel Khan <mdraselkhanparla@gmail.com>
Description: Manage the hosts file, test connections and free busy ports
 Add, edit, block and search hosts, switch profiles of entries, check where
 a domain points, test server connections, flush the DNS cache, and see which
 program holds a port and stop it.
"""

DESKTOP = """[Desktop Entry]
Type=Application
Name=Hosts Manager
GenericName=Hosts File Editor
Comment=Edit the hosts file, test connections and see which program uses a port
Exec=hosts-manager
Icon=hosts-manager
Terminal=false
Categories=System;
Keywords=hosts;dns;flush;block;ip;domain;network;profile;port;ssl;certificate;process;kill;
StartupWMClass=Hostsmanager
Actions=uninstall;

[Desktop Action uninstall]
Name=Uninstall Hosts Manager
Exec=hosts-manager-uninstall
"""

LAUNCHER = """#!/bin/sh
exec /usr/bin/python3 -s -B /usr/share/hosts-manager/run.py "$@"
"""

UNINSTALLER = """#!/bin/sh
pkexec /usr/bin/apt-get remove -y hosts-manager
status=$?
case $status in
    0) message="Hosts Manager was removed. Your history and settings were kept." ;;
    126) exit 0 ;;
    *) message="Hosts Manager could not be removed. Run: sudo apt remove hosts-manager" ;;
esac
if command -v notify-send >/dev/null; then
    notify-send "Hosts Manager" "$message"
fi
exit $status
"""


def _write(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    path.chmod(mode)


def build(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        tree = Path(folder, "package")
        share = tree / "usr/share"
        _write(tree / "DEBIAN/control", CONTROL)
        _write(tree / "usr/bin" / NAME, LAUNCHER, 0o755)
        _write(tree / "usr/bin" / f"{NAME}-uninstall", UNINSTALLER, 0o755)
        _write(share / NAME / "run.py", (PACKAGING / "entry.py").read_bytes())
        for module in sorted([*PACKAGE.glob("*.py"), *PACKAGE.glob("*.png")]):
            _write(share / NAME / PACKAGE.name / module.name, module.read_bytes())
        _write(share / "applications" / f"{NAME}.desktop", DESKTOP)
        icons = Path(folder, "icons")
        make_icons.build(icons)
        for size in make_icons.PNG_SIZES:
            _write(share / f"icons/hicolor/{size}x{size}/apps/{NAME}.png",
                   (icons / f"{NAME}-{size}.png").read_bytes())
        for directory in [tree, *tree.rglob("*")]:
            if directory.is_dir():
                directory.chmod(0o755)
        package = out / f"{NAME}_{VERSION}_all.deb"
        subprocess.run(
            [shutil.which("dpkg-deb"), "--root-owner-group", "--build", tree, package],
            check=True, stdout=subprocess.DEVNULL)
    return package


if __name__ == "__main__":
    print(build(sys.argv[1] if len(sys.argv) > 1 else ROOT / "dist"))
