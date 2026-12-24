"""Test registration against temporary directories only."""
import os
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import codex_setup as setup


class Install(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.base = Path(root.name)
        self.home = self.base / 'profile'
        self.project = self.base / '工程目录 test'
        for sub in ('.venv/Scripts/python.exe', 'src/server.py'):
            file = self.project / sub
            file.parent.mkdir(exist_ok=True, parents=True)
            file.touch()
        active = patch.object(setup, 'ROOT', self.project)
        active.start()
        self.addCleanup(active.stop)
        quiet = redirect_stdout(StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def test_new_profile(self):
        path = setup.register(self.home)
        self.assertEqual(setup.parse(path.read_bytes())["mcp_servers"][setup.NAME], setup.settings())

    def test_no_existing_server_section(self):
        self.home.mkdir()
        path = self.home / 'config.toml'
        path.write_bytes(b'[projects."example"]\ntrust_level="trusted"')
        setup.register(self.home)
        self.assertEqual(setup.parse(path.read_bytes())["projects"]["example"]["trust_level"], "trusted")

    def test_preserve_existing_and_repeat(self):
        self.home.mkdir()
        path = self.home / 'config.toml'
        original = b'# keep\r\n[mcp_servers.catia]\r\ncommand = "powershell.exe"\r\n'
        path.write_bytes(original)
        setup.register(self.home)
        expected = path.read_bytes()
        self.assertTrue(expected.startswith(original))
        self.assertEqual(setup.parse(expected)["mcp_servers"]["catia"], {"command":"powershell.exe"})
        setup.register(self.home)
        self.assertEqual(path.read_bytes(), expected)

    def test_conflict(self):
        self.home.mkdir()
        path = self.home / 'config.toml'
        original = b'[mcp_servers.catia_kin_b32]\ncommand="custom"\n'
        path.write_bytes(original)
        with self.assertRaises(ValueError):
            setup.register(self.home)
        self.assertEqual(path.read_bytes(), original)

    def test_invalid_toml(self):
        self.home.mkdir()
        path = self.home / 'config.toml'
        path.write_bytes(b"[unfinished")
        with self.assertRaises(tomllib.TOMLDecodeError):
            setup.register(self.home)
        self.assertEqual(path.read_bytes(), b"[unfinished")

    def test_uses_current_checkout(self):
        transport=tomllib.loads(setup.config_block())['mcp_servers'][setup.NAME]
        self.assertEqual(Path(transport['command']),self.project/'.venv/Scripts/python.exe')
        self.assertEqual(Path(transport['args'][-1]), self.project/'src/server.py')
        self.assertEqual(Path(transport['cwd']), self.project)
        self.assertEqual(tomllib.loads(setup.override())['mcp_servers'][setup.NAME],transport)


if __name__ == '__main__':
    unittest.main()
