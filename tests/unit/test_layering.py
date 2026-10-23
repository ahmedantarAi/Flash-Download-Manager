"""Architecture layering boundary guard tests using AST analysis."""

import ast
import os
from pathlib import Path

FORBIDDEN_IMPORTS = frozenset({"tkinter", "customtkinter", "idm.gui", "gui"})


def test_no_gui_imports_in_core_or_utils() -> None:
    project_root = Path(__file__).resolve().parent.parent.parent
    violations: list[tuple[str, str]] = []

    for subfolder in ("idm/core", "idm/utils"):
        target_dir = project_root / subfolder
        for root, _, files in os.walk(target_dir):
            for file in files:
                if file.endswith(".py"):
                    file_path = Path(root) / file
                    with open(file_path, encoding="utf-8") as fh:
                        tree = ast.parse(fh.read(), filename=str(file_path))

                    for node in ast.walk(tree):
                        if isinstance(node, ast.Import):
                            for alias in node.names:
                                if any(alias.name.startswith(f) for f in FORBIDDEN_IMPORTS):
                                    violations.append((str(file_path), alias.name))
                        elif isinstance(node, ast.ImportFrom):
                            mod = node.module or ""
                            if any(mod.startswith(f) for f in FORBIDDEN_IMPORTS):
                                violations.append((str(file_path), mod))

    assert len(violations) == 0, f"Architectural layering violations found: {violations}"
