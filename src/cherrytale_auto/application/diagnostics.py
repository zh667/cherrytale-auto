from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PIL import Image

from cherrytale_auto.adapters.storage import RunStorage, load_advent_events
from cherrytale_auto.adapters.win32_window import (
    Win32WindowAdapter,
    WindowCandidate,
    discover_game_windows,
)
from cherrytale_auto.application.runner import (
    CrusadeRunner,
    LogCallback,
    PreviewCallback,
    StateCallback,
)
from cherrytale_auto.domain.config_loader import CrusadeRules, load_crusade_rules
from cherrytale_auto.domain.models import ActionPlan, GuardVerdict, RunConfig
from cherrytale_auto.domain.state_machine import CrusadeStateMachine
from cherrytale_auto.vision.frame_utils import is_mostly_black, render_debug_overlay
from cherrytale_auto.vision.ocr import OcrEngine


def list_candidate_windows(
    *,
    window_target: Literal["auto", "chrome", "pc_client"] = "auto",
    title_contains: str = "",
) -> list[WindowCandidate]:
    """Application-level facade for window discovery (keeps UI decoupled from Win32)."""
    return discover_game_windows(window_target=window_target, title_contains=title_contains)


def create_live_runner(
    *,
    hwnd: int,
    kind: Literal["chrome", "pc_client", "other"],
    config: RunConfig,
    rules_path: Path | None = None,
    on_log: LogCallback | None = None,
    on_state: StateCallback | None = None,
    on_preview: PreviewCallback | None = None,
) -> tuple[CrusadeRunner, RunStorage]:
    """Wire up a live CrusadeRunner with Win32 adapter, RapidOCR, and local storage."""
    rules = load_crusade_rules(rules_path)
    adapter = Win32WindowAdapter(hwnd, kind=kind)
    storage = RunStorage()
    runner = CrusadeRunner(
        window=adapter,
        ocr=OcrEngine(),
        rules=rules,
        config=config,
        storage=storage,
        on_log=on_log,
        on_state=on_state,
        on_preview=on_preview,
        dispatch_os_toast=True,
    )
    return runner, storage


def get_captures_dir() -> Path:
    return RunStorage().captures_dir


def get_logs_dir() -> Path:
    return RunStorage().logs_dir


def load_saved_advent_events() -> list[dict]:
    """降临 期间活动 cards saved by earlier runs, for the 「活动」 page (newest first)."""
    return load_advent_events(RunStorage().advent_path)


@dataclass(frozen=True)
class ProbeReport:
    candidates: tuple[WindowCandidate, ...]
    selected: WindowCandidate | None
    capture_ok: bool
    non_black_ratio: float
    ocr_count: int
    sample_texts: tuple[str, ...]
    plan: ActionPlan | None
    guard_verdict: GuardVerdict | None
    saved_paths: dict[str, Path]
    error: str | None = None
    star_conditions: tuple[tuple[str, bool], ...] = ()
    viewport_desc: str = ""


@dataclass(frozen=True)
class ReplayReport:
    image_path: Path
    ocr_count: int
    sample_texts: tuple[str, ...]
    plan: ActionPlan
    guard_verdict: GuardVerdict
    saved_paths: dict[str, Path]
    star_conditions: tuple[tuple[str, bool], ...] = ()
    viewport_desc: str = ""


