"""One-click problem bundle: a zip a user can send when something goes wrong.

Contents (newest runs first):

* ``说明.txt``          what is inside, the user's note, the computer and game-window facts;
* ``system_info.json``  the same facts, machine-readable;
* ``settings/``         the user's settings file;
* ``runs/<time>/``      for each of the last N runs: the readable log, the JSONL log, the report
                        written by that run and (optional) its stop / safety-block screenshots
                        with their OCR json.

Debug "tick" frames are never included (they can be a gigabyte). Text is cleaned of the user's
home-folder path. The zip is kept under a size cap by leaving out the oldest screenshots first.
"""

from __future__ import annotations

import json
import platform
import re
import sys
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from cherrytale_auto import __version__, app_paths

DEFAULT_RUNS = 3
DEFAULT_CAP_BYTES = 30 * 1024 * 1024
MAX_TEXT_BYTES = 8 * 1024 * 1024  # a single huge JSONL keeps only its tail

_RUN_LOG = re.compile(r"^run_(\d{8}_\d{6})\.log$")
_REPORT = re.compile(r"^report_(\d{8}_\d{6})\.md$")
_CAPTURE = re.compile(r"^(\d{8}_\d{6})_\d{3}_(.+)_(raw\.png|annotated\.png|ocr\.json)$")
_SCENE_TAGS = ("stop_", "safety_block")
_TS = "%Y%m%d_%H%M%S"


@dataclass(frozen=True)
class RunFiles:
    started: datetime
    ended: datetime | None  # start of the next run; None for the newest
    log: Path
    jsonl: Path | None
    reports: tuple[Path, ...]
    images: tuple[Path, ...]  # stop/safety screenshots and their OCR json

    @property
    def label(self) -> str:
        return self.started.strftime(_TS)


@dataclass
class BundlePlan:
    runs: list[RunFiles]
    settings: Path | None

    @property
    def image_files(self) -> list[Path]:
        return [p for r in self.runs for p in r.images]

    def image_bytes(self) -> int:
        return sum(_size(p) for p in self.image_files)

    def scene_count(self) -> int:
        """Number of screenshot scenes (raw + annotated + json share one stamp/tag)."""
        return len({p.name.rsplit("_", 1)[0] for p in self.image_files if p.suffix == ".png"})


@dataclass
class BundleResult:
    path: Path
    size: int
    runs: int
    images_in: int
    images_dropped: int
    files: list[str] = field(default_factory=list)


def _size(p: Path) -> int:
    try:
        return p.stat().st_size
    except OSError:
        return 0


def _parse(stamp: str) -> datetime | None:
    try:
        return datetime.strptime(stamp, _TS)
    except ValueError:
        return None


def _in_window(t: datetime, start: datetime, end: datetime | None) -> bool:
    return t >= start and (end is None or t < end)


def collect(
    logs_dir: Path | None = None,
    captures_dir: Path | None = None,
    settings_path: Path | None = None,
    *,
    runs: int = DEFAULT_RUNS,
) -> BundlePlan:
    """Find the files of the newest ``runs`` runs (nothing is read or copied yet)."""
    logs_dir = logs_dir or app_paths.logs_dir()
    captures_dir = captures_dir or app_paths.captures_dir()
    settings_path = settings_path or app_paths.user_settings_path()

    starts: list[tuple[datetime, Path]] = []
    if logs_dir.is_dir():
        for p in logs_dir.iterdir():
            m = _RUN_LOG.match(p.name)
            t = _parse(m.group(1)) if m else None
            if t is not None:
                starts.append((t, p))
    starts.sort()
    windows = [(t, starts[i + 1][0] if i + 1 < len(starts) else None, p) for i, (t, p) in enumerate(starts)]
    chosen = windows[-max(runs, 0) :] if runs > 0 else []

    reports: list[tuple[datetime, Path]] = []
    rep_dir = logs_dir / "reports"
    if rep_dir.is_dir():
        for p in rep_dir.iterdir():
            m = _REPORT.match(p.name)
            t = _parse(m.group(1)) if m else None
            if t is not None:
                reports.append((t, p))

    scenes: list[tuple[datetime, Path]] = []
    if captures_dir.is_dir() and chosen:
        oldest = chosen[0][0]
        for p in captures_dir.iterdir():
            m = _CAPTURE.match(p.name)
            if not m or not m.group(2).startswith(_SCENE_TAGS):
                continue
            t = _parse(m.group(1))
            if t is not None and t >= oldest:
                scenes.append((t, p))

    out: list[RunFiles] = []
    for start, end, log in reversed(chosen):  # newest first
        jsonl = log.with_suffix(".jsonl")
        out.append(
            RunFiles(
                started=start,
                ended=end,
                log=log,
                jsonl=jsonl if jsonl.is_file() else None,
                reports=tuple(p for t, p in sorted(reports) if _in_window(t, start, end)),
                images=tuple(p for t, p in sorted(scenes) if _in_window(t, start, end)),
            )
        )
    return BundlePlan(runs=out, settings=settings_path if settings_path.is_file() else None)


