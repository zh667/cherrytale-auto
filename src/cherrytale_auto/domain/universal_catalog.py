from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from cherrytale_auto import app_paths

from .catalog import CrusadeCatalog, load_crusade_catalog
from .safety import normalize_text


@dataclass(frozen=True)
class UniversalStageInfo:
    """Single playable stage across all 7 Cherry Tale stage systems."""

    stage_no: int
    section_id: int
    name: str
    lv_require: int
    energy_cost: int
    sweepable: bool
    star_conditions: tuple[str, ...] = ()


@dataclass(frozen=True)
class UniversalAreaInfo:
    """Playable area / dungeon / chapter across all 7 Cherry Tale stage systems."""

    system_key: str
    system_label: str
    sub_key: str
    sub_label: str
    area_id: int
    code: str
    name: str
    daily_limit: int
    cost_type: str
    supports_sweep: bool
    uses_sweep_ticket: bool
    note: str = ""
    entry_route: tuple[str, ...] = ()
    stages: tuple[UniversalStageInfo, ...] = ()

    @property
    def display_title(self) -> str:
        return f"{self.code} {self.name}".strip() if self.code and self.code not in self.name else self.name

    @property
    def is_single_stage(self) -> bool:
        return len(self.stages) <= 1


@dataclass(frozen=True)
class StageSystemNode:
    """Top-level stage system (Level 1 of cascading stage selector)."""

    system_key: str
    system_label: str
    unlock_lv: int
    entry_route: tuple[str, ...]


@dataclass(frozen=True)
class StageSearchHit:
    """Ranked fuzzy search match returned by `UniversalStageCatalog.search()`."""

    area: UniversalAreaInfo
    matched_stage: UniversalStageInfo | None
    score: int

    @property
    def display_label(self) -> str:
        mode_tag = "可扫荡" if self.area.supports_sweep else "首通挑战"
        if self.matched_stage is not None and not self.area.is_single_stage:
            return (
                f"【{self.area.system_label.split('（')[0]} · {self.area.sub_label.split('（')[0]}】"
                f"{self.area.display_title} → {self.matched_stage.name} [{mode_tag}]"
            )
        return (
            f"【{self.area.system_label.split('（')[0]} · {self.area.sub_label.split('（')[0]}】"
            f"{self.area.display_title}（共{len(self.area.stages)}关 · {mode_tag}）"
        )


def _is_subsequence(needle: str, haystack: str) -> bool:
    """Return True if all chars of `needle` (>=2 chars) appear in order inside `haystack`."""
    if len(needle) < 2:
        return False
    it = iter(haystack)
    return all(ch in it for ch in needle)


class UniversalStageCatalog:
    """Progressive 4-level cascading catalog & fuzzy search over all 7 Cherry Tale stage systems."""

    def __init__(
        self,
        *,
        systems: tuple[StageSystemNode, ...],
        areas: tuple[UniversalAreaInfo, ...],
        crusade_catalog: CrusadeCatalog,
    ) -> None:
        self.systems = systems
        self.areas = areas
        self.crusade = crusade_catalog
        self._area_by_id: dict[int, UniversalAreaInfo] = {a.area_id: a for a in areas}

    def list_systems(self) -> tuple[StageSystemNode, ...]:
        return self.systems

    def list_subcategories(self, system_key: str) -> tuple[tuple[str, str], ...]:
        seen: dict[str, str] = {}
        for a in self.areas:
            if a.system_key == system_key and a.sub_key not in seen:
                seen[a.sub_key] = a.sub_label
        return tuple(seen.items())

    def list_areas(self, system_key: str, sub_key: str = "") -> tuple[UniversalAreaInfo, ...]:
        return tuple(
            a
            for a in self.areas
            if a.system_key == system_key and (not sub_key or a.sub_key == sub_key)
        )

    def get_area(self, area_id: int) -> UniversalAreaInfo | None:
        return self._area_by_id.get(area_id)

    def find_area_by_name(self, name_or_code: str, *, system_key: str = "") -> UniversalAreaInfo | None:
        q = normalize_text(name_or_code)
        if not q:
            return None
        for a in self.areas:
            if system_key and a.system_key != system_key:
                continue
            if q in (normalize_text(a.name), normalize_text(a.display_title), normalize_text(a.code)):
                return a
        for a in self.areas:
            if system_key and a.system_key != system_key:
                continue
            if q in normalize_text(a.display_title):
                return a
        return None

    def search(self, query: str, *, limit: int = 35) -> tuple[StageSearchHit, ...]:
        """Fuzzy multi-token search across system, subcategory, area name/code, note, and stage names."""
        raw = query.strip()
        if not raw:
            return ()
        tokens = [normalize_text(tok) for tok in raw.split() if normalize_text(tok)]
        if not tokens:
            tokens = [normalize_text(raw)]
        compact_q = "".join(tokens)

        hits: list[StageSearchHit] = []
        for area in self.areas:
            area_hay = normalize_text(
                f"{area.system_label} {area.sub_label} {area.code} {area.name} {area.note}"
            )
            title_norm = normalize_text(area.display_title)

            # Check area-level match first (exact -> substring -> "之"-stripped -> in-order subsequence)
            no_zhi_hay = area_hay.replace("之", "")
            no_zhi_q = compact_q.replace("之", "")
            is_direct = all(t in area_hay for t in tokens) or compact_q in area_hay
            is_no_zhi = bool(no_zhi_q and no_zhi_q in no_zhi_hay)
            is_subseq = _is_subsequence(compact_q, title_norm)
            if is_direct or is_no_zhi or is_subseq:
                score = 110 if is_direct else (150 if is_no_zhi else 85)
                if compact_q == title_norm or compact_q == normalize_text(area.code):
                    score = 300
                elif title_norm.startswith(compact_q) or title_norm.replace("之", "").startswith(no_zhi_q):
                    score = 220
                elif compact_q in title_norm:
                    score = 180
                hits.append(StageSearchHit(area=area, matched_stage=None, score=score))
                continue

            # Check stage-level match (e.g. "2-6-3" or "终极试炼 5" or "镇守挑战4")
            for st in area.stages:
                st_hay = f"{area_hay}{normalize_text(st.name)}关卡{st.stage_no}"
                code_stage = normalize_text(f"{area.code}-{st.stage_no}") if area.code else ""
                if (
                    all(t in st_hay for t in tokens)
                    or compact_q in st_hay
                    or (code_stage and compact_q == code_stage)
                ):
                    st_score = 250 if (code_stage and compact_q == code_stage) else 130
                    hits.append(StageSearchHit(area=area, matched_stage=st, score=st_score))
                    break

        hits.sort(key=lambda h: (-h.score, h.area.system_key != "crusade", h.area.area_id))
        return tuple(hits[: max(limit, 1)])


