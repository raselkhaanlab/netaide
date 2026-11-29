"""Build the Windows or macOS app with PyInstaller, then wrap it in an installer.

Run this on the system being built for: PyInstaller cannot cross-compile.
"""
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

PACKAGING = Path(__file__).resolve().parent
ROOT = PACKAGING.parent
DIST = ROOT / "dist"
WORK = ROOT / "build"

SOURCES = ROOT / "src"

sys.path[:0] = [str(SOURCES), str(PACKAGING)]
import make_icons  # noqa: E402

from hosts_manager import __version__ as VERSION  # noqa: E402


def run(*command):
    subprocess.run([str(part) for part in command], check=True)


def freeze(name, icon, *extra):
    scratch = WORK / "pyinstaller"
    # The metadata carries the licence that must accompany the bundled library.
    extra += ("--copy-metadata", "psutil")
    for image in sorted((SOURCES / "hosts_manager").glob("*.png")):
        extra += ("--add-data", f"{image}{os.pathsep}hosts_manager")
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
        "--name", name, "--icon", icon, "--paths", SOURCES, "--distpath", DIST,
        "--workpath", scratch, "--specpath", scratch, *extra, PACKAGING / "entry.py")


def inno_setup():
    found = shutil.which("iscc")
    candidates = [found] if found else []
    candidates += [rf"C:\Program Files{suffix}\Inno Setup 6\ISCC.exe"
                   for suffix in (" (x86)", "")]
    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    sys.exit("Inno Setup 6 was not found. Install it from https://jrsoftware.org/isdl.php")


def windows(icons):
    freeze("HostsManager", icons / "hosts-manager.ico")
    run(inno_setup(), f"/DAppVersion={VERSION}", PACKAGING / "windows.iss")


def macos(icons):
    freeze("Hosts Manager", icons / "hosts-manager.icns",
           "--osx-bundle-identifier", "com.mdraselkhan.hostsmanager")
    stage = WORK / "pkg"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    shutil.copytree(DIST / "Hosts Manager.app", stage / "Hosts Manager.app", symlinks=True)
    components = WORK / "component.plist"
    run("pkgbuild", "--analyze", "--root", stage, components)
    settings = plistlib.loads(components.read_bytes())
    for component in settings:
        # Otherwise the installer may update a copy found elsewhere instead of /Applications.
        component["BundleIsRelocatable"] = False
    components.write_bytes(plistlib.dumps(settings))
    machine = subprocess.check_output(["uname", "-m"], text=True).strip()
    # A package installs the app owned by the system, so user programs cannot edit the code
    # that later runs as administrator.
    run("pkgbuild", "--root", stage, "--component-plist", components,
        "--identifier", "com.mdraselkhan.hostsmanager", "--version", VERSION,
        "--install-location", "/Applications", "--ownership", "recommended",
        DIST / f"HostsManager-{VERSION}-{machine}.pkg")


if __name__ == "__main__":
    builders = {"win32": windows, "darwin": macos}
    if sys.platform not in builders:
        sys.exit("Run packaging/build_deb.py on Linux.")
    icon_folder = WORK / "icons"
    make_icons.build(icon_folder)
    builders[sys.platform](icon_folder)
    print(f"Installer written to {DIST}")