def _clean_text(data: bytes, home: str) -> bytes:
    """Replace the user's home folder (which contains their Windows user name) in text files."""
    if not home:
        return data
    text = data.decode("utf-8", errors="replace")
    for variant in {home, home.replace("\\", "/"), home.replace("\\", "\\\\"), home.replace("/", "\\")}:
        text = text.replace(variant, "%USERPROFILE%")
    return text.encode("utf-8")


def _read_text(p: Path, home: str) -> bytes:
    data = p.read_bytes()
    if len(data) > MAX_TEXT_BYTES:
        data = b"...(only the last part of this file is included)\n" + data[-MAX_TEXT_BYTES:]
    return _clean_text(data, home)


def _readme(plan: BundlePlan, info: dict[str, Any], note: str, images: bool, dropped: int, made: datetime) -> str:
    lines = [
        "樱境物语自动化 · 问题包",
        f"导出时间：{made:%Y-%m-%d %H:%M:%S}",
        f"程序版本：{info.get('app_version', '?')}{'（打包版）' if info.get('packaged') else '（源码运行）'}",
        "",
        "【出了什么问题】",
        note.strip() or "（没有填写）",
        "",
        "【电脑和游戏窗口】",
        f"系统：{info.get('os', '?')}",
    ]
    for s in info.get("screens", []):
        lines.append(f"屏幕：{s.get('width')}×{s.get('height')}，缩放 {s.get('scale_percent')}%")
    wins = info.get("game_windows", [])
    if not wins:
        lines.append("游戏窗口：导出时没有找到")
    if info.get("other_windows_not_recorded"):
        lines.append(f"另有 {info['other_windows_not_recorded']} 个别的浏览器窗口，标题没有记录。")
    for w in wins:
        state = "，已最小化" if w.get("minimized") else ""
        lines.append(f"游戏窗口：{w.get('title')}（{w.get('kind')}，画面区 {w.get('client_width')}×{w.get('client_height')}{state}）")
    lines += ["", "【里面有什么】"]
    if not plan.runs:
        lines.append("还没有运行记录，所以只有这份说明、系统信息和设置。")
    for r in plan.runs:
        end = f" ~ {r.ended:%H:%M:%S}" if r.ended else ""
        n_img = len({p.name.rsplit("_", 1)[0] for p in r.images if p.suffix == ".png"})
        lines.append(
            f"runs/{r.label}/  {r.started:%Y-%m-%d %H:%M:%S}{end}：日志、{len(r.reports)} 份战报"
            + (f"、{n_img} 处停机/拦截截图" if images and n_img else "")
        )
    if not images:
        lines.append("导出时选择了不带截图。")
    if dropped:
        lines.append(f"为了不超过大小上限，最旧的 {dropped} 个截图文件没有放进来。")
    lines.append("settings/ 是当时的设置文件。")
    lines += ["", "日志里你电脑用户文件夹的路径已替换成 %USERPROFILE%。截图和日志里可能看得到游戏昵称。"]
    return "\n".join(lines) + "\n"