def _default_configs_dir() -> Path:
    return app_paths.configs_dir()


def load_universal_stage_catalog(configs_dir: Path | None = None) -> UniversalStageCatalog:
    """Load unified 7-system stage catalog from `universal_stage_catalog.json` + `crusade_stage_index.json`."""
    base = configs_dir or _default_configs_dir()
    crusade_cat = load_crusade_catalog(base)
    uni_path = base / "universal_stage_catalog.json"

    systems: list[StageSystemNode] = []
    areas: list[UniversalAreaInfo] = []

    if uni_path.is_file():
        payload = json.loads(uni_path.read_text(encoding="utf-8"))
        for sys_item in payload.get("systems", []):
            s_key = str(sys_item["system_key"])
            s_label = str(sys_item["system_label"])
            route = tuple(str(x) for x in sys_item.get("entry_route", []))
            systems.append(
                StageSystemNode(
                    system_key=s_key,
                    system_label=s_label,
                    unlock_lv=int(sys_item.get("unlock_lv", 1)),
                    entry_route=route,
                )
            )
            if sys_item.get("uses_crusade_index"):
                for ca in crusade_cat.areas:
                    part_label = "第一部（第 1~10 章）" if ca.part == "part1" else "第二部（第 1~7 章）"
                    c_stages = tuple(
                        UniversalStageInfo(
                            stage_no=st.section_no,
                            section_id=ca.area_id * 100 + st.section_no,
                            name=f"{ca.code}-{st.section_no}（关卡{st.section_no}）",
                            lv_require=ca.unlock_lv,
                            energy_cost=st.energy_cost,
                            sweepable=True,
                            star_conditions=st.star_conditions,
                        )
                        for st in ca.stages
                    )
                    areas.append(
                        UniversalAreaInfo(
                            system_key=s_key,
                            system_label=s_label,
                            sub_key=ca.part,
                            sub_label=part_label,
                            area_id=ca.area_id,
                            code=ca.code,
                            name=ca.display_name,
                            daily_limit=0,
                            cost_type="体力",
                            supports_sweep=True,
                            uses_sweep_ticket=True,
                            note="主线讨伐章节；已三星可消耗扫荡券扫荡",
                            entry_route=route,
                            stages=c_stages,
                        )
                    )
            else:
                for a_raw in sys_item.get("areas", []):
                    st_tuple = tuple(
                        UniversalStageInfo(
                            stage_no=int(s.get("stage_no", idx + 1)),
                            section_id=int(s.get("section_id", 0)),
                            name=str(s.get("name", f"关卡{idx + 1}")),
                            lv_require=int(s.get("lv_require", 1)),
                            energy_cost=int(s.get("energy_cost", 0)),
                            sweepable=bool(s.get("sweepable", False)),
                            star_conditions=tuple(str(c) for c in s.get("star_conditions", [])),
                        )
                        for idx, s in enumerate(a_raw.get("stages", []))
                    )
                    areas.append(
                        UniversalAreaInfo(
                            system_key=s_key,
                            system_label=s_label,
                            sub_key=str(a_raw.get("sub_key", "default")),
                            sub_label=str(a_raw.get("sub_label", s_label)),
                            area_id=int(a_raw["area_id"]),
                            code="",
                            name=str(a_raw.get("name", "")),
                            daily_limit=int(a_raw.get("daily_limit", 0)),
                            cost_type=str(a_raw.get("cost_type", "体力")),
                            supports_sweep=bool(a_raw.get("supports_sweep", False)),
                            uses_sweep_ticket=bool(a_raw.get("uses_sweep_ticket", False)),
                            note=str(a_raw.get("note", "")),
                            entry_route=route,
                            stages=st_tuple,
                        )
                    )

    return UniversalStageCatalog(
        systems=tuple(systems),
        areas=tuple(areas),
        crusade_catalog=crusade_cat,
    )
