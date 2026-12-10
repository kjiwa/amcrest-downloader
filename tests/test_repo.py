"""Repo-level invariants: no machine-local path is tracked, shell scripts are valid,
and entry points resolve.
"""

import importlib
import re
import shutil
import subprocess
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
LEAK_RE = re.compile(r"/(?:Users|home)/([A-Za-z0-9_.-]+)")
ALLOWED_USER = "user"
INLINE_PYTHON_RE = re.compile(r"\bpython3? -c\b")
NOTICES = ROOT / "packaging" / "amcrest_downloader_gui" / "THIRD_PARTY_NOTICES.txt"
# What the notices call each requirement the app pins.
NOTICE_NAMES = {"av": "PyAV", "PySide6-Essentials": "PySide6"}
# In the notices, "* Name (License)" lists a component and a ruled name heads its text.
COMPONENT_RE = re.compile(r"^\* (.+?) \(([^()]*)\)$")
TEXT_HEADING_RE = re.compile(r"^={78}\n(.+)\n={78}$", re.MULTILINE)
# Their texts are the files beside the notices. An exception to one needs its own.
GNU_LICENSE_RE = re.compile(r"L?GPL\b(?!.*Exception)")


def _names(requirements: list[str]) -> set[str]:
    return {re.split(r"[<>=~!;\[ ]", r, maxsplit=1)[0] for r in requirements}


def _tracked_files(*patterns: str) -> list[Path]:
    output = subprocess.run(
        ["git", "ls-files", *patterns], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout
    return [ROOT / line for line in output.splitlines() if line]


def _in_work_tree() -> bool:
    result = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"], cwd=ROOT, capture_output=True, check=False
    )
    return result.returncode == 0


def _shell_scripts() -> list[str]:
    return [str(p.relative_to(ROOT)) for p in _tracked_files("*.sh")]


def _pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text())


def _entry_points() -> dict[str, str]:
    project = _pyproject()["project"]
    return project["scripts"] | project["gui-scripts"]


class NoLocalPathLeaksTests(unittest.TestCase):
    @unittest.skipUnless(_in_work_tree(), "not inside a git work tree")
    def test_no_tracked_text_file_names_a_real_home_directory(self):
        offenders = []
        for path in _tracked_files():
            if not path.is_file():
                continue
            data = path.read_bytes()
            if b"\x00" in data[:8000]:
                continue
            for match in LEAK_RE.finditer(data.decode(errors="ignore")):
                if match.group(1) != ALLOWED_USER:
                    offenders.append(f"{path.relative_to(ROOT)}: {match.group(0)}")
        self.assertEqual(offenders, [])


@unittest.skipUnless(_in_work_tree(), "not inside a git work tree")
class ShellScriptTests(unittest.TestCase):
    def _assert_parses(self, shell: str):
        scripts = _shell_scripts()
        self.assertTrue(scripts)
        for script in scripts:
            result = subprocess.run(
                [shell, "-n", script], cwd=ROOT, capture_output=True, text=True, check=False
            )
            self.assertEqual(result.returncode, 0, f"{script}: {result.stderr}")

    def test_scripts_parse(self):
        self._assert_parses("sh")

    @unittest.skipUnless(shutil.which("dash"), "dash is not installed")
    def test_scripts_parse_under_dash(self):
        self._assert_parses("dash")

    def test_scripts_embed_no_python(self):
        offenders = [s for s in _shell_scripts() if INLINE_PYTHON_RE.search((ROOT / s).read_text())]
        self.assertEqual(offenders, [])

    @unittest.skipUnless(shutil.which("shellcheck"), "shellcheck is not installed")
    def test_scripts_pass_shellcheck(self):
        scripts = _shell_scripts()
        self.assertTrue(scripts)
        result = subprocess.run(
            ["shellcheck", "-s", "sh", "-x", *scripts],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class EntryPointTests(unittest.TestCase):
    def test_targets_resolve_to_callables(self):
        entry_points = _entry_points()
        self.assertIn("amcrest-downloader", entry_points)
        self.assertIn("amcrest-downloader-gui", entry_points)
        for name, target in entry_points.items():
            module, _, attr = target.partition(":")
            self.assertTrue(callable(getattr(importlib.import_module(module), attr)), name)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        pyproject = _pyproject()
        self.project = pyproject["project"]
        self.app = pyproject["tool"]["briefcase"]["app"]["amcrest-downloader-gui"]
        self.requires = self.app["requires"]

    def test_app_requires_every_package_the_gui_extra_does(self):
        gui = self.project["optional-dependencies"]["gui"]
        self.assertLessEqual(_names(gui), _names(self.requires))

    @unittest.skipUnless(_in_work_tree(), "the sdist has no packaging directory")
    def test_app_ships_every_license_it_is_distributed_under(self):
        self.assertIn("LICENSE", self.app["sources"])
        for name in ("GPL-3.0.txt", "LGPL-3.0.txt"):
            self.assertTrue((NOTICES.parent / name).is_file(), name)

    @unittest.skipUnless(_in_work_tree(), "the sdist has no packaging directory")
    def test_notices_hold_the_text_of_every_license_but_the_gnu_ones(self):
        listing, _, texts = NOTICES.read_text().partition("\nLicense texts\n")
        entries = [line for line in listing.splitlines() if line.startswith("* ")]
        self.assertTrue(entries)
        matches = [(entry, COMPONENT_RE.match(entry)) for entry in entries]
        self.assertEqual([entry for entry, match in matches if not match], [])
        needed = [m[1] for _, m in matches if not GNU_LICENSE_RE.match(m[2])]
        self.assertEqual(TEXT_HEADING_RE.findall(texts), needed)

    @unittest.skipUnless(_in_work_tree(), "the sdist has no packaging directory")
    def test_each_app_pin_matches_its_floor_and_the_notices(self):
        pins = dict(r.split("==") for r in self.requires if "==" in r)
        self.assertEqual(set(pins), set(NOTICE_NAMES))
        floors = self.project["dependencies"] + self.project["optional-dependencies"]["gui"]
        notices = NOTICES.read_text()
        for name, version in pins.items():
            with self.subTest(name):
                self.assertIn(f"{name}>={version}", floors)
                self.assertIn(f"{NOTICE_NAMES[name]} {version}", notices)


if __name__ == "__main__":
    unittest.main()
