from __future__ import annotations

import ast
import unittest
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[1] / "src" / "cherrytale_auto"

FORBIDDEN_BY_LAYER: dict[str, set[str]] = {
    "domain": {
        "cherrytale_auto.vision",
        "cherrytale_auto.adapters",
        "cherrytale_auto.application",
        "cherrytale_auto.ui",
        "win32gui",
        "win32ui",
        "win32api",
        "win32con",
        "win32process",
        "cv2",
        "rapidocr_onnxruntime",
        "tkinter",
        "PySide6",
        "PIL",
    },
    "vision": {
        "cherrytale_auto.adapters",
        "cherrytale_auto.application",
        "cherrytale_auto.ui",
        "win32gui",
        "win32ui",
        "win32api",
        "win32con",
        "win32process",
        "tkinter",
        "PySide6",
    },
    "adapters": {
        "cherrytale_auto.vision",
        "cherrytale_auto.application",
        "cherrytale_auto.ui",
        "tkinter",
        "PySide6",
        "cv2",
        "rapidocr_onnxruntime",
    },
    "application": {
        "cherrytale_auto.ui",
        "tkinter",
        "PySide6",
    },
    "ui": {
        "cherrytale_auto.adapters",
        "cherrytale_auto.vision",
        "win32gui",
        "win32ui",
        "win32api",
        "win32con",
        "win32process",
        "cv2",
        "rapidocr_onnxruntime",
        "tkinter",
    },
}


def _imported_modules(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


class TestArchitectureBounds(unittest.TestCase):
    def test_layer_import_boundaries(self) -> None:
        checked_files = 0
        for layer, forbidden in FORBIDDEN_BY_LAYER.items():
            layer_dir = SRC_ROOT / layer
            py_files = sorted(layer_dir.glob("*.py"))
            self.assertGreater(len(py_files), 0, msg=f"No Python files found in {layer_dir}")
            for py_file in py_files:
                checked_files += 1
                imports = _imported_modules(py_file)
                for imp in imports:
                    for bad in forbidden:
                        self.assertFalse(
                            imp == bad or imp.startswith(bad + "."),
                            msg=f"Architecture violation: {py_file.name} in '{layer}' imports '{imp}'",
                        )
        self.assertGreaterEqual(checked_files, 15)

    def test_ui_module_line_ceiling(self) -> None:
        ui_dir = SRC_ROOT / "ui"
        for py_file in sorted(ui_dir.glob("*.py")):
            line_count = len(py_file.read_text(encoding="utf-8").splitlines())
            self.assertLessEqual(
                line_count,
                600,
                msg=f"UI module {py_file.name} exceeds 600-line ceiling ({line_count} lines)",
            )


if __name__ == "__main__":
    unittest.main()
