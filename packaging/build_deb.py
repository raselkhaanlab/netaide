"""Build the Debian/Ubuntu package. Needs only dpkg-deb and Python."""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PACKAGING = Path(__file__).resolve().parent
ROOT = PACKAGING.parent
NAME = "netaide"

PACKAGE = ROOT / "src" / "netaide"

sys.path[:0] = [str(PACKAGE.parent), str(PACKAGING)]
import make_icons  # noqa: E402

from netaide import __version__ as VERSION  # noqa: E402
from netaide.system_ops import (  # noqa: E402
    HELPER_FOLDER,
    HOSTS_HELPER,
    HOSTS_PROMPT,
    INSTALLED_APP,
    PORTS_HELPER,
    PORTS_PROMPT,
)

CONTROL = f"""Package: {NAME}
Version: {VERSION}
Section: admin
Priority: optional
Architecture: all
Replaces: hosts-manager
Conflicts: hosts-manager
Depends: python3 (>= 3.10), python3-tk, python3-psutil (>= 5.9), pkexec | policykit-1
Maintainer: Md Rasel Khan <mdraselkhanparla@gmail.com>
Description: Manage and troubleshoot local networking
 Add, edit, block and search hosts, switch profiles of entries, check where
 a domain points, test server connections, flush the DNS cache, and see which
 program holds a port and stop it.
"""

DESKTOP = """[Desktop Entry]
Type=Application
Name=NetAide
GenericName=Hosts File Editor
Comment=Manage hosts, DNS, connections and ports
Exec=netaide
Icon=netaide
Terminal=false
Categories=System;
Keywords=hosts;dns;flush;block;ip;domain;network;profile;port;ssl;certificate;process;kill;
StartupWMClass=Netaide
Actions=uninstall;

[Desktop Action uninstall]
Name=Uninstall NetAide
Exec=netaide-uninstall
"""

LAUNCHER = """#!/bin/sh
exec /usr/bin/python3 -s -B /usr/share/netaide/run.py "$@"
"""

UNINSTALLER = """#!/bin/sh
pkexec /usr/bin/apt-get remove -y netaide
status=$?
case $status in
    0) message="NetAide was removed. Your history and settings were kept." ;;
    126) exit 0 ;;
    *) message="NetAide could not be removed. Run: sudo apt remove netaide" ;;
esac
if command -v notify-send >/dev/null; then
    notify-send "NetAide" "$message"
fi
exit $status
"""


# -I keeps the caller's environment and folders out; -B writes no cache files as root.
HELPER = """#!/usr/bin/python3 -IB
import sys

sys.path.insert(0, "{app}")

from netaide import {module}

sys.exit({module}.main(sys.argv[1:]))
"""

HELPERS = (
    (HOSTS_HELPER, "privileged", "hosts", "Change the hosts file and flush DNS", HOSTS_PROMPT),
    (PORTS_HELPER, "ports", "ports", "See or stop programs that use ports", PORTS_PROMPT),
)

ACTION = """  <action id="com.mdraselkhan.netaide.{key}">
    <description>{description}</description>
    <message>{message}</message>
    <defaults>
      <allow_any>auth_admin</allow_any>
      <allow_inactive>auth_admin</allow_inactive>
      <allow_active>auth_admin</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.exec.path">{path}</annotate>
  </action>
"""

POLICY = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/PolicyKit/1/policyconfig.dtd">
<policyconfig>
  <vendor>Md Rasel Khan</vendor>
  <vendor_url>https://github.com/raselkhaanlab/netaide</vendor_url>
  <icon_name>netaide</icon_name>
{actions}</policyconfig>
"""


def policy():
    return POLICY.format(actions="".join(
        ACTION.format(key=key, description=description, message=message,
                      path=(HELPER_FOLDER / name).as_posix())
        for name, _module, key, description, message in HELPERS))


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
        for name, module, *_prompt in HELPERS:
            script = HELPER.format(app=INSTALLED_APP.as_posix(), module=module)
            _write(tree / HELPER_FOLDER.relative_to("/") / name, script, 0o755)
        _write(share / "polkit-1/actions/com.mdraselkhan.netaide.policy", policy())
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
