from __future__ import annotations

import ast
import unittest
from pathlib import Path


class ArchitectureBoundaryTests(unittest.TestCase):
    def test_domain_does_not_import_tkinter_or_integration(self) -> None:
        domain_root = Path(__file__).parents[1] / "src" / "shufflecut" / "domain"
        forbidden = ("tkinter", "shufflecut.integration")
        violations = []
        for path in domain_root.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                else:
                    continue
                if any(name.startswith(forbidden) for name in names):
                    violations.append("%s: %s" % (path.name, names))
        self.assertEqual(violations, [])


if __name__ == "__main__":
    unittest.main()

