from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image

from cherrytale_auto import app_paths
from cherrytale_auto.domain.models import FrameObservation


class RunStorage:
    """Writes local diagnostic captures and JSONL logs (both gitignored)."""

    def __init__(self, root_dir: Path | None = None) -> None:
        if root_dir is not None:
            self.captures_dir = root_dir / "local_captures"
            self.logs_dir = root_dir / "logs"
            self.advent_path = root_dir / "configs" / "advent_events.local.json"
        else:
            self.captures_dir = app_paths.captures_dir()
            self.logs_dir = app_paths.logs_dir()
            self.advent_path = app_paths.advent_events_path()
        self.captures_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_path = self.logs_dir / f"run_{ts}.jsonl"
        self.text_log_path = self.logs_dir / f"run_{ts}.log"

    def append_log(self, level: str, message: str, **extra: Any) -> None:
        now = datetime.now()
        record = {
            "ts": now.isoformat(timespec="seconds"),
            "level": level,
            "message": message,
            **extra,
        }
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        readable_line = f"[{now.strftime('%Y-%m-%d %H:%M:%S')}] [{level}] {message}\n"
        with self.text_log_path.open("a", encoding="utf-8") as fh:
            fh.write(readable_line)

    def save_capture(
        self,
        tag: str,
        raw_image: Image.Image,
        *,
        annotated_image: Image.Image | None = None,
        observation: FrameObservation | None = None,
        extra_meta: dict[str, Any] | None = None,
    ) -> dict[str, Path]:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:19]
        safe_tag = "".join(c if c.isalnum() or c in "-_" else "_" for c in tag)[:40] or "frame"
        stem = f"{stamp}_{safe_tag}"

        saved: dict[str, Path] = {}
        raw_path = self.captures_dir / f"{stem}_raw.png"
        raw_image.save(raw_path)
        saved["raw"] = raw_path

        if annotated_image is not None:
            ann_path = self.captures_dir / f"{stem}_annotated.png"
            annotated_image.save(ann_path)
            saved["annotated"] = ann_path

        if observation is not None or extra_meta is not None:
            meta_path = self.captures_dir / f"{stem}_ocr.json"
            payload: dict[str, Any] = {
                "tag": tag,
                "saved_at": datetime.now().isoformat(timespec="seconds"),
            }
            if observation is not None:
                payload["image_size"] = [observation.image_width, observation.image_height]
                payload["viewport"] = [
                    observation.viewport.left,
                    observation.viewport.top,
                    observation.viewport.right,
                    observation.viewport.bottom,
                ]
                payload["frame_hash"] = observation.frame_hash
                payload["ocr_boxes"] = [
                    {
                        "text": b.text,
                        "confidence": round(b.confidence, 4),
                        "bbox": [b.bbox.left, b.bbox.top, b.bbox.right, b.bbox.bottom],
                        "norm_center": [round(b.norm_x, 4), round(b.norm_y, 4)],
                    }
                    for b in observation.ocr_boxes
                ]
            if extra_meta:
                payload["meta"] = extra_meta
            meta_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            saved["meta"] = meta_path

        return saved


def load_advent_events(path: Path) -> list[dict[str, Any]]:
    """Event cards saved by earlier runs (newest first by `seen_at`); [] if none or unreadable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    events = data.get("events", []) if isinstance(data, dict) else []
    return [e for e in events if isinstance(e, dict) and e.get("title")]


def save_advent_events(seen: list[Any], path: Path, *, keep_days: int = 7) -> None:
    """Merge this run's cards into the file: same title -> newest wins; cards no run has seen for
    `keep_days` are dropped (the event is over)."""
    now = datetime.now()
    merged: dict[str, dict[str, Any]] = {}
    for e in load_advent_events(path):
        try:
            age = (now - datetime.strptime(str(e.get("seen_at", "")), "%Y-%m-%d %H:%M")).days
        except ValueError:
            age = keep_days + 1
        if age <= keep_days:
            merged[str(e["title"])] = e
    for rec in seen:
        d = rec.model_dump() if hasattr(rec, "model_dump") else dict(rec)
        old = merged.get(str(d["title"]), {})
        # A finished card shows FINISH instead of `9/9`, and a run that starts on an event's page never
        # reads its card: keep what an earlier run read (progress only goes up).
        for k in ("total", "done", "stars_event"):
            if d.get(k) is None and old.get(k) is not None:
                d[k] = old[k]
        if str(d.get("status", "")).startswith("已全部") and d.get("total") is not None:
            d["done"] = d["total"]
        merged[str(d["title"])] = d
    path.parent.mkdir(parents=True, exist_ok=True)
    events = sorted(merged.values(), key=lambda e: str(e.get("seen_at", "")), reverse=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"events": events}, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
