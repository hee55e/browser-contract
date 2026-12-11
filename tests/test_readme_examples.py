"""Tests that the published documentation is executable.

Each test states the failure it prevents: a README example that a visitor
copies as their first interaction with the library and that dies before it
demonstrates anything.

The bugs this file was written for, all present in the 1.0.0 README:

- the unverified-viewport block called ``build_display_snapshot`` without
  importing it, so it raised ``NameError``;
- two navigation-admission blocks used top-level ``await``, which is a
  ``SyntaxError`` in a plain script, and one of them also referenced a
  ``mixed`` resolver that was never defined.

The suite was green because nothing executed the documentation.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

README = Path(__file__).resolve().parents[1] / "README.md"
PACKAGE_ROOT = Path(__file__).resolve().parents[1]


def _readme_text() -> str:
    return README.read_text(encoding="utf-8")


def _python_blocks(text: str) -> list[tuple[int, str]]:
    """Return ``(ordinal, body)`` for every fenced ```python block."""
    blocks: list[tuple[int, str]] = []
    lines = text.splitlines()
    ordinal = 0
    i = 0
    while i < len(lines):
        if lines[i].strip() == "```python":
            ordinal += 1
            body: list[str] = []
            i += 1
            while i < len(lines) and lines[i].strip() != "```":
                body.append(lines[i])
                i += 1
            blocks.append((ordinal, "\n".join(body)))
        i += 1
    return blocks


class TestEveryBlockCompiles:
    def test_no_block_has_a_syntax_error(self):
        # Top-level await is a SyntaxError in a script, so a block containing it
        # cannot be pasted anywhere. Compiling is the cheapest possible gate.
        broken: list[str] = []
        for ordinal, body in _python_blocks(_readme_text()):
            try:
                compile(body, f"<README block {ordinal}>", "exec")
            except SyntaxError as exc:
                broken.append(f"block {ordinal}: {exc.msg} (line {exc.lineno})")
        assert not broken, "README blocks are not valid Python: " + "; ".join(broken)


class TestEveryBlockRuns:
    @pytest.mark.parametrize("ordinal", [o for o, _ in _python_blocks(_readme_text())])
    def test_block_executes_in_a_fresh_interpreter(self, ordinal: int):
        # A fresh interpreter per block is the point: it catches a block that
        # only works because an earlier block happened to import the name. That
        # is exactly the build_display_snapshot NameError.
        blocks = dict(_python_blocks(_readme_text()))
        body = blocks[ordinal]
        result = subprocess.run(
            [sys.executable, "-c", body],
            cwd=str(PACKAGE_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        assert result.returncode == 0, (
            f"README block {ordinal} failed to run:\n"
            f"--- stdout ---\n{result.stdout}\n"
            f"--- stderr ---\n{result.stderr}"
        )
