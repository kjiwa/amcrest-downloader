"""Repo-level invariants: no machine-local path is tracked, shell scripts are valid,
and console scripts resolve.
"""

import importlib
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
LEAK_RE = re.compile(r"/(?:Users|home)/([A-Za-z0-9_.-]+)")
ALLOWED_USER = "user"
INLINE_PYTHON_RE = re.compile(r"\bpython3? -c\b")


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


def _console_scripts() -> dict[str, str]:
    text = (ROOT / "pyproject.toml").read_text()
    match = re.search(r"^\[project\.scripts\]\n((?:.+\n?)*)", text, re.MULTILINE)
    if not match:
        return {}
    return dict(re.findall(r'^(\S+) = "([^"]+)"', match.group(1), re.MULTILINE))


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


class ConsoleScriptTests(unittest.TestCase):
    def test_targets_resolve_to_callables(self):
        scripts = _console_scripts()
        self.assertTrue(scripts)
        for name, target in scripts.items():
            module, _, attr = target.partition(":")
            self.assertTrue(callable(getattr(importlib.import_module(module), attr)), name)


if __name__ == "__main__":
    unittest.main()
