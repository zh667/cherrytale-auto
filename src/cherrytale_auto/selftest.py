"""Read-only self-test of an installation (source or packaged); never clicks.

``樱境物语自动化.exe selftest --out result.json`` (the packaged exe has no console, so the result
goes to a file). Checks, each recorded with ok / detail / seconds:

1. paths      where the program, rule files and data folder are;
2. rules      the shipped rule and catalog JSON load;
3. ocr        the bundled OCR models read a rendered line of Chinese text;
4. windows    the window finder runs (and how many game windows it sees);
5. capture    when the game window is open: one background capture + OCR (read-only probe);
6. gui        the main window builds, renders off screen and closes.

Exit code 0 when every check that could run passed.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

from cherrytale_auto import __version__, app_paths

SAMPLE_TEXT = "樱境物语自动化自检"


def _font() -> Any:
    from PIL import ImageFont

    for name in ("msyh.ttc", "simhei.ttf", "simsun.ttc"):
        p = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / name
        if p.is_file():
            return ImageFont.truetype(str(p), 40)
    return None


def _check_paths() -> str:
    return (
        f"version={__version__} packaged={app_paths.is_packaged()} install={app_paths.install_dir()} "
        f"configs={app_paths.configs_dir()} data={app_paths.data_dir()} fallback={app_paths.data_dir_is_fallback()}"
    )


def _check_rules() -> str:
    from cherrytale_auto.domain import load_crusade_rules
    from cherrytale_auto.domain.catalog import load_crusade_catalog
    from cherrytale_auto.domain.universal_catalog import load_universal_stage_catalog

    rules = load_crusade_rules()
    load_crusade_catalog()
    uni = load_universal_stage_catalog()
    return f"rules ok ({len(rules.victory_phrases)} victory phrases), universal catalog {type(uni).__name__}"


def _check_ocr() -> str:
    from PIL import Image, ImageDraw

    from cherrytale_auto.vision.ocr import OcrEngine

    font = _font()
    if font is None:
        raise RuntimeError("no Chinese font in Windows\\Fonts to draw the sample")
    img = Image.new("RGB", (1136, 640), (250, 246, 240))
    ImageDraw.Draw(img).text((300, 290), SAMPLE_TEXT, fill=(30, 30, 30), font=font)
    obs = OcrEngine().observe(img)
    texts = "".join(b.text for b in obs.ocr_boxes)
    if SAMPLE_TEXT[:4] not in texts:
        raise RuntimeError(f"OCR read {texts!r}, expected {SAMPLE_TEXT!r}")
    return f"read {texts!r}"


def _check_windows(state: dict[str, Any]) -> str:
    from cherrytale_auto.application.diagnostics import list_candidate_windows
    from cherrytale_auto.application.game_window import is_game_title

    wins = list_candidate_windows()
    game = [w for w in wins if is_game_title(w.title)]
    state["game"] = game
    return f"{len(wins)} browser/game windows, {len(game)} showing the game"


def _check_capture(state: dict[str, Any]) -> str:
    from cherrytale_auto.application.diagnostics import probe_windows

    game = [w for w in state.get("game", []) if not w.is_minimized]
    if not game:
        return "skipped: no visible game window"
    rep = probe_windows(hwnd=game[0].hwnd)
    if rep.error or not rep.capture_ok:
        raise RuntimeError(rep.error or "capture failed")
    return f"captured {game[0].client_width}x{game[0].client_height}, non-black {rep.non_black_ratio:.2f}, {rep.ocr_count} text boxes"


def _check_gui(out_dir: Path) -> str:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from cherrytale_auto.ui.app import CherryTaleAutoApp

    app = QApplication.instance() or QApplication(sys.argv[:1])
    with tempfile.TemporaryDirectory() as tmp:
        settings = Path(tmp) / "user_settings.local.json"
        src = app_paths.user_settings_path()
        if src.is_file():
            settings.write_bytes(src.read_bytes())  # read the user's settings, never write them
        win = CherryTaleAutoApp(auto_poll=False, settings_path=settings, persist_settings=False)
        win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        win.resize(1400, 880)
        win.show()
        for _ in range(20):
            app.processEvents()
            time.sleep(0.02)
        shot = out_dir / "selftest_window.png"
        ok = win.grab().save(str(shot))
        win.close()
        win.deleteLater()
        app.processEvents()
    return f"main window built and rendered ({shot.name} saved={ok})"


def run(out_path: Path) -> int:
    out_path = out_path.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    state: dict[str, Any] = {}
    checks: list[tuple[str, Callable[[], str]]] = [
        ("paths", _check_paths),
        ("rules", _check_rules),
        ("ocr", _check_ocr),
        ("windows", lambda: _check_windows(state)),
        ("capture", lambda: _check_capture(state)),
        ("gui", lambda: _check_gui(out_path.parent)),
    ]
    results: list[dict[str, Any]] = []
    for name, fn in checks:
        t0 = time.perf_counter()
        try:
            detail, ok = fn(), True
        except Exception as exc:  # report every failure, keep checking the rest
            detail, ok = f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=6)}", False
        results.append({"check": name, "ok": ok, "seconds": round(time.perf_counter() - t0, 2), "detail": detail})
    report = {"version": __version__, "packaged": app_paths.is_packaged(), "ok": all(r["ok"] for r in results), "checks": results}
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if report["ok"] else 1
