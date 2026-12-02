import base64
import configparser
import importlib.util
import json
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

from netaide import __version__, app, privileged, system_ops, theme

ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging"
PACKAGE = ROOT / "src" / "netaide"


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FrozenHelperTest(unittest.TestCase):
    def argv(self, frozen):
        calls = []
        ops = system_ops.System(
            "/h", "linux", lambda argv: calls.append(argv) or (0, ""))
        with mock.patch.object(sys, "frozen", frozen, create=True):
            ops.flush()
        return calls[0]

    def test_source_run_passes_code_to_python(self):
        argv = self.argv(False)
        self.assertEqual(argv[:3], [sys.executable, "-I", "-c"])
        self.assertEqual(argv[-1], "flush")

    def test_packaged_app_relaunches_itself_as_helper(self):
        self.assertEqual(self.argv(True), [sys.executable, "--helper", "flush"])

    def test_helper_flag_runs_helper_without_opening_a_window(self):
        with mock.patch.object(privileged, "main", return_value=7) as helper, \
                mock.patch.object(app.tk, "Tk") as window:
            with self.assertRaises(SystemExit) as stopped:
                app.main(["--helper", "flush"])
        self.assertEqual(stopped.exception.code, 7)
        helper.assert_called_once_with(["flush"])
        window.assert_not_called()


class DependencyTest(unittest.TestCase):
    def test_linux_package_takes_the_place_of_the_former_one(self):
        control = load(PACKAGING / "build_deb.py").CONTROL
        for line in ("Replaces: hosts-manager", "Conflicts: hosts-manager"):
            self.assertIn(line, control)

    def test_linux_package_installs_the_one_library_the_app_needs(self):
        control = load(PACKAGING / "build_deb.py").CONTROL
        self.assertIn("python3-psutil (>= 5.9)", control)

    def test_frozen_builds_ship_the_library_licence(self):
        script = (PACKAGING / "build_frozen.py").read_text(encoding="utf-8")
        for library in ("psutil", "cryptography"):
            self.assertIn(f'"{library}"', script)
        self.assertIn('"--copy-metadata", library', script)


class WindowIconTest(unittest.TestCase):
    def test_source_run_sets_the_bundled_icon(self):
        root = mock.Mock()
        with mock.patch.object(theme.tk, "PhotoImage") as image:
            app.set_window_icon(root, "linux")
        loaded = [base64.b64decode(call.kwargs["data"]) for call in image.call_args_list]
        self.assertEqual(
            loaded, [(PACKAGE / f"icon-{size}.png").read_bytes() for size in (128, 64)])
        root.iconphoto.assert_called_once()

    def test_bundled_icons_match_the_installer_icons(self):
        for size in (64, 128):
            self.assertEqual(
                (PACKAGE / f"icon-{size}.png").read_bytes(),
                (PACKAGING / "icons" / f"netaide-{size}.png").read_bytes())

    def test_macos_keeps_the_bundle_icon(self):
        root = mock.Mock()
        app.set_window_icon(root, "darwin")
        root.iconphoto.assert_not_called()


class LoadImageTest(unittest.TestCase):
    def test_tk_is_never_asked_to_read_a_file(self):
        # Windows runners now and then fail, without a message, when Tk opens an image itself.
        for source in PACKAGE.glob("*.py"):
            self.assertNotIn("file=str(", source.read_text(encoding="utf-8"), source.name)

    def test_a_failure_names_the_image_and_keeps_what_tk_recorded(self):
        master = mock.Mock()
        master.tk.eval.return_value = "while creating the image"
        with mock.patch.object(theme.tk, "PhotoImage", side_effect=theme.tk.TclError("")), \
                self.assertRaisesRegex(
                    theme.tk.TclError, "icon-64.png.*while creating the image"):
            theme.load_image(master, PACKAGE / "icon-64.png")


class IconTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.out = Path(folder.name)
        load(PACKAGING / "make_icons.py").build(cls.out)

    def test_every_size_comes_from_the_drawn_logo(self):
        for size in (16, 32, 48, 64, 128, 256, 512):
            self.assertEqual(
                (self.out / f"netaide-{size}.png").read_bytes(),
                (PACKAGING / "icons" / f"netaide-{size}.png").read_bytes())

    def test_png_sizes(self):
        for size in (16, 32, 48, 64, 128, 256, 512):
            data = (self.out / f"netaide-{size}.png").read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", data[16:24]), (size, size))

    def test_windows_icon_lists_every_image(self):
        data = (self.out / "netaide.ico").read_bytes()
        reserved, kind, count = struct.unpack("<HHH", data[:6])
        self.assertEqual((reserved, kind, count), (0, 1, 4))
        length, offset = struct.unpack("<II", data[14:22])
        self.assertEqual(data[offset:offset + 4], b"\x89PNG")
        self.assertGreater(length, 0)

    def test_mac_icon_length_matches(self):
        data = (self.out / "netaide.icns").read_bytes()
        self.assertEqual(data[:4], b"icns")
        self.assertEqual(struct.unpack(">I", data[4:8])[0], len(data))


@unittest.skipUnless(shutil.which("dpkg-deb"), "needs dpkg-deb")
class DebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.package = load(PACKAGING / "build_deb.py").build(cls.folder / "dist")
        cls.tree = cls.folder / "tree"
        subprocess.run(["dpkg-deb", "-x", cls.package, cls.tree], check=True)

    def field(self, name):
        return subprocess.run(
            ["dpkg-deb", "-f", self.package, name], capture_output=True, text=True,
            check=True).stdout.strip()

    def test_metadata(self):
        self.assertEqual(self.package.name, f"netaide_{__version__}_all.deb")
        self.assertEqual(self.field("Version"), __version__)
        for needed in ("python3", "python3-tk", "pkexec"):
            self.assertIn(needed, self.field("Depends"))
        self.assertIn("Md Rasel Khan", self.field("Maintainer"))

    def test_menu_entry_makes_the_app_searchable(self):
        entry = configparser.ConfigParser(interpolation=None)
        entry.read(self.tree / "usr/share/applications/netaide.desktop")
        values = entry["Desktop Entry"]
        self.assertEqual(values["name"], "NetAide")
        self.assertEqual(values["exec"], "netaide")
        self.assertEqual(values["icon"], "netaide")
        self.assertEqual(values["terminal"], "false")
        for word in ("hosts", "dns", "block"):
            self.assertIn(word, values["keywords"].lower())
        self.assertTrue(
            (self.tree / "usr/share/icons/hicolor/256x256/apps/netaide.png").exists())

    def test_launcher_and_every_module_are_installed(self):
        launcher = self.tree / "usr/bin/netaide"
        self.assertEqual(launcher.stat().st_mode & 0o777, 0o755)
        share = self.tree / "usr/share/netaide"
        self.assertTrue((share / "run.py").exists())
        installed = {p.name for p in (share / "netaide").glob("*.py")}
        self.assertEqual(installed, {p.name for p in PACKAGE.glob("*.py")})

    def test_window_icons_are_installed_with_the_package(self):
        package = self.tree / "usr/share/netaide/netaide"
        for size in (64, 128):
            self.assertTrue((package / f"icon-{size}.png").exists())

    def test_menu_icon_offers_uninstall(self):
        entry = configparser.ConfigParser(interpolation=None)
        entry.read(self.tree / "usr/share/applications/netaide.desktop")
        self.assertEqual(entry["Desktop Entry"]["actions"], "uninstall;")
        action = entry["Desktop Action uninstall"]
        self.assertEqual(action["name"], "Uninstall NetAide")
        self.assertEqual(action["exec"], "netaide-uninstall")
        script = self.tree / "usr/bin/netaide-uninstall"
        self.assertEqual(script.stat().st_mode & 0o777, 0o755)

    def uninstall_with(self, pkexec_status):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder, "log")
            for name, body in (
                ("pkexec", f'echo "pkexec $*" >> "{log}"\nexit {pkexec_status}'),
                ("notify-send", f'echo "notify $*" >> "{log}"'),
            ):
                fake = Path(folder, name)
                fake.write_text(f"#!/bin/sh\n{body}\n")
                fake.chmod(0o755)
            result = subprocess.run(
                ["/bin/sh", self.tree / "usr/bin/netaide-uninstall"],
                env={"PATH": folder}, capture_output=True)
            return result.returncode, log.read_text().splitlines()

    def test_uninstall_removes_only_this_package_and_says_so(self):
        status, lines = self.uninstall_with(0)
        self.assertEqual(status, 0)
        self.assertEqual(lines[0], "pkexec /usr/bin/apt-get remove -y netaide")
        self.assertIn("was removed", lines[1])
        self.assertIn("kept", lines[1])

    def test_cancelled_uninstall_stays_quiet(self):
        status, lines = self.uninstall_with(126)
        self.assertEqual((status, len(lines)), (0, 1))

    def test_failed_uninstall_explains_what_to_do(self):
        status, lines = self.uninstall_with(100)
        self.assertEqual(status, 100)
        self.assertIn("sudo apt remove netaide", lines[1])

    def policy(self):
        path = self.tree / "usr/share/polkit-1/actions/com.mdraselkhan.netaide.policy"
        self.assertEqual(path.stat().st_mode & 0o777, 0o644)
        return ElementTree.parse(path).getroot()

    def test_password_prompt_names_the_app_for_each_helper(self):
        found = {}
        for action in self.policy().findall("action"):
            note = action.find("annotate")
            self.assertEqual(note.get("key"), "org.freedesktop.policykit.exec.path")
            found[note.text] = action.findtext("message")
            # The same rule as plain pkexec: an administrator password every time.
            self.assertEqual(
                {item.tag: item.text for item in action.find("defaults")},
                dict.fromkeys(("allow_any", "allow_inactive", "allow_active"), "auth_admin"))
        self.assertEqual(found, {
            "/usr/libexec/netaide/netaide-hosts-helper":
                "NetAide needs administrator rights to change the hosts file or flush DNS",
            "/usr/libexec/netaide/netaide-ports-helper":
                "NetAide needs administrator rights to see or stop programs that use ports",
            "/usr/libexec/netaide/netaide-trust-helper":
                "NetAide needs administrator rights to trust or remove its local certificate",
        })
        self.assertEqual(self.policy().findtext("icon_name"), "netaide")

    def run_helper(self, name, *arguments):
        """Run an installed helper, pointed at the unpacked package instead of /usr/share."""
        helper = self.tree / "usr/libexec/netaide" / name
        self.assertEqual(helper.stat().st_mode & 0o777, 0o755)
        text = helper.read_text()
        self.assertTrue(text.startswith("#!/usr/bin/python3 -IB\n"))
        moved = self.folder / name
        moved.write_text(text.replace("/usr/share/netaide", str(self.tree / "usr/share/netaide")))
        return subprocess.run(
            ["/usr/bin/python3", "-IB", moved, *arguments], capture_output=True, text=True)

    def test_installed_hosts_helper_refuses_other_files(self):
        result = self.run_helper(
            "netaide-hosts-helper", "apply", str(self.folder / "x"), "y", "a", "b")
        self.assertEqual(result.returncode, privileged.FORBIDDEN, result.stderr)

    @unittest.skipUnless(
        subprocess.run(["/usr/bin/python3", "-I", "-c", "import psutil"],
                       capture_output=True).returncode == 0
        if Path("/usr/bin/python3").exists() else False, "needs the system psutil")
    def test_installed_ports_helper_answers(self):
        result = self.run_helper("netaide-ports-helper", "list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("listeners", json.loads(result.stdout))

    def test_installed_copy_starts(self):
        result = subprocess.run(
            [sys.executable, "-s", "-B", self.tree / "usr/share/netaide/run.py",
             "--version"], capture_output=True, text=True, cwd=self.folder)
        self.assertEqual(result.stdout.strip(), f"NetAide {__version__}")


def fake_program(machine):
    head = bytearray(64)
    head[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<H", head, 18, machine)
    return bytes(head) + b"program"


@unittest.skipUnless(shutil.which("dpkg-deb"), "needs dpkg-deb")
class DebWithProxyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.module = load(PACKAGING / "build_deb.py")
        cls.caddy = cls.folder / "caddy"
        cls.caddy.write_bytes(fake_program(183))
        (cls.folder / "caddy-LICENSE.txt").write_text("Apache licence text")
        cls.package = cls.module.build(cls.folder / "dist", "arm64", cls.caddy)
        cls.tree = cls.folder / "tree"
        subprocess.run(["dpkg-deb", "-x", cls.package, cls.tree], check=True)
        cls.control = cls.folder / "control"
        subprocess.run(["dpkg-deb", "-e", cls.package, cls.control], check=True)

    def field(self, name):
        return subprocess.run(
            ["dpkg-deb", "-f", self.package, name], capture_output=True, text=True,
            check=True).stdout.strip()

    def test_package_is_for_one_processor(self):
        self.assertEqual(self.package.name, f"netaide_{__version__}_arm64.deb")
        self.assertEqual(self.field("Architecture"), "arm64")

    def test_the_program_is_installed_where_the_app_looks(self):
        program = self.tree / "usr/libexec/netaide/caddy"
        self.assertEqual(program.read_bytes(), self.caddy.read_bytes())
        self.assertEqual(program.stat().st_mode & 0o777, 0o755)
        self.assertEqual(system_ops.PROXY_PROGRAM, Path("/usr/libexec/netaide/caddy"))

    def test_the_removal_script_is_valid_and_runs_from_the_package(self):
        script = self.control / "postrm"
        self.assertEqual(script.stat().st_mode & 0o777, 0o755)
        self.assertEqual(subprocess.run(["sh", "-n", script]).returncode, 0)

    def run_postrm(self, action, anchors_exist=True):
        anchors = self.folder / f"anchors-{action}"
        anchors.mkdir(exist_ok=True)
        ours = anchors / "netaide-local-ca-0123456789abcdef.crt"
        theirs = anchors / "company.crt"
        ours.write_text("root")
        theirs.write_text("keep")
        bin_folder = self.folder / f"bin-{action}"
        bin_folder.mkdir(exist_ok=True)
        log = self.folder / f"log-{action}"
        tool = bin_folder / "update-ca-certificates"
        tool.write_text(f'#!/bin/sh\necho "$@" >> {log}\n')
        tool.chmod(0o755)
        text = (self.control / "postrm").read_text().replace(
            "/usr/local/share/ca-certificates", str(anchors))
        script = self.folder / f"postrm-{action}"
        script.write_text(text)
        result = subprocess.run(
            ["sh", script, action], capture_output=True, text=True,
            env={"PATH": f"{bin_folder}:/usr/bin:/bin"})
        return result, ours, theirs, log

    def test_remove_and_purge_delete_only_our_root_and_rebuild_the_list(self):
        for action in ("remove", "purge"):
            with self.subTest(action):
                result, ours, theirs, log = self.run_postrm(action)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(ours.exists())
                self.assertTrue(theirs.exists())
                self.assertEqual(log.read_text().strip(), "--fresh")

    def test_an_upgrade_keeps_the_trust(self):
        result, ours, _theirs, log = self.run_postrm("upgrade")
        self.assertEqual(result.returncode, 0)
        self.assertTrue(ours.exists())
        self.assertFalse(log.exists())

    def test_the_program_ships_with_its_licence(self):
        licence = self.tree / "usr/share/doc/netaide/caddy-LICENSE.txt"
        self.assertEqual(licence.read_text(), "Apache licence text")
        self.assertEqual(licence.stat().st_mode & 0o777, 0o644)

    def test_the_proxy_may_use_the_web_ports_after_every_install(self):
        script = self.control / "postinst"
        self.assertEqual(script.stat().st_mode & 0o777, 0o755)
        text = script.read_text()
        self.assertIn("setcap cap_net_bind_service=+ep /usr/libexec/netaide/caddy", text)
        self.assertIn('"$1" = configure', text)
        self.assertEqual(subprocess.run(["sh", "-n", script]).returncode, 0)

    def test_a_failed_setcap_does_not_stop_the_install(self):
        bin_folder = self.folder / "bin"
        bin_folder.mkdir()
        setcap = bin_folder / "setcap"
        setcap.write_text("#!/bin/sh\nexit 1\n")
        setcap.chmod(0o755)
        text = (self.control / "postinst").read_text().replace(
            "/usr/libexec/netaide/caddy", str(self.caddy))
        script = self.folder / "postinst-copy"
        script.write_text(text)
        result = subprocess.run(
            ["sh", script, "configure"], capture_output=True, text=True,
            env={"PATH": f"{bin_folder}:/usr/bin:/bin"})
        self.assertEqual(result.returncode, 0)
        self.assertIn("ports 80 and 443", result.stderr)

    def test_the_libraries_for_routes_are_suggested_not_required(self):
        self.assertIn("python3-cryptography (>= 41)", self.field("Recommends"))
        self.assertIn("libnss3-tools", self.field("Recommends"))
        self.assertNotIn("cryptography", self.field("Depends"))
        self.assertIn("libcap2-bin", self.field("Depends"))

    def test_the_trust_helper_is_installed_and_runs_the_trust_module(self):
        helper = self.tree / "usr/libexec/netaide/netaide-trust-helper"
        self.assertEqual(helper.stat().st_mode & 0o777, 0o755)
        self.assertIn("from netaide import trust", helper.read_text())

    def test_a_program_for_another_processor_is_refused(self):
        wrong = self.folder / "wrong"
        wrong.write_bytes(fake_program(62))
        with self.assertRaises(ValueError):
            self.module.build(self.folder / "other", "arm64", wrong)

    def test_a_program_that_is_not_for_linux_is_refused(self):
        wrong = self.folder / "mac"
        wrong.write_bytes(b"\xcf\xfa\xed\xfe" + bytes(60))
        with self.assertRaises(ValueError):
            self.module.build(self.folder / "other", "arm64", wrong)

    def test_the_processor_and_the_program_go_together(self):
        with self.assertRaises(ValueError):
            self.module.build(self.folder / "other", "arm64")
        with self.assertRaises(ValueError):
            self.module.build(self.folder / "other", None, self.caddy)


class LinuxWorkflowTest(unittest.TestCase):
    def test_each_processor_builds_and_installs_on_its_own_runner(self):
        text = (ROOT / ".github/workflows/installers.yml").read_text(encoding="utf-8")
        linux = text[text.index("  linux:"):text.index("  windows:")]
        for needed in ("ubuntu-latest", "ubuntu-24.04-arm", "arch: amd64", "arch: arm64",
                       "build_deb.py --arch ${{ matrix.arch }}", "apt-get install -y",
                       "caddy version", "getcap"):
            self.assertIn(needed, linux)


class ModuleEntryTest(unittest.TestCase):
    def test_package_runs_as_a_module(self):
        result = subprocess.run(
            [sys.executable, "-m", "netaide", "--version"],
            capture_output=True, text=True)
        self.assertEqual(result.stdout.strip(), f"NetAide {__version__}")


class MacInstallerTest(unittest.TestCase):
    def test_builds_a_package_that_installs_owned_by_the_system(self):
        builder = load(PACKAGING / "build_frozen.py")
        commands = []

        def record(*command):
            command = [str(part) for part in command]
            commands.append(command)
            if "--analyze" in command:
                Path(command[-1]).write_bytes(
                    plistlib.dumps([{"BundleIsRelocatable": True}]))

        with tempfile.TemporaryDirectory() as folder:
            dist, work = Path(folder, "dist"), Path(folder, "build")
            (dist / "NetAide.app").mkdir(parents=True)
            made = Path(folder, "made")
            made.mkdir()
            (made / "caddy").write_bytes(b"program")
            (made / "caddy-LICENSE.txt").write_text("licence")
            with mock.patch.multiple(builder, run=record, DIST=dist, WORK=work,
                                     freeze=lambda *a: None,
                                     fetch_caddy=lambda: made / "caddy"), \
                    mock.patch.object(builder.subprocess, "check_output", return_value="arm64\n"):
                builder.macos(Path(folder))
            plist = plistlib.loads((work / "component.plist").read_bytes())
            contents = dist / "NetAide.app" / "Contents"
            self.assertEqual((contents / "MacOS/caddy").read_bytes(), b"program")
            self.assertEqual((contents / "Resources/caddy-LICENSE.txt").read_text(), "licence")
        program = str(contents / "MacOS/caddy")
        signing = [command for command in commands if command[0] == "codesign"]
        self.assertEqual([command[-1] for command in signing],
                         [program, str(dist / "NetAide.app")])
        self.assertLess(commands.index(signing[-1]),
                        next(n for n, command in enumerate(commands) if command[0] == "pkgbuild"))
        build = commands[-1]
        self.assertEqual(build[0], "pkgbuild")
        self.assertEqual(build[build.index("--install-location") + 1], "/Applications")
        self.assertEqual(build[build.index("--ownership") + 1], "recommended")
        self.assertTrue(build[-1].endswith(f"NetAide-{__version__}-arm64.pkg"))
        self.assertFalse(plist[0]["BundleIsRelocatable"])

    def test_workflow_uploads_the_package(self):
        workflow = (ROOT / ".github/workflows/installers.yml").read_text(encoding="utf-8")
        self.assertIn("dist/*.pkg", workflow)
        self.assertNotIn("dmg", workflow)


class WindowsInstallerTest(unittest.TestCase):
    def test_script_adds_start_menu_entry_and_uninstaller(self):
        script = (PACKAGING / "windows.iss").read_text(encoding="utf-8")
        self.assertIn(r"{autoprograms}\NetAide", script)
        self.assertIn("UninstallDisplayIcon", script)
        self.assertIn("{#AppVersion}", script)

    def test_uninstall_takes_the_root_out_of_the_windows_store(self):
        script = (PACKAGING / "windows.iss").read_text(encoding="utf-8")
        self.assertIn("[UninstallRun]", script)
        self.assertIn('-delstore Root ""NetAide Local CA""', script)

    def test_script_refuses_32_bit_windows_and_takes_the_whole_folder(self):
        script = (PACKAGING / "windows.iss").read_text(encoding="utf-8")
        self.assertIn("ArchitecturesAllowed=x64compatible", script)
        self.assertIn(r'Source: "..\dist\NetAide\*"', script)
        self.assertIn("recursesubdirs", script)

    def test_the_program_and_its_licence_are_copied_into_the_folder_the_app_looks_in(self):
        builder = load(PACKAGING / "build_frozen.py")
        with tempfile.TemporaryDirectory() as folder:
            made = Path(folder, "made")
            made.mkdir()
            (made / "caddy.exe").write_bytes(b"program")
            (made / "caddy-LICENSE.txt").write_text("licence")
            app = Path(folder, "dist", "NetAide")
            found = builder.bundle_caddy(made / "caddy.exe", app, app)
            self.assertEqual(found, app / "caddy.exe")
            self.assertEqual((app / "caddy-LICENSE.txt").read_text(), "licence")
            from netaide import routes_controller
            self.assertIn(app / "caddy.exe", routes_controller.caddy_candidates(
                "win32", frozen=True, executable=app / "NetAide.exe"))

    def test_workflow_installs_each_installer_and_runs_its_program(self):
        text = (ROOT / ".github/workflows/installers.yml").read_text(encoding="utf-8")
        for needed in ("caddy.exe\" version", "caddy-LICENSE.txt", "/VERYSILENT",
                       "installer -pkg", "MacOS/caddy version", "codesign --verify"):
            self.assertIn(needed, text)


if __name__ == "__main__":
    unittest.main()
