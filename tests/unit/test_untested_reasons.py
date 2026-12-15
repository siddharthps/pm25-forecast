"""Every function left untested says why (#335, D-110).

A `def` marked `# pragma: no cover` in `src/` carries its reason in parentheses on the same
line: `(pure wiring: <why>)`, or `(holds a rule: issue <n>)` while an open issue still owes
its test. "Real edges only" is no longer a reason: #240 and #335 test real edges offline.
Lines that are not a `def` (the `__main__` guard, an unreachable `raise`) are out of scope.
"""

import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
REASON = re.compile(
    r"#\s*pragma: no cover\s+\((?:pure wiring: [^()#]+|holds a rule: issue \d+)\)\s*$"
)


def _unexplained(source: str) -> list[str]:
    lines = source.splitlines()
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        line = lines[node.lineno - 1]
        if "pragma: no cover" in line and not REASON.search(line):
            found.append(f"{node.lineno}: {node.name}")
    return found


def test_the_check_wants_a_written_reason() -> None:
    source = (
        "def a():  # pragma: no cover\n    pass\n"
        "def b():  # pragma: no cover  (real edges only)\n    pass\n"
        "def c():  # pragma: no cover  (pure wiring: one subprocess call)\n    pass\n"
        "def d(  # pragma: no cover  (holds a rule: issue 335)\n    x): pass\n"
        "def e():  # pragma: no cover  (pure wiring: )\n    pass\n"
        "def f():\n    pass\n"
        "if __name__ == '__main__':  # pragma: no cover\n    f()\n"
    )
    assert _unexplained(source) == ["1: a", "3: b", "9: e"]


def test_every_untested_function_in_src_says_why() -> None:
    found = {
        f"{path.relative_to(SRC).as_posix()}:{where}"
        for path in sorted(SRC.rglob("*.py"))
        for where in _unexplained(path.read_text(encoding="utf-8"))
    }
    assert found == set()
