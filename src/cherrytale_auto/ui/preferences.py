from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from cherrytale_auto import app_paths
from cherrytale_auto.domain.daily_models import DEFAULT_DAILY_TASK_ORDER, AdventEventPref, StageQueueItem

DEFAULT_PRESET_TASKS: dict[str, list[str]] = {
    "daily_all": ["wakeup", "banquet_idle", "material", "advent_events", "arena", "crusade", "awards", "chests"],
    "crusade_only": ["wakeup", "crusade", "chests"],
    "custom_queue": ["wakeup", "universal_stages"],
}


# Tasks added in a later version: where they go in a saved order (降临 · 期间活动 runs before
# 奖励领取, which then picks up its 通关 missions; at the end it would run after the rewards).
_NEW_TASK_AFTER: dict[str, str] = {"advent_events": "relic"}


def default_user_settings_path() -> Path:
    """The user's settings file in the data folder (see ``app_paths``; gitignored)."""
    return app_paths.user_settings_path()


def load_json_atomic(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def save_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".settings-", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            try:
                os.remove(tmp_name)
            except OSError:
                pass


def export_app_preferences(app: Any) -> dict[str, Any]:
    """Snapshot all user settings, switches, task order, theme, and stage queue."""
    du = app.daily_ui
    task_switches = {
        k: bool(app._task_meta(k)[1].get())
        for k in app._task_order
        if k != "guard"
    }
    preset_map = dict(getattr(app, "_preset_tasks", DEFAULT_PRESET_TASKS))
    if getattr(app, "_active_preset", "") in preset_map:
        preset_map[app._active_preset] = [k for k, on in task_switches.items() if on]

    return {
        "schema_version": 1,
        "shell": {
            "theme": app._theme_mode,
            "width": int(app.width()),
            "height": int(app.height()),
            "verbose_scan_logs": bool(app.run_panel.detailed),
            "preview_open": bool(app.run_panel.banner.expanded),
        },
        "scheduler": {
            "active_preset": app._active_preset,
            "preset_tasks": preset_map,
            "preset_titles": {k: v for k, v in app._preset_titles.items() if k.startswith("user_")},
            "task_order": [k for k in app._task_order if k != "guard"],
            "task_switches": task_switches,
            "post_action": str(app.var_post_action.get()),
        },
        "connection": {
            "target_type": str(app.var_target_type.get()),
            "preferred_window": str(app.var_window_choice.get()),
            "input_mode": str(app.var_input_mode.get()),
            "click_jitter": str(app.var_click_jitter.get()),
            "chrome_path": str(app.var_chrome_path.get()),
            "chrome_profile": str(app.var_chrome_profile.get()),
            "game_url": str(app.var_game_url.get()),
            "poll_interval": str(app.var_poll_interval.get()),
            "stuck_timeout": str(app.var_stuck_timeout.get()),
            "save_debug": bool(app.var_save_debug.get()),
        },
        "crusade": {
            "crusade_part": str(app.var_crusade_part.get()),
            "sweep_mode": str(app.var_sweep_mode.get()),
            "clear_strategy": str(app.var_clear_strategy.get()),
            "incomplete_action": str(app.var_incomplete_action.get()),
            "team_build_mode": str(app.var_team_build_mode.get()),
            "target_area": str(app.var_target_area.get()),
            "max_stages": str(app.var_max_stages.get()),
            "max_defeats": str(app.var_max_defeats.get()),
            "skip_three_star": bool(app.var_skip_three_star.get()),
            "auto_adjust_team": bool(app.var_auto_adjust_team.get()),
            "skip_story": bool(app.var_skip_story.get()),
            "skip_battle_anim": bool(app.var_skip_battle_anim.get()),
        },
        "daily": {
            "eat_banquet": bool(du.var_eat_banquet.get()),
            "banquet_diamond_invite": bool(du.var_banquet_diamond_invite.get()),
            "claim_training": bool(du.var_claim_training.get()),
            "claim_grandline_supply": bool(du.var_claim_grandline_supply.get()),
            "claim_top_pvp_orb": bool(du.var_claim_top_pvp_orb.get()),
            "selected_materials": [m for m, b in du.material_vars.items() if b.get()],
            "mat_count": int(du.var_mat_count.get() or 0),
            "mat_strategy": str(du.var_mat_strategy.get()),
            "mat_team": str(du.var_mat_team.get()),
            "selected_towers": [t for t, b in du.tower_vars.items() if b.get()],
            "tower_strategy": str(du.var_tower_strategy.get()),
            "tower_count": int(du.var_tower_count.get() or 0),
            "selected_relic_elements": [el for el, b in du.relic_elem_vars.items() if b.get()],
            "relic_phys": bool(du.var_relic_phys.get()),
            "relic_magic": bool(du.var_relic_magic.get()),
            "relic_count": int(du.var_relic_count.get() or 0),
            "relic_strategy": str(du.var_relic_strategy.get()),
            "relic_no_ticket": str(du.var_relic_no_ticket.get()),
            "relic_team": str(du.var_relic_team.get()),
            "advent_strategy": str(du.var_adv_strategy.get()),
            "advent_max_defeats": int(du.var_adv_max_defeats.get() or 2),
            "advent_new_on": bool(du.var_adv_new_on.get()),
            "advent_events": {t: p.model_dump() for t, p in du.advent_prefs.items()},
            "arena_yimo": bool(du.var_arena_yimo.get()),
            "yimo_team": str(du.var_yimo_team.get()),
            "pvp_team": str(du.var_pvp_team.get()),
            "yimo_boxes": bool(du.var_yimo_boxes.get()),
            "arena_pvp": bool(du.var_arena_pvp.get()),
            "arena_wudou": bool(du.var_arena_wudou.get()),
            "arena_glory": bool(du.var_arena_glory.get()),
            "glory_skip": bool(du.var_glory_skip.get()),
            "arena_max_refresh": int(du.var_arena_max_refresh.get() or 0),
            "arena_all_stronger": str(du.var_arena_all_stronger.get()),
            "aw_missions": bool(du.var_aw_missions.get()),
            "aw_mail": bool(du.var_aw_mail.get()),
            "aw_welfare": bool(du.var_aw_welfare.get()),
            "aw_free_pack": bool(du.var_aw_free_pack.get()),
            "aw_friends": bool(du.var_aw_friends.get()),
            "aw_guild_sign": bool(du.var_aw_guild_sign.get()),
            "aw_guild_gold": bool(du.var_aw_guild_gold.get()),
            "aw_guild_mine": bool(du.var_aw_guild_mine.get()),
            "aw_guild_team": bool(du.var_aw_guild_team.get()),
            "aw_ceremony": bool(du.var_aw_ceremony.get()),
            "win_toast": bool(du.var_win_toast.get()),
            "toast_sound": bool(du.var_toast_sound.get()),
            "show_report_dlg": bool(du.var_show_report_dlg.get()),
        },
        "universal_queue": [
            it.model_dump() for it in app._get_universal_queue_items()
        ],
    }


def apply_boxes_from_preferences(app: Any, data: dict[str, Any]) -> None:
    """Populate ValueBoxes & task order BEFORE widgets are built."""
    if not data:
        return

    sched = data.get("scheduler") or {}
    titles = sched.get("preset_titles")
    if isinstance(titles, dict):
        for pk, title in titles.items():
            if str(pk).startswith("user_") and isinstance(title, str) and title.strip():
                app._preset_titles[str(pk)] = title.strip()
                app._preset_tasks.setdefault(str(pk), [])
    if isinstance(sched.get("preset_tasks"), dict):
        for pk, lst in sched["preset_tasks"].items():
            if pk in app._preset_tasks and isinstance(lst, list):
                app._preset_tasks[pk] = [str(x) for x in lst]

    if sched.get("active_preset") in app._preset_tasks:
        app._active_preset = str(sched["active_preset"])

    valid_keys = list(DEFAULT_DAILY_TASK_ORDER) + ["chests"]
    saved_order = sched.get("task_order")
    if isinstance(saved_order, list):
        ordered = [k for k in saved_order if k in valid_keys]
        for k in valid_keys:
            if k not in ordered:
                anchor = _NEW_TASK_AFTER.get(k)
                if anchor in ordered:
                    ordered.insert(ordered.index(anchor) + 1, k)
                else:
                    ordered.append(k)
        app._task_order = ordered + ["guard"]

    switches = sched.get("task_switches")
    if isinstance(switches, dict):
        for k in valid_keys:
            if k in switches:
                app._task_meta(k)[1].set(bool(switches[k]))

    if isinstance(sched.get("post_action"), str):
        app.var_post_action.set(sched["post_action"])

    conn = data.get("connection") or {}
    for key, box in (
        ("target_type", app.var_target_type),
        ("preferred_window", app.var_window_choice),
        ("input_mode", app.var_input_mode),
        ("click_jitter", app.var_click_jitter),
        ("chrome_path", app.var_chrome_path),
        ("chrome_profile", app.var_chrome_profile),
        ("game_url", app.var_game_url),
        ("poll_interval", app.var_poll_interval),
        ("stuck_timeout", app.var_stuck_timeout),
    ):
        if key in conn:
            box.set(str(conn[key]))
    if "save_debug" in conn:
        app.var_save_debug.set(bool(conn["save_debug"]))

    cru = data.get("crusade") or {}
    for key, box in (
        ("crusade_part", app.var_crusade_part),
        ("sweep_mode", app.var_sweep_mode),
        ("clear_strategy", app.var_clear_strategy),
        ("incomplete_action", app.var_incomplete_action),
        ("team_build_mode", app.var_team_build_mode),
        ("target_area", app.var_target_area),
        ("max_stages", app.var_max_stages),
        ("max_defeats", app.var_max_defeats),
    ):
        if key in cru:
            box.set(str(cru[key]))
    for key, box in (
        ("skip_three_star", app.var_skip_three_star),
        ("auto_adjust_team", app.var_auto_adjust_team),
        ("skip_story", app.var_skip_story),
        ("skip_battle_anim", app.var_skip_battle_anim),
    ):
        if key in cru:
            box.set(bool(cru[key]))

    d = data.get("daily") or {}
    du = app.daily_ui
    if isinstance(d.get("selected_materials"), list):
        sel_m = set(d["selected_materials"])
        for m, box in du.material_vars.items():
            box.set(m in sel_m)
    if isinstance(d.get("selected_towers"), list):
        sel_t = set(d["selected_towers"])
        for t, box in du.tower_vars.items():
            box.set(t in sel_t)
    if isinstance(d.get("selected_relic_elements"), list):
        sel_e = set(d["selected_relic_elements"])
        for el, box in du.relic_elem_vars.items():
            box.set(el in sel_e)

    for key, box in (
        ("eat_banquet", du.var_eat_banquet),
        ("banquet_diamond_invite", du.var_banquet_diamond_invite),
        ("claim_training", du.var_claim_training),
        ("claim_grandline_supply", du.var_claim_grandline_supply),
        ("claim_top_pvp_orb", du.var_claim_top_pvp_orb),
        ("relic_phys", du.var_relic_phys),
        ("relic_magic", du.var_relic_magic),
        ("advent_new_on", du.var_adv_new_on),
        ("arena_yimo", du.var_arena_yimo),
        ("yimo_boxes", du.var_yimo_boxes),
        ("arena_pvp", du.var_arena_pvp),
        ("arena_wudou", du.var_arena_wudou),
        ("arena_glory", du.var_arena_glory),
        ("glory_skip", du.var_glory_skip),
        ("aw_missions", du.var_aw_missions),
        ("aw_mail", du.var_aw_mail),
        ("aw_welfare", du.var_aw_welfare),
        ("aw_free_pack", du.var_aw_free_pack),
        ("aw_friends", du.var_aw_friends),
        ("aw_guild_sign", du.var_aw_guild_sign),
        ("aw_guild_gold", du.var_aw_guild_gold),
        ("aw_guild_mine", du.var_aw_guild_mine),
        ("aw_guild_team", du.var_aw_guild_team),
        ("aw_ceremony", du.var_aw_ceremony),
        ("win_toast", du.var_win_toast),
        ("toast_sound", du.var_toast_sound),
        ("show_report_dlg", du.var_show_report_dlg),
    ):
        if key in d:
            box.set(bool(d[key]))

    for key, box in (
        ("mat_count", du.var_mat_count),
        ("tower_count", du.var_tower_count),
        ("relic_count", du.var_relic_count),
        ("arena_max_refresh", du.var_arena_max_refresh),
        ("advent_max_defeats", du.var_adv_max_defeats),
    ):
        if key in d:
            box.set(int(d[key]))

    for key, box in (
        ("mat_strategy", du.var_mat_strategy),
        ("mat_team", du.var_mat_team),
        ("tower_strategy", du.var_tower_strategy),
        ("relic_strategy", du.var_relic_strategy),
        ("relic_no_ticket", du.var_relic_no_ticket),
        ("relic_team", du.var_relic_team),
        ("advent_strategy", du.var_adv_strategy),
        ("yimo_team", du.var_yimo_team),
        ("pvp_team", du.var_pvp_team),
        ("arena_all_stronger", du.var_arena_all_stronger),
    ):
        if key in d:
            box.set(str(d[key]))
    _apply_advent_prefs(du, d.get("advent_events"))


def _apply_advent_prefs(du: Any, raw: Any) -> None:
    if not isinstance(raw, dict):
        return
    for title, val in raw.items():
        if isinstance(val, dict):
            try:
                du.advent_prefs[str(title)] = AdventEventPref.model_validate(val)
            except Exception:
                pass


def apply_widgets_from_preferences(app: Any, data: dict[str, Any]) -> None:
    """Restore post-build widget state (window size, log detail, preview, stage queue)."""
    if not data:
        return
    shell = data.get("shell") or {}
    w, h = shell.get("width"), shell.get("height")
    if isinstance(w, int) and isinstance(h, int):
        app.resize(max(min(w, 3840), app.minimumWidth()), max(min(h, 2160), app.minimumHeight()))

    if "verbose_scan_logs" in shell:
        app.run_panel.set_detailed(bool(shell["verbose_scan_logs"]))

    if "preview_open" in shell:
        app.run_panel.banner.set_expanded(bool(shell["preview_open"]))

    raw_q = data.get("universal_queue")
    if isinstance(raw_q, list):
        restored: list[StageQueueItem] = []
        for entry in raw_q:
            if isinstance(entry, dict):
                try:
                    restored.append(StageQueueItem.model_validate(entry))
                except Exception:
                    pass
        if restored:
            app.selector_panel.set_queue_items(restored)
