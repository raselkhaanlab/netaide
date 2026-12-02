"""Build the Debian/Ubuntu package. Needs only dpkg-deb and Python.

The release package is built per processor and carries the pinned Caddy program, which is fetched
(and checked) from the network. Without a program the package has no proxy and fits any processor.
"""
import argparse
import platform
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
import caddy_fetch  # noqa: E402
import make_icons  # noqa: E402

from netaide import __version__ as VERSION  # noqa: E402
from netaide.executables import HEADER_BYTES, PROCESSORS, binary_kind  # noqa: E402
from netaide.system_ops import (  # noqa: E402
    HELPER_FOLDER,
    HOSTS_HELPER,
    HOSTS_PROMPT,
    INSTALLED_APP,
    PORTS_HELPER,
    PORTS_PROMPT,
    PROXY_PROGRAM,
    TRUST_HELPER,
    TRUST_PROMPT,
)

ARCHITECTURES = ("amd64", "arm64")

CONTROL = f"""Package: {NAME}
Version: {VERSION}
Section: admin
Priority: optional
Architecture: {{architecture}}
Replaces: hosts-manager
Conflicts: hosts-manager
Depends: python3 (>= 3.10), python3-tk, python3-psutil (>= 5.9), pkexec | policykit-1, libcap2-bin
Recommends: python3-cryptography (>= 41), libnss3-tools
Maintainer: Md Rasel Khan <mdraselkhanparla@gmail.com>
Description: Manage and troubleshoot local networking
 Add, edit, block and search hosts, switch profiles of entries, check where
 a domain points, test server connections, flush the DNS cache, and see which
 program holds a port and stop it. Serve local services over HTTPS under .test
 and .localhost names.
"""

POSTINST = f"""#!/bin/sh
set -e
if [ "$1" = configure ] && [ -f {PROXY_PROGRAM.as_posix()} ]; then
    setcap cap_net_bind_service=+ep {PROXY_PROGRAM.as_posix()} || \\
        echo "netaide: the proxy could not be allowed to use ports 80 and 443." >&2
fi
exit 0
"""

POSTRM = """#!/bin/sh
set -e
# The key of this certificate stays in the user's folder, so the system must stop trusting it.
case "$1" in
    remove|purge)
        found=
        for file in /usr/local/share/ca-certificates/netaide-local-ca-*.crt; do
            if [ -e "$file" ]; then
                rm -f "$file"
                found=yes
            fi
        done
        if [ -n "$found" ] && command -v update-ca-certificates >/dev/null 2>&1; then
            update-ca-certificates --fresh >/dev/null 2>&1 || true
        fi
        ;;
esac
exit 0
"""

DESKTOP = """[Desktop Entry]
Type=Application
Name=NetAide
GenericName=Hosts File Editor
Comment=Manage hosts, DNS, connections, ports and local HTTPS names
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
    (TRUST_HELPER, "trust", "trust", "Trust or remove the local certificate", TRUST_PROMPT),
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


def check_caddy(caddy, architecture):
    with open(caddy, "rb") as file:
        found = binary_kind(file.read(HEADER_BYTES))
    if found != ("elf", architecture):
        raise ValueError(f"{caddy} is {found[0]}/{found[1]}, not elf/{architecture}.")


def build(out, architecture=None, caddy=None):
    if bool(caddy) != bool(architecture):
        raise ValueError("The processor and the Caddy program go together.")
    if architecture:
        if architecture not in ARCHITECTURES:
            raise ValueError(f"Unknown processor {architecture}.")
        check_caddy(caddy, architecture)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        tree = Path(folder, "package")
        share = tree / "usr/share"
        _write(tree / "DEBIAN/control", CONTROL.format(architecture=architecture or "all"))
        _write(tree / "DEBIAN/postrm", POSTRM, 0o755)
        if caddy:
            _write(tree / "DEBIAN/postinst", POSTINST, 0o755)
            _write(tree / PROXY_PROGRAM.relative_to("/"), Path(caddy).read_bytes(), 0o755)
            _write(share / "doc" / NAME / caddy_fetch.LICENCE_NAME,
                   Path(caddy).with_name(caddy_fetch.LICENCE_NAME).read_bytes())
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
        package = out / f"{NAME}_{VERSION}_{architecture or 'all'}.deb"
        subprocess.run(
            [shutil.which("dpkg-deb"), "--root-owner-group", "--build", tree, package],
            check=True, stdout=subprocess.DEVNULL)
    return package


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", nargs="?", default=ROOT / "dist")
    parser.add_argument("--arch", choices=ARCHITECTURES,
                        default=PROCESSORS.get(platform.machine().lower()))
    arguments = parser.parse_args(argv)
    if not arguments.arch:
        parser.error(f"Unknown processor {platform.machine()}; pass --arch.")
    try:
        caddy = caddy_fetch.fetch(
            f"linux-{arguments.arch}", ROOT / "build" / "caddy" / f"linux-{arguments.arch}")
    except caddy_fetch.LockError as error:
        sys.exit(str(error))
    print(build(arguments.out, arguments.arch, caddy))


if __name__ == "__main__":
    main()
