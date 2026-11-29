import tempfile
import unittest
from pathlib import Path

from hosts_manager import settings


class SettingsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, "sub", "settings.json")

    def test_follows_the_system_by_default(self):
        store = settings.Settings(self.path)
        self.assertEqual((store.theme, store.zoom), ("system", 100))

    def test_lookup_timeout_defaults_persists_and_rejects_unknown_values(self):
        self.assertEqual(settings.Settings(self.path).timeout, 5)
        store = settings.Settings(self.path)
        store.save("dark", 115)
        store.save_timeout(30)
        again = settings.Settings(self.path)
        self.assertEqual((again.theme, again.zoom, again.timeout), ("dark", 115, 30))
        again.save("light", 100)
        self.assertEqual(settings.Settings(self.path).timeout, 30)
        self.path.write_text('{"timeout": 999999}', encoding="utf-8")
        self.assertEqual(settings.Settings(self.path).timeout, 5)

    def test_saved_choice_survives_restart(self):
        for choice in ("contrast", "system"):
            settings.Settings(self.path).save(choice, 130)
            again = settings.Settings(self.path)
            self.assertEqual((again.theme, again.zoom), (choice, 130))

    def test_ignores_damaged_or_unknown_values(self):
        self.path.parent.mkdir()
        for content in ("nonsense", "[1]", '{"theme": "pink", "zoom": 999}'):
            with self.subTest(content=content):
                self.path.write_text(content, encoding="utf-8")
                store = settings.Settings(self.path)
                self.assertEqual((store.theme, store.zoom), ("system", 100))

    def desktop(self, scheme, gtk="'Yaru'"):
        def run(command):
            return scheme if command[-1] == "color-scheme" else gtk

        return settings.system_theme("linux", run)

    def test_linux_detection(self):
        self.assertEqual(self.desktop("'prefer-dark'\n"), "dark")
        self.assertEqual(self.desktop("'prefer-light'\n", "'Yaru-dark'"), "light")
        self.assertEqual(self.desktop("'default'\n"), "light")
        self.assertEqual(self.desktop("'default'\n", "'Yaru-dark'\n"), "dark")
        self.assertEqual(self.desktop("", "'Breeze-Dark'\n"), "dark")

    def test_other_platforms(self):
        def output(text):
            return lambda command: text

        self.assertEqual(settings.system_theme("darwin", output("Dark\n")), "dark")
        self.assertEqual(settings.system_theme("darwin", output("")), "light")
        self.assertEqual(
            settings.system_theme("win32", output("AppsUseLightTheme REG_DWORD 0x0")), "dark")
        self.assertEqual(
            settings.system_theme("win32", output("AppsUseLightTheme REG_DWORD 0x1")), "light")

    def test_unknown_when_detection_fails(self):
        def missing(command):
            raise OSError("no tool")

        for platform in ("linux", "darwin", "win32"):
            with self.subTest(platform=platform):
                self.assertIsNone(settings.system_theme(platform, missing))
        self.assertIsNone(self.desktop("", ""))


if __name__ == "__main__":
    unittest.main()
