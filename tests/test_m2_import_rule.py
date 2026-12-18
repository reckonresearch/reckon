"""M2 ground rule: bench/sounding.py never imports the estimator.

Checked over every import statement in the file, at module level and inside
functions (a lazy import is still an import). The analytical mock, which does
need the estimator, lives in bench/mock_server.py and is passed in.
"""

import ast
from pathlib import Path

SOUNDING = Path(__file__).resolve().parent.parent / "bench" / "sounding.py"
ESTIMATOR = {"berth.estimate", "berth.calibrate", "berth.place", "berth.versus"}


def _imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name, [a.name]
        elif isinstance(node, ast.ImportFrom):
            mod = ("." * node.level) + (node.module or "")
            yield mod, [a.name for a in node.names]


def test_sounding_never_imports_the_estimator_statically_or_lazily():
    tree = ast.parse(SOUNDING.read_text())
    bad = []
    for mod, names in _imports(tree):
        if mod in ESTIMATOR or any(mod.startswith(m + ".") for m in ESTIMATOR):
            bad.append(mod)
        if mod == "berth" and ({"estimate", "Estimate", "calibrate"} & set(names)):
            bad.append(f"from berth import {names}")
        if mod.startswith("bench.mock_server") or "mock_server" in names:
            bad.append(mod)
    assert not bad, f"bench/sounding.py imports the estimator: {bad}"


def test_the_check_catches_a_lazy_import(tmp_path):
    src = "def f():\n    from berth.estimate import estimate\n    return estimate\n"
    mods = [m for m, _ in _imports(ast.parse(src))]
    assert "berth.estimate" in mods