def probe_windows(
    *,
    window_target: Literal["auto", "chrome", "pc_client"] = "auto",
    title_contains: str = "",
    hwnd: int | None = None,
    rules: CrusadeRules | None = None,
    storage: RunStorage | None = None,
    ocr: OcrEngine | None = None,
) -> ProbeReport:
    """Read-only diagnostic: list candidate windows, test PrintWindow capture, run OCR & guard."""
    candidates = tuple(
        discover_game_windows(window_target=window_target, title_contains=title_contains)
    )
    selected: WindowCandidate | None = None
    if hwnd is not None:
        for c in candidates:
            if c.hwnd == hwnd:
                selected = c
                break
        if selected is None:
            return ProbeReport(
                candidates=candidates,
                selected=None,
                capture_ok=False,
                non_black_ratio=0.0,
                ocr_count=0,
                sample_texts=(),
                plan=None,
                guard_verdict=None,
                saved_paths={},
                error=f"未找到指定 HWND={hwnd}",
            )
    elif candidates:
        selected = candidates[0]
    else:
        return ProbeReport(
            candidates=(),
            selected=None,
            capture_ok=False,
            non_black_ratio=0.0,
            ocr_count=0,
            sample_texts=(),
            plan=None,
            guard_verdict=None,
            saved_paths={},
            error="未发现可见的 Chrome 或 CherryTale 窗口（注意不要最小化窗口）",
        )

    adapter = Win32WindowAdapter(selected.hwnd, kind=selected.kind)
    try:
        image = adapter.capture()
    except Exception as exc:
        return ProbeReport(
            candidates=candidates,
            selected=selected,
            capture_ok=False,
            non_black_ratio=0.0,
            ocr_count=0,
            sample_texts=(),
            plan=None,
            guard_verdict=None,
            saved_paths={},
            error=str(exc),
        )

    mostly_black, ratio = is_mostly_black(image)
    ocr_engine = ocr or OcrEngine()
    obs = ocr_engine.observe(image)
    active_rules = rules or load_crusade_rules()
    machine = CrusadeStateMachine(active_rules, RunConfig(dry_run=True))
    plan = machine.decide(obs)
    verdict = machine.guard.verify_click(obs, plan)

    store = storage or RunStorage()
    annotated = render_debug_overlay(image, obs, plan, guard_blocked=not verdict.allowed)
    saved = store.save_capture(
        "probe",
        image,
        annotated_image=annotated,
        observation=obs,
        extra_meta={
            "window": selected.display_label(),
            "non_black_ratio": round(ratio, 4),
            "state": plan.state.value,
            "action": plan.kind.value,
            "reason": plan.reason,
            "guard_allowed": verdict.allowed,
            "guard_reason": verdict.reason,
        },
    )
    vp = obs.viewport
    vp_desc = f"窗口 {image.width}x{image.height} → 画布 {vp.width}x{vp.height} (+{vp.left},+{vp.top})"
    return ProbeReport(
        candidates=candidates,
        selected=selected,
        capture_ok=not mostly_black,
        non_black_ratio=ratio,
        ocr_count=len(obs.ocr_boxes),
        sample_texts=tuple(b.text for b in obs.ocr_boxes[:15]),
        plan=plan,
        guard_verdict=verdict,
        saved_paths=saved,
        error=None if not mostly_black else "截屏内容几乎全黑，请确认窗口未最小化且正常渲染",
        star_conditions=tuple((c.text, c.achieved) for c in obs.star_conditions),
        viewport_desc=vp_desc,
    )


def capture_window_snapshot(
    *,
    label: str = "manual",
    window_target: Literal["auto", "chrome", "pc_client"] = "auto",
    title_contains: str = "",
    hwnd: int | None = None,
) -> dict[str, Path]:
    """Capture a labeled raw + annotated + OCR snapshot to local_captures/ for calibration."""
    report = probe_windows(
        window_target=window_target,
        title_contains=title_contains,
        hwnd=hwnd,
    )
    if report.error and not report.saved_paths:
        raise RuntimeError(report.error)
    if report.selected is None:
        raise RuntimeError("未找到目标窗口")
    # Also save with the user-requested label tag if distinct from 'probe'
    if label != "probe":
        adapter = Win32WindowAdapter(report.selected.hwnd, kind=report.selected.kind)
        image = adapter.capture()
        ocr_engine = OcrEngine()
        obs = ocr_engine.observe(image)
        rules = load_crusade_rules()
        machine = CrusadeStateMachine(rules, RunConfig(dry_run=True))
        plan = machine.decide(obs)
        verdict = machine.guard.verify_click(obs, plan)
        ann = render_debug_overlay(image, obs, plan, guard_blocked=not verdict.allowed)
        store = RunStorage()
        return store.save_capture(
            label,
            image,
            annotated_image=ann,
            observation=obs,
            extra_meta={"state": plan.state.value, "action": plan.kind.value, "reason": plan.reason},
        )
    return report.saved_paths


def replay_image(
    image_path: Path,
    *,
    rules: CrusadeRules | None = None,
    storage: RunStorage | None = None,
    ocr: OcrEngine | None = None,
) -> ReplayReport:
    """Offline replay of a captured PNG through OCR -> StateMachine -> DiamondSafetyGuard."""
    image = Image.open(image_path).convert("RGB")
    ocr_engine = ocr or OcrEngine()
    obs = ocr_engine.observe(image)
    active_rules = rules or load_crusade_rules()
    machine = CrusadeStateMachine(active_rules, RunConfig(dry_run=True))
    plan = machine.decide(obs)
    verdict = machine.guard.verify_click(obs, plan)

    store = storage or RunStorage()
    annotated = render_debug_overlay(image, obs, plan, guard_blocked=not verdict.allowed)
    saved = store.save_capture(
        f"replay_{image_path.stem}",
        image,
        annotated_image=annotated,
        observation=obs,
        extra_meta={
            "source_image": str(image_path),
            "state": plan.state.value,
            "action": plan.kind.value,
            "reason": plan.reason,
            "guard_allowed": verdict.allowed,
            "guard_reason": verdict.reason,
        },
    )
    vp = obs.viewport
    vp_desc = f"原图 {image.width}x{image.height} → 画布 {vp.width}x{vp.height} (+{vp.left},+{vp.top})"
    return ReplayReport(
        image_path=image_path,
        ocr_count=len(obs.ocr_boxes),
        sample_texts=tuple(b.text for b in obs.ocr_boxes[:20]),
        plan=plan,
        guard_verdict=verdict,
        saved_paths=saved,
        star_conditions=tuple((c.text, c.achieved) for c in obs.star_conditions),
        viewport_desc=vp_desc,
    )
