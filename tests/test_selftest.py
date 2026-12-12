from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cherrytale_auto import selftest


class TestSelftest(unittest.TestCase):
    def test_one_failing_check_is_reported_and_the_rest_still_run(self) -> None:
        def broken_ocr() -> str:
            raise RuntimeError("models missing")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.multiple(
            selftest,
            _check_ocr=broken_ocr,
            _check_windows=lambda state: "0 windows",
            _check_capture=lambda state: "skipped",
            _check_gui=lambda out: "built",
        ):
            out = Path(tmp) / "sub" / "r.json"
            rc = selftest.run(out)
            report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(rc, 1)
        self.assertFalse(report["ok"])
        by = {c["check"]: c for c in report["checks"]}
        self.assertEqual(list(by), ["paths", "rules", "ocr", "windows", "capture", "gui"])
        self.assertFalse(by["ocr"]["ok"])
        self.assertIn("models missing", by["ocr"]["detail"])
        self.assertTrue(all(by[k]["ok"] for k in ("paths", "rules", "windows", "capture", "gui")))

    def test_cli_has_the_command(self) -> None:
        from cherrytale_auto.cli import _build_parser

        args = _build_parser().parse_args(["selftest", "--out", "x.json"])
        self.assertEqual((args.command, args.out), ("selftest", "x.json"))


if __name__ == "__main__":
    unittest.main()
