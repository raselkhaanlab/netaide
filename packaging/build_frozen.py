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
import caddy_fetch  # noqa: E402
import make_icons  # noqa: E402

from netaide import __version__ as VERSION  # noqa: E402


def run(*command):
    subprocess.run([str(part) for part in command], check=True)


def freeze(name, icon, *extra):
    scratch = WORK / "pyinstaller"
    # The metadata carries the licence that must accompany each bundled library.
    for library in ("psutil", "cryptography"):
        extra += ("--copy-metadata", library)
    for image in sorted((SOURCES / "netaide").glob("*.png")):
        extra += ("--add-data", f"{image}{os.pathsep}netaide")
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
        "--name", name, "--icon", icon, "--paths", SOURCES, "--distpath", DIST,
        "--workpath", scratch, "--specpath", scratch, *extra, PACKAGING / "entry.py")


def fetch_caddy():
    """The checked Caddy for this system and processor; its licence is saved beside it."""
    name = caddy_fetch.host_platform()
    return caddy_fetch.fetch(name, WORK / "caddy" / name)


def bundle_caddy(program, folder, licence_folder):
    """Copy the program and its licence in; return where the program now is."""
    folder, licence_folder = Path(folder), Path(licence_folder)
    folder.mkdir(parents=True, exist_ok=True)
    licence_folder.mkdir(parents=True, exist_ok=True)
    shutil.copy2(program, folder / program.name)
    shutil.copy2(program.with_name(caddy_fetch.LICENCE_NAME),
                 licence_folder / caddy_fetch.LICENCE_NAME)
    return folder / program.name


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
    freeze("NetAide", icons / "netaide.ico")
    app = DIST / "NetAide"
    bundle_caddy(fetch_caddy(), app, app)
    run(inno_setup(), f"/DAppVersion={VERSION}", PACKAGING / "windows.iss")


def macos(icons):
    freeze("NetAide", icons / "netaide.icns",
           "--osx-bundle-identifier", "com.mdraselkhan.netaide")
    bundle = DIST / "NetAide.app"
    program = bundle_caddy(
        fetch_caddy(), bundle / "Contents" / "MacOS", bundle / "Contents" / "Resources")
    # Adding files breaks the signature PyInstaller made; a program of its own is signed first.
    run("codesign", "--force", "--sign", "-", program)
    run("codesign", "--force", "--sign", "-", bundle)
    stage = WORK / "pkg"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    shutil.copytree(DIST / "NetAide.app", stage / "NetAide.app", symlinks=True)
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
        "--identifier", "com.mdraselkhan.netaide", "--version", VERSION,
        "--install-location", "/Applications", "--ownership", "recommended",
        DIST / f"NetAide-{VERSION}-{machine}.pkg")


if __name__ == "__main__":
    builders = {"win32": windows, "darwin": macos}
    if sys.platform not in builders:
        sys.exit("Run packaging/build_deb.py on Linux.")
    icon_folder = WORK / "icons"
    make_icons.build(icon_folder)
    builders[sys.platform](icon_folder)
    print(f"Installer written to {DIST}")
