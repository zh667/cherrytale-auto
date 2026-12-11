"""Pure domain logic: models, declarative rule loading, safety guard, and state machine."""

from .catalog import (
    CrusadeAreaInfo,
    CrusadeCatalog,
    CrusadeStageInfo,
    HeroAttributeInfo,
    load_crusade_catalog,
)
from .config_loader import CrusadeRules, load_crusade_rules
from .models import (
    ActionKind,
    ActionPlan,
    FrameObservation,
    GuardVerdict,
    HeroCardSlot,
    OcrBox,
    Rect,
    RunConfig,
    RunStats,
    ScreenState,
    StarConditionItem,
    StopReason,
)
from .safety import DiamondSafetyGuard, ScreenSafetyFinding, normalize_text
from .state_machine import CrusadeStateMachine
from .suite_coordinator import DailySuiteStateMachine
from .universal_catalog import (
    StageSearchHit,
    StageSystemNode,
    UniversalAreaInfo,
    UniversalStageCatalog,
    UniversalStageInfo,
    load_universal_stage_catalog,
)

__all__ = [
    "ActionKind",
    "ActionPlan",
    "CrusadeAreaInfo",
    "CrusadeCatalog",
    "CrusadeRules",
    "CrusadeStageInfo",
    "CrusadeStateMachine",
    "DailySuiteStateMachine",
    "DiamondSafetyGuard",
    "FrameObservation",
    "GuardVerdict",
    "HeroAttributeInfo",
    "HeroCardSlot",
    "OcrBox",
    "Rect",
    "RunConfig",
    "RunStats",
    "ScreenSafetyFinding",
    "ScreenState",
    "StageSearchHit",
    "StageSystemNode",
    "StarConditionItem",
    "StopReason",
    "UniversalAreaInfo",
    "UniversalStageCatalog",
    "UniversalStageInfo",
    "load_crusade_catalog",
    "load_crusade_rules",
    "load_universal_stage_catalog",
    "normalize_text",
]
