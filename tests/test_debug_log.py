"""Per-tick DEBUG decision line: machine snapshot plus the claim-button/badge signals."""
from __future__ import annotations

import dataclasses
import json
import unittest

from cherrytale_auto.application.runner import CrusadeRunner
from cherrytale_auto.domain import DailySuiteStateMachine
from cherrytale_auto.domain.daily_models import AwardsClaimConfig, DailyRoutineConfig
from cherrytale_auto.domain.debug_snapshot import format_snapshot, machine_snapshot
from cherrytale_auto.domain.models import ActionKind, ActionPlan, RunConfig, ScreenState

from test_live_rewards import LIVE_LOBBY, MISSION_TABS
from test_review_fixes import _obs


def _suite() -> DailySuiteStateMachine:
    off = {f: False for f in AwardsClaimConfig.model_fields if f.startswith("claim_")}
    cfg = RunConfig(
        daily=DailyRoutineConfig(
            enabled_tasks=["awards"],
            awards=AwardsClaimConfig(**{**off, "claim_daily_weekly_missions": True, "claim_mail": True}),
        )
    )
    from test_live_rewards import RULES

    return DailySuiteStateMachine(RULES, cfg)


class _Storage:
    def __init__(self) -> None:
        self.records: list[tuple[str, str, dict]] = []

    def append_log(self, level: str, message: str, **extra: object) -> None:
        json.dumps(extra, ensure_ascii=False)  # must be JSON-safe, as the real storage writes JSONL
        self.records.append((level, message, extra))


class MachineSnapshotTest(unittest.TestCase):
    def test_snapshot_names_task_step_and_counters(self) -> None:
        m = _suite()
        m.decide(_obs(*LIVE_LOBBY))
        m.decide(_obs(*MISSION_TABS))
        snap = machine_snapshot(m)
        json.dumps(snap, ensure_ascii=False)
        self.assertEqual(snap["task"], "awards")
        self.assertEqual(snap["handler"], "RewardsStateMachine")
        self.assertEqual(snap["item"]["key"], "missions")
        self.assertIn("cur_tab", snap["item"])
        line = format_snapshot(snap)
        self.assertIn("任务=awards", line)
        self.assertIn("key=missions", line)

    def test_snapshot_never_raises(self) -> None:
        class Broken:
            def current_task_key(self) -> str:
                raise RuntimeError("boom")

        self.assertIn("snapshot_error", machine_snapshot(Broken()))


class DecisionLogLineTest(unittest.TestCase):
    def test_line_has_target_buttons_and_badges(self) -> None:
        runner = CrusadeRunner.__new__(CrusadeRunner)
        runner._machine = _suite()
        runner._storage = _Storage()
        obs = dataclasses.replace(
            _obs(*MISSION_TABS),
            claim_buttons=((0.89, 0.36, True), (0.89, 0.52, False)),
            reward_badges=((0.21, 0.49),),
        )
        plan = ActionPlan(
            kind=ActionKind.CLICK, state=ScreenState.UNKNOWN, reason="r",
            target_px=(1011, 230), target_label="领取",
        )
        meta = runner._log_decision_detail(7, obs, plan)
        level, line, extra = runner._storage.records[-1]
        self.assertEqual(level, "DEBUG")
        self.assertIn("第 7 轮决策", line)
        self.assertIn("「领取」@(0.890,0.359)", line)
        self.assertIn("(0.89,0.36)亮", line)
        self.assertIn("(0.89,0.52)灰", line)
        self.assertIn("角标=(0.21,0.49)", line)
        self.assertEqual(meta["reward_badges"], [[0.21, 0.49]])
        self.assertEqual(extra["tick"], 7)


if __name__ == "__main__":
    unittest.main()
