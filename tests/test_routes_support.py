import io
import subprocess
import sys
import tkinter as tk
import unittest
from contextlib import redirect_stderr
from unittest import mock

import cryptography

from netaide import app, routes_support

MISSING = {"cryptography": None}


class ProblemTest(unittest.TestCase):
    def test_a_working_install_has_no_problem(self):
        self.assertEqual(routes_support.problem(), "")

    def test_a_missing_package_is_named_with_the_way_to_install_it(self):
        with mock.patch.dict(sys.modules, MISSING):
            text = routes_support.problem()
        self.assertIn("needs the Python package cryptography", text)
        self.assertIn("apt install python3-cryptography", text)

    def test_an_old_package_is_named_with_both_versions(self):
        with mock.patch.object(cryptography, "__version__", "40.0.2"):
            text = routes_support.problem()
        self.assertIn("41 or later", text)
        self.assertIn("40.0.2", text)

    def test_the_minimum_version_and_newer_are_fine(self):
        for version in ("41.0.7", "42.0.0", "51.0.0"):
            with self.subTest(version), mock.patch.object(cryptography, "__version__", version):
                self.assertEqual(routes_support.problem(), "")

    def test_an_odd_version_text_is_not_a_reason_to_refuse(self):
        with mock.patch.object(cryptography, "__version__", "dev"):
            self.assertEqual(routes_support.problem(), "")

    def test_without_the_package_there_is_no_controller_and_the_helper_says_why(self):
        with mock.patch.object(routes_support, "problem", return_value="no package"):
            self.assertIsNone(routes_support.make_controller("/nowhere"))
            error = io.StringIO()
            with redirect_stderr(error):
                self.assertEqual(routes_support.run_trust_helper(["install"]), 1)
        self.assertIn("no package", error.getvalue())

    def test_the_helper_flag_is_the_one_the_app_relaunches_itself_with(self):
        from netaide import trust_admin
        self.assertEqual(routes_support.TRUST_FLAG, trust_admin.HELPER_FLAG)


class StartsWithoutTheLibraryTest(unittest.TestCase):
    def run_python(self, code):
        return subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)

    def test_the_whole_program_imports_without_cryptography(self):
        result = self.run_python(
            "import sys\nsys.modules['cryptography'] = None\n"
            "import netaide.app\n"
            "loaded = [m for m in ('netaide.proxy_ca', 'netaide.trust', 'netaide.trust_admin',"
            " 'netaide.routes_controller', 'netaide.routes_panel', 'netaide.proxy_service')"
            " if m in sys.modules]\n"
            "print('LOADED', loaded)\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("LOADED []", result.stdout)


class FakeSystem:
    path = "/fake/hosts"

    def read(self):
        return "127.0.0.1 localhost\n"

    def flush(self):
        pass


class WithoutLibraryPageTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.root.withdraw()
        self.addCleanup(self.destroy)
        patcher = mock.patch.object(routes_support, "problem", return_value="Install it please.")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = app.App(self.root, FakeSystem(), mock.Mock())

    def destroy(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def test_the_tab_is_there_and_explains_what_to_install(self):
        self.assertIsNone(self.app.routes_ctl)
        self.app.tabs["routes"].invoke()
        self.root.update()
        self.assertEqual(self.app.page.get(), "routes")
        self.assertEqual(self.app.routes_panel.tree.cget("text"), "Install it please.")

    def test_nothing_on_the_page_can_break_the_rest(self):
        self.app.page.set("routes")
        self.app.reload_current()
        self.app.set_appearance(zoom=115)
        self.app.set_appearance(theme="dark")
        self.root.update()
        self.app.page.set("hosts")
        self.assertIsNone(self.app.routes_ctl)
        self.app._stop_proxy(mock.Mock(widget=self.root))

    def test_closing_the_window_works_without_a_proxy(self):
        self.app.page.set("routes")
        self.root.update()
        self.root.destroy()
        self.assertIsNone(self.app.routes_ctl)
