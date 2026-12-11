"""Compact, JSON-safe snapshot of the running state machines for the per-tick debug log.

Live runs are diagnosed from logs after the fact; the action line alone does not say which
sub-step a machine was in or which counters made it move on. This reads the plain-valued
fields of the coordinator, the active task handler and its current job/step, without the
machines having to maintain a debug API of their own.
"""
from __future__ import annotations

import dataclasses
from enum import Enum
from typing import Any

_MAX_SEQ = 12
_MAX_STR = 60


def _plain(value: Any) -> Any:
    """Return a JSON-safe copy of simple values, or a sentinel for anything else."""
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return round(value, 3)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, str):
        return value if len(value) <= _MAX_STR else value[:_MAX_STR] + "…"
    if isinstance(value, (list, tuple, set, frozenset)):
        items = sorted(value, key=str) if isinstance(value, (set, frozenset)) else list(value)
        out = []
        for item in items[:_MAX_SEQ]:
            p = _plain(item)
            if p is _SKIP:
                return _SKIP
            out.append(p)
        if len(items) > _MAX_SEQ:
            out.append(f"…+{len(items) - _MAX_SEQ}")
        return out
    if isinstance(value, dict):
        out_d: dict[str, Any] = {}
        for k, v in list(value.items())[:_MAX_SEQ]:
            p = _plain(v)
            if p is not _SKIP:
                out_d[str(k)] = p
        return out_d
    return _SKIP


_SKIP = object()


def plain_fields(obj: Any) -> dict[str, Any]:
    """Plain-valued attributes of `obj` (dataclass fields or instance __dict__), names without '_'."""
    if obj is None:
        return {}
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        items = ((f.name, getattr(obj, f.name, None)) for f in dataclasses.fields(obj))
    else:
        items = vars(obj).items() if hasattr(obj, "__dict__") else ()
    out: dict[str, Any] = {}
    for name, value in items:
        p = _plain(value)
        if p is _SKIP:
            continue
        # Defaults are noise in a per-tick line: keep only fields that say something.
        if p in (None, False, 0, "", [], {}):
            continue
        out[name.lstrip("_")] = p
    return out


def _current_item(handler: Any) -> Any:
    """The job/step a task handler is working on (`_jobs[_idx]` or `_steps[_idx]`)."""
    idx = getattr(handler, "_idx", None)
    if not isinstance(idx, int):
        return None
    for name in ("_jobs", "_steps"):
        seq = getattr(handler, name, None)
        if isinstance(seq, list) and 0 <= idx < len(seq):
            return seq[idx]
    return None


def machine_snapshot(machine: Any) -> dict[str, Any]:
    """Snapshot of a `DailySuiteStateMachine` (or any machine) for one tick."""
    snap: dict[str, Any] = {}
    try:
        task = machine.current_task_key() if hasattr(machine, "current_task_key") else None
        if task:
            snap["task"] = task
        snap["suite"] = {
            k: v for k, v in plain_fields(machine).items() if k not in ("queue", "pure_crusade_only")
        }
        handler = getattr(machine, "_active_handler", None)
        if handler is None and task == "crusade":
            handler = getattr(machine, "_crusade", None)
        if handler is not None:
            snap["handler"] = type(handler).__name__
            fields = plain_fields(handler)
            fields.pop("finished", None)
            snap["handler_state"] = fields
            item = _current_item(handler)
            if item is not None:
                snap["item"] = plain_fields(item)
    except Exception as exc:  # a debug aid must never break a run
        snap["snapshot_error"] = f"{type(exc).__name__}: {exc}"[:_MAX_STR]
    return snap


def format_snapshot(snap: dict[str, Any]) -> str:
    """One readable line: task / handler / current item fields."""
    parts: list[str] = []
    if snap.get("task"):
        parts.append(f"任务={snap['task']}")
    item = snap.get("item") or {}
    if item:
        parts.append("当前项=" + ", ".join(f"{k}={v}" for k, v in item.items()))
    hs = snap.get("handler_state") or {}
    if hs:
        parts.append("处理器=" + ", ".join(f"{k}={v}" for k, v in hs.items()))
    suite = snap.get("suite") or {}
    if suite:
        parts.append("队列=" + ", ".join(f"{k}={v}" for k, v in suite.items()))
    if snap.get("snapshot_error"):
        parts.append(f"快照出错={snap['snapshot_error']}")
    return " | ".join(parts)