def write_bundle(
    plan: BundlePlan,
    out_path: Path,
    *,
    system_info: dict[str, Any],
    note: str = "",
    include_images: bool = True,
    cap_bytes: int = DEFAULT_CAP_BYTES,
    home: str | None = None,
    now: datetime | None = None,
) -> BundleResult:
    """Write the zip. Text first; then screenshots newest-first while they fit under ``cap_bytes``."""
    home = str(Path.home()) if home is None else home
    made = now or datetime.now()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".part")
    names: list[str] = []
    images_in = dropped = 0
    info = json.loads(_clean_text(json.dumps(system_info, ensure_ascii=False).encode("utf-8"), home))

    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:

        def add(name: str, data: bytes, *, compress: bool = True) -> None:
            zf.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED)
            names.append(name)

        add("system_info.json", json.dumps(info, ensure_ascii=False, indent=2).encode("utf-8"))
        if plan.settings is not None:
            add(f"settings/{plan.settings.name}", _read_text(plan.settings, home))
        for r in plan.runs:
            base = f"runs/{r.label}/"
            for p in (r.log, r.jsonl, *r.reports):
                if p is not None and p.is_file():
                    add(base + p.name, _read_text(p, home))

        if include_images:
            # scenes newest first; keep each scene's raw/annotated/json together
            by_scene: dict[str, list[tuple[str, Path]]] = {}
            order: list[str] = []
            for r in plan.runs:
                for p in sorted(r.images, key=lambda x: x.name, reverse=True):
                    key = r.label + "/" + p.name.rsplit("_", 1)[0]
                    if key not in by_scene:
                        by_scene[key] = []
                        order.append(key)
                    by_scene[key].append((f"runs/{r.label}/screens/{p.name}", p))
            readme_room = 64 * 1024
            for key in order:
                parts = by_scene[key]
                need = sum(_size(p) for _, p in parts)
                if zf.fp is None or zf.fp.tell() + need + readme_room > cap_bytes:
                    dropped += len(parts)
                    continue
                for name, p in parts:
                    if p.suffix == ".json":
                        add(name, _read_text(p, home))
                    else:
                        add(name, p.read_bytes(), compress=False)  # PNG is already compressed
                    images_in += 1

        add("说明.txt", _readme(plan, info, note, include_images, dropped, made).encode("utf-8"))

    tmp.replace(out_path)
    return BundleResult(
        path=out_path,
        size=_size(out_path),
        runs=len(plan.runs),
        images_in=images_in,
        images_dropped=dropped,
        files=names,
    )


def default_bundle_path(now: datetime | None = None) -> Path:
    stamp = (now or datetime.now()).strftime(_TS)
    return app_paths.data_dir() / "问题包" / f"樱境物语自动化_问题包_{stamp}.zip"


GAME_TITLE_KEYS = ("樱境", "櫻境", "cherry")


def is_game_title(title: str) -> bool:
    low = title.lower()
    return any(k in low for k in GAME_TITLE_KEYS)


def gather_system_info(
    *,
    list_windows: Callable[[], Sequence[Any]] | None = None,
    screens: Callable[[], list[dict[str, int]]] | None = None,
) -> dict[str, Any]:
    """Facts about this computer and the game windows. Read-only: no capture, no click."""
    info: dict[str, Any] = {
        "app_version": __version__,
        "packaged": app_paths.is_packaged(),
        "os": platform.platform(),
        "python": sys.version.split()[0],
        "data_dir": str(app_paths.data_dir()),
        "data_dir_is_fallback": app_paths.data_dir_is_fallback(),
    }
    try:
        info["screens"] = screens() if screens is not None else []
    except Exception as exc:  # facts are best-effort; the bundle must still be written
        info["screens_error"] = repr(exc)
    try:
        wins = list(list_windows()) if list_windows is not None else []
        # Only windows that are the game are described; the titles of the user's other browser
        # windows are private and say nothing about the bug, so they are only counted.
        game = [w for w in wins if is_game_title(w.title)]
        info["other_windows_not_recorded"] = len(wins) - len(game)
        info["game_windows"] = [
            {
                "title": w.title,
                "kind": w.kind,
                "process": w.process_name,
                "client_width": w.client_width,
                "client_height": w.client_height,
                "window_width": w.rect.width,
                "window_height": w.rect.height,
                "minimized": w.is_minimized,
                "dedicated_chrome": w.is_dedicated_game_chrome,
            }
            for w in game
        ]
    except Exception as exc:
        info["game_windows_error"] = repr(exc)
    return info


def export_problem_bundle(
    *,
    note: str = "",
    include_images: bool = True,
    runs: int = DEFAULT_RUNS,
    out_path: Path | None = None,
) -> BundleResult:
    """Collect the newest runs and write the zip into the data folder's ``问题包`` folder."""
    from cherrytale_auto.adapters.win32_window import discover_game_windows, screen_metrics

    info = gather_system_info(list_windows=lambda: discover_game_windows(window_target="auto"), screens=screen_metrics)
    return write_bundle(
        collect(runs=runs),
        out_path or default_bundle_path(),
        system_info=info,
        note=note,
        include_images=include_images,
    )
