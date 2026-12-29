"""Count the lines of actual Python code: no blank lines, no comments, no
docstrings or other bare string statements. Run `python scripts/count_loc.py`
and update the figure in the README's "How it is built" section."""

import ast
import io
import sys
import tokenize
from pathlib import Path

_SKIP = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER}


def code_lines(path: Path) -> int:
    text = path.read_text()
    doc_lines: set[int] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            doc_lines.update(range(node.lineno, node.end_lineno + 1))
    lines: set[int] = set()
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type not in _SKIP:
            lines.update(range(tok.start[0], tok.end[0] + 1))
    return len(lines - doc_lines)


def total(root: Path) -> int:
    return sum(code_lines(p) for p in sorted(root.rglob("*.py")))


if __name__ == "__main__":
    base = Path(__file__).resolve().parent.parent
    app, tests = total(base / "src"), total(base / "tests")
    print(f"app: {app}  tests: {tests}")
    print(f"app rounded: ~{round(app, -2):,}  tests rounded: ~{round(tests, -2):,}")
