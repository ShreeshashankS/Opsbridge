"""Parse every Python file in the repository and report syntax errors.

Read-only: builds an AST in memory and writes nothing. Useful as a fast check
when a full test run is not available.

    python3 scripts/check_syntax.py
"""

from __future__ import annotations

import ast
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SKIP = {".git", "node_modules", "__pycache__", ".venv", "dist", "build", "site-packages"}


def main() -> int:
    failures: list[str] = []
    checked = 0

    for path in sorted(ROOT.rglob("*.py")):
        if any(part in SKIP for part in path.parts):
            continue
        checked += 1
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:
            failures.append(f"{path.relative_to(ROOT)}:{exc.lineno}: {exc.msg}")

    print(f"checked {checked} python files")
    if failures:
        print("\n".join(failures))
        return 1

    print("no syntax errors")
    return 0


if __name__ == "__main__":
    sys.exit(main())
