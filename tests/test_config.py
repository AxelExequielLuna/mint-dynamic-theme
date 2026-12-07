import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch, mock_open

# Add project root to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'src')))

from mint_dynamic_theme import config as config_module
from mint_dynamic_theme.config import DEFAULT_CONFIG, DynamicConfig, ManualWallpaper

class TestManualWallpaper(unittest.TestCase):
    def setUp(self):
        # Patch open to avoid reading actual files
        self.wall_file_path = "/tmp/test_wallpaper.json"
        
        # We need to patch os.path.exists and open within the module where they are used
        # or mock the file attribute of the instance.
        
        # Better approach: subclass or instance with overridden file path
        # But ManualWallpaper inits with a constant. We can patch the constant or 
        # modify the instance after init, but init calls load().
        
        # Let's patch CONFIG_PATHS in config module before importing? 
        # Too late if already imported.
        
        # We will reset the file path on the instance and clear history
        # But we need to mock file operations to avoid side effects.
        pass

    @patch("mint_dynamic_theme.config.os.path.exists")
    @patch("mint_dynamic_theme.config.open", new_callable=mock_open, read_data='{"walls": []}')
    @patch("mint_dynamic_theme.config.os.makedirs")
    def test_init_load(self, mock_mkdirs, mock_file, mock_exists):
        mock_exists.return_value = True
        mw = ManualWallpaper()
        self.assertEqual(mw.history, [])

    @patch("mint_dynamic_theme.config.os.path.exists")
    @patch("mint_dynamic_theme.config.open", new_callable=mock_open)
    @patch("mint_dynamic_theme.config.os.replace")
    @patch("mint_dynamic_theme.config.os.path.getmtime")
    def test_add_wall(self, mock_mtime, mock_replace, mock_file, mock_exists):
        # Setup: File doesn't exist initially, so it starts empty.
        mock_exists.return_value = False
        mock_mtime.return_value = 100.0
        
        mw = ManualWallpaper()
        # After init, it saved and set mtime to 100.0
        
        # Now simulate file exists for subsequent calls so it checks mtime
        mock_exists.return_value = True
        
        # add_wall calls load(). load() checks mtime. 100 <= 100 -> return. 
        # So it uses in-memory history.
        mw.add_wall("/path/to/wall.jpg", "Red")
        
        self.assertEqual(len(mw.history), 1)
        self.assertEqual(mw.history[0]["wallpaper"], "/path/to/wall.jpg")
        self.assertEqual(mw.history[0]["color"], "Red")
        
        # Test update (duplicate wallpaper)
        mw.add_wall("/path/to/wall.jpg", "Blue")
        self.assertEqual(len(mw.history), 1)
        self.assertEqual(mw.history[0]["color"], "Blue")
        
        # Test new entry
        mw.add_wall("/path/another.jpg", "Green")
        self.assertEqual(len(mw.history), 2)
        
        # Verify get_current return last added
        current = mw.get_current()
        self.assertEqual(current["wallpaper"], "/path/another.jpg")
        self.assertEqual(current["color"], "Green")

    @patch("mint_dynamic_theme.config.os.path.exists")
    @patch("mint_dynamic_theme.config.open", new_callable=mock_open)
    @patch("mint_dynamic_theme.config.os.replace")
    @patch("mint_dynamic_theme.config.os.path.getmtime")
    def test_clear_history(self, mock_mtime, mock_replace, mock_file, mock_exists):
        mock_exists.return_value = False
        mock_mtime.return_value = 100.0
        
        mw = ManualWallpaper()
        mock_exists.return_value = True
        
        mw.add_wall("a", "Red")
        mw.add_wall("b", "Blue")
        
        self.assertEqual(len(mw.history), 2)
        
        mw.clear_history()
        self.assertEqual(len(mw.history), 0)

class TestDynamicConfig(unittest.TestCase):
    @patch("mint_dynamic_theme.config.os.path.exists")
    @patch("mint_dynamic_theme.config.open", new_callable=mock_open, read_data='{"notifications": false}')
    @patch("mint_dynamic_theme.config.os.path.getmtime")
    def test_load_config(self, mock_mtime, mock_file, mock_exists):
        mock_exists.return_value = True
        mock_mtime.return_value = 100
        
        dc = DynamicConfig()
        # Init calls load
        
        self.assertFalse(dc.get_notifications())

    @patch("mint_dynamic_theme.config.os.path.exists")
    @patch("mint_dynamic_theme.config.open", new_callable=mock_open)
    @patch("mint_dynamic_theme.config.os.replace")
    @patch("mint_dynamic_theme.config.os.path.getmtime")
    def test_set_notifications(self, mock_mtime, mock_replace, mock_file, mock_exists):
        mock_exists.return_value = False
        mock_mtime.return_value = 1
        
        dc = DynamicConfig()
        # Default is True
        self.assertTrue(dc.get_notifications())
        
        dc.set_notifications(False)
        self.assertFalse(dc.get_notifications())
        
        # Verify persistence interaction
        self.assertTrue(mock_replace.called)

class TestConfigWrites(unittest.TestCase):
    def _write_config(self, tmp):
        path = os.path.join(tmp, "config.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(dict(DEFAULT_CONFIG), f)
        return path

    def test_set_many_uses_a_single_atomic_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_config(tmp)
            with patch.object(config_module, "CONFIG_DIR", tmp), patch.object(
                config_module, "CONFIG_FILE", path
            ):
                cfg = DynamicConfig()
                with patch.object(
                    config_module.os, "replace", wraps=os.replace
                ) as replace:
                    changed = cfg.set_many(
                        {
                            "mode": "light",
                            "notifications": False,
                            "theme_profile": "mint-y",  # unchanged
                        }
                    )
            self.assertEqual(sorted(changed), ["mode", "notifications"])
            self.assertEqual(replace.call_count, 1)

    def test_set_skips_write_when_value_is_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_config(tmp)
            with patch.object(config_module, "CONFIG_DIR", tmp), patch.object(
                config_module, "CONFIG_FILE", path
            ):
                cfg = DynamicConfig()
                with patch.object(config_module.os, "replace") as replace:
                    cfg.set("mode", "dark")
            replace.assert_not_called()

    def test_wallpaper_mapping_is_not_rewritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            wall_file = os.path.join(tmp, "wallpaper.json")
            with patch.dict(config_module.CONFIG_PATHS, {"wall_file": wall_file}):
                mw = ManualWallpaper()
                mw.clear_history()
                with patch.object(
                    config_module.os, "replace", wraps=os.replace
                ) as replace:
                    mw.add_wall("/tmp/same.jpg", "Red")
                    mw.add_wall("/tmp/same.jpg", "Red")
            self.assertEqual(replace.call_count, 1)

    def test_wallpaper_save_does_not_fsync(self):
        with tempfile.TemporaryDirectory() as tmp:
            wall_file = os.path.join(tmp, "wallpaper.json")
            with patch.dict(config_module.CONFIG_PATHS, {"wall_file": wall_file}):
                mw = ManualWallpaper()
                with patch.object(config_module.os, "fsync") as fsync:
                    mw.add_wall("/tmp/new.jpg", "Blue")
            fsync.assert_not_called()


if __name__ == '__main__':
    unittest.main()
