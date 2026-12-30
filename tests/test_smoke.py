import subprocess
import sysconfig
import unittest
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from citestash import cli


class InstalledCliTests(unittest.TestCase):
    def test_version_from_empty_directory(self):
        expected = Path(__file__).resolve().parents[1] / "src" / "citestash" / "cli.py"
        self.assertTrue(
            Path(cli.__file__).samefile(expected),
        )
        executable = Path(sysconfig.get_path("scripts")) / "citestash"
        with TemporaryDirectory() as directory:
            result = subprocess.run(
                [str(executable), "--version"],
                cwd=directory,
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), f"citestash {version('citestash')}")
            self.assertEqual(result.stderr, "")
            self.assertEqual(list(Path(directory).iterdir()), [])
