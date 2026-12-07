import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from mint_dynamic_theme import i18n


class TestLanguageResolution(unittest.TestCase):
    def setUp(self):
        i18n._string_cache.clear()
        i18n._resolved_lang = None

    def tearDown(self):
        i18n._string_cache.clear()
        i18n._resolved_lang = None

    def _env(self, **values):
        base = {
            "LC_ALL": "",
            "LC_MESSAGES": "",
            "LANG": "",
            "LANGUAGE": "",
            "MDT_LANG": "",
        }
        base.update(values)
        return patch.dict(os.environ, base, clear=False)

    def test_system_locale_is_used_when_nothing_is_saved(self):
        with self._env(LANG="es_AR.UTF-8"), patch.object(
            i18n, "_saved_language", return_value=""
        ):
            self.assertEqual(i18n.system_language(), "es_AR")
            self.assertEqual(i18n.current_lang(), "es_AR")
            self.assertEqual(i18n.catalog_language(), "es")
            self.assertEqual(i18n._("About"), "Acerca de")

    def test_saved_language_wins_over_system_locale(self):
        with self._env(LANG="es_AR.UTF-8"), patch.object(
            i18n, "_saved_language", return_value="en"
        ):
            self.assertEqual(i18n.current_lang(), "en")

    def test_mdt_lang_wins_over_saved_language(self):
        with self._env(LANG="en_US.UTF-8", MDT_LANG="es"), patch.object(
            i18n, "_saved_language", return_value="en"
        ):
            self.assertEqual(i18n.current_lang(), "es")

    def test_catalog_language_falls_back_to_base_locale(self):
        self.assertEqual(i18n.catalog_language("es_AR"), "es")
        self.assertEqual(i18n.catalog_language("fr_CA"), "en")


if __name__ == "__main__":
    unittest.main()
