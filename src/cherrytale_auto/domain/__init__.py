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

__all__ = [
    "ActionKind",
    "ActionPlan",
    "CrusadeAreaInfo",
    "CrusadeCatalog",
    "CrusadeRules",
    "CrusadeStageInfo",
    "CrusadeStateMachine",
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
    "StarConditionItem",
    "StopReason",
    "load_crusade_catalog",
    "load_crusade_rules",
    "normalize_text",
]
