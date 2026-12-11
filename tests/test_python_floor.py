"""The declared Python floor is enforced, not just written down.

``requires-python = ">=3.10"`` is a promise. It was false: six modules imported
``datetime.UTC``, which only exists from 3.11, so on 3.10 the package did not
import at all -- ``ImportError: cannot import name 'UTC'`` -- and every test that
touched those modules errored during collection.

Nothing in the 3.12 test suite could have caught that: the offending name exists
on the interpreter running the tests. CI found it only because the matrix
includes 3.10, which means the defect was invisible to everyone developing on a
newer interpreter. This module closes that gap by reading the source instead of
running it, so the check fails on any interpreter.

The list is deliberately small and explicit. It holds only names that are
*absent* from 3.10 and that this package could plausibly reach for; a broad
"newer than the floor" scanner would produce false positives and get disabled.
When the floor moves, delete entries rather than adding an allowlist.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_DIR = PACKAGE_ROOT / "browser_contract"

# (module path, name) that does not exist on Python 3.10.
ADDED_AFTER_3_10: dict[str, set[str]] = {
    "datetime": {"UTC"},
    "typing": {"Self", "override", "TypeAliasType", "Never", "assert_never", "assert_type", "reveal_type"},
    "enum": {"StrEnum", "ReprEnum", "EnumCheck", "FlagBoundary"},
    "asyncio": {"TaskGroup", "timeout", "Runner"},
    "tomllib": set(),  # the module itself does not exist
    "contextlib": {"chdir"},
    "itertools": {"batched"},
    "hashlib": {"file_digest"},
    "sys": {"exception"},
    "typing_extensions": set(),  # not a dependency; importing it is itself a defect
}

# Whole modules that do not exist on 3.10.
MODULES_ADDED_AFTER_3_10 = {"tomllib"}


def _python_files() -> list[Path]:
    return sorted(p for p in PACKAGE_DIR.rglob("*.py"))


def _violations_in(path: Path) -> list[str]:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    found: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in MODULES_ADDED_AFTER_3_10:
                    found.append(f"{path.name}:{node.lineno} imports module {alias.name!r} (3.11+)")
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative import inside the package
                continue
            module = node.module or ""
            root = module.split(".")[0]
            if root in MODULES_ADDED_AFTER_3_10:
                found.append(f"{path.name}:{node.lineno} imports module {module!r} (3.11+)")
                continue
            banned = ADDED_AFTER_3_10.get(root)
            if not banned:
                continue
            for alias in node.names:
                if alias.name in banned:
                    found.append(
                        f"{path.name}:{node.lineno} imports {root}.{alias.name} (3.11+)"
                    )
    return found


class TestDeclaredPythonFloor:
    def test_package_files_are_discovered(self) -> None:
        # A guard that silently scans nothing is worse than no guard.
        files = _python_files()
        assert len(files) > 10, f"expected the package sources, found {len(files)} files"

    def test_no_python_3_11_api_is_used(self) -> None:
        violations: list[str] = []
        for path in _python_files():
            violations.extend(_violations_in(path))
        assert not violations, (
            "the package declares Python 3.10 but uses names added later:\n  "
            + "\n  ".join(violations)
            + "\nRoute these through browser_contract._compat instead."
        )

    def test_compat_owner_is_the_only_place_utc_is_defined(self) -> None:
        # The compat module is allowed to build UTC from timezone.utc; nothing
        # else may define or re-export it, or the single owner splits again.
        definitions = []
        for path in _python_files():
            if path.name == "_compat.py":
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name) and target.id == "UTC":
                            definitions.append(f"{path.name}:{node.lineno}")
        assert not definitions, f"UTC is defined outside _compat.py: {definitions}"


class TestTheGuardItself:
    """Negative control: the scanner must reject the exact code that shipped."""

    @pytest.mark.parametrize(
        "source",
        [
            "from datetime import UTC, datetime\n",
            "from datetime import UTC\n",
            "import tomllib\n",
            "from typing import Self\n",
            "from itertools import batched\n",
        ],
    )
    def test_a_known_bad_import_is_reported(self, tmp_path: Path, source: str) -> None:
        probe = tmp_path / "probe.py"
        probe.write_text(source, encoding="utf-8")
        assert _violations_in(probe), f"scanner missed a 3.11+ import: {source!r}"

    @pytest.mark.parametrize(
        "source",
        [
            "from datetime import datetime, timezone\nUTC = timezone.utc\n",
            "from browser_contract._compat import UTC\n",
            "from __future__ import annotations\n",
            "import datetime\n",
        ],
    )
    def test_a_safe_import_is_accepted(self, tmp_path: Path, source: str) -> None:
        probe = tmp_path / "probe.py"
        probe.write_text(source, encoding="utf-8")
        assert not _violations_in(probe), f"scanner rejected valid code: {source!r}"
