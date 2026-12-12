from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from cherrytale_auto import app_paths

from .safety import normalize_text


@dataclass(frozen=True)
class HeroAttributeInfo:
    """Verified static metadata for a playable hero (from decompiled `RoleInfoData` + `DataRelative`)."""

    name: str
    element: str  # 火 / 土 / 风 / 水 / 光 / 暗 / 无
    attack_type: str  # 物攻 / 魔攻
    job: str  # 镇守 / 冲锋 / 精准 / 应援 / 轰炸


@dataclass(frozen=True)
class CrusadeStageInfo:
    """Verified static metadata for a single Crusade stage (`StageSectionData`)."""

    section_no: int
    energy_cost: int
    suggest_cp: int
    star_conditions: tuple[str, ...]


@dataclass(frozen=True)
class CrusadeAreaInfo:
    """Verified static metadata for a Crusade small-chapter (`StageAreaData`)."""

    area_id: int
    part: str  # "part1" | "part2"
    chapter_no: int
    sub_no: int
    code: str  # e.g. "2-6" or "1-1"
    title: str  # e.g. "隐藏之力" or "「通道」"
    display_name: str  # e.g. "第一部 2-6 隐藏之力"
    unlock_lv: int
    stage_count: int
    star_chests: tuple[int, ...]
    stages: tuple[CrusadeStageInfo, ...]

    @property
    def required_elements(self) -> tuple[str, ...]:
        elems: list[str] = []
        for st in self.stages:
            for cond in st.star_conditions:
                for el in ("火", "土", "风", "水", "光", "暗", "无"):
                    if f"{el}系" in cond.replace(" ", "") or f"{el}属性" in cond.replace(" ", ""):
                        if el not in elems:
                            elems.append(el)
        return tuple(elems)


class CrusadeCatalog:
    """Lookup index over decompiled Cherry Tale Crusade stages (90 areas, 537 stages) & 300 heroes."""

    def __init__(
        self,
        *,
        part2_min_unlock_lv: int = 40,
        areas: tuple[CrusadeAreaInfo, ...] = (),
        heroes: dict[str, HeroAttributeInfo] | None = None,
    ) -> None:
        self.part2_min_unlock_lv = part2_min_unlock_lv
        self.areas = areas
        self.heroes: dict[str, HeroAttributeInfo] = dict(heroes or {})
        self._norm_hero_map: dict[str, HeroAttributeInfo] = {
            normalize_text(name): info
            for name, info in self.heroes.items()
            if len(normalize_text(name)) >= 2
        }

    def find_area(self, query: str) -> CrusadeAreaInfo | None:
        """Resolve an area by display name, `第一部 2-6`, `第二部 1-1`, `2-6`, or title substring."""
        q = query.strip()
        if not q:
            return None
        q_norm = normalize_text(q)
        want_part: str | None = None
        if "第二部" in q or q.startswith("2-1-") or q.startswith("2-2-") or q.startswith("2-3-"):
            want_part = "part2"
        elif "第一部" in q:
            want_part = "part1"

        # 1. Exact display_name or code match
        for a in self.areas:
            if want_part and a.part != want_part:
                continue
            if q == a.display_name or q == a.code or q_norm == normalize_text(a.display_name):
                return a

        # 2. Code + optional part prefix match (e.g. "第一部 3-6" or "2-6")
        stripped_code = q.replace("第一部", "").replace("第二部", "").strip().split()[0]
        for a in self.areas:
            if want_part and a.part != want_part:
                continue
            if a.code == stripped_code:
                return a

        # 3. Title substring match
        for a in self.areas:
            if want_part and a.part != want_part:
                continue
            if a.title and normalize_text(a.title) and normalize_text(a.title) in q_norm:
                return a
        return None

    def area_order_index(self, area: CrusadeAreaInfo) -> int:
        for idx, item in enumerate(self.areas):
            if item.area_id == area.area_id:
                return idx
        return -1

    def parse_area_spec(self, spec: str) -> tuple[CrusadeAreaInfo, ...]:
        """Parse a single target or BAAS-style comma/range task list (e.g. `'3-6'`, `'1-2..2-6'`, `'1-4, 2-6'`)."""
        raw = spec.strip()
        if not raw:
            return ()
        import re

        default_part = "part2" if "第二部" in raw else ("part1" if "第一部" in raw else "")
        results: list[CrusadeAreaInfo] = []
        seen_ids: set[int] = set()

        for token in re.split(r"[,，;；]+", raw):
            tok = token.strip()
            if not tok:
                continue
            if default_part and "第一部" not in tok and "第二部" not in tok:
                prefix = "第二部 " if default_part == "part2" else "第一部 "
            else:
                prefix = ""

            range_parts = re.split(r"\.\.|~|～", tok, maxsplit=1)
            if len(range_parts) == 2:
                left_q = range_parts[0].strip()
                right_q = range_parts[1].strip()
                if prefix and "第一部" not in left_q and "第二部" not in left_q:
                    left_q = prefix + left_q
                if "第一部" not in right_q and "第二部" not in right_q:
                    inferred = (
                        "第二部 "
                        if "第二部" in left_q
                        else ("第一部 " if "第一部" in left_q else prefix)
                    )
                    right_q = inferred + right_q
                a_start = self.find_area(left_q)
                a_end = self.find_area(right_q)
                if a_start is not None and a_end is not None:
                    i0 = self.area_order_index(a_start)
                    i1 = self.area_order_index(a_end)
                    if 0 <= i0 <= i1:
                        for item in self.areas[i0 : i1 + 1]:
                            if item.area_id not in seen_ids:
                                seen_ids.add(item.area_id)
                                results.append(item)
                    continue

            q = (prefix + tok) if (prefix and "第一部" not in tok and "第二部" not in tok) else tok
            matched = self.find_area(q)
            if matched is not None and matched.area_id not in seen_ids:
                seen_ids.add(matched.area_id)
                results.append(matched)

        return tuple(results)

    def match_screen_stage_to_area(
        self, stage_title_text: str, current_part_zh: str = ""
    ) -> tuple[CrusadeAreaInfo | None, int]:
        """Match an OCR stage header like `'2-6隐藏之力关卡2'` to `(CrusadeAreaInfo, stage_no)`."""
        if not stage_title_text:
            return None, 0
        norm = normalize_text(stage_title_text)
        want_part = "part2" if "第二部" in current_part_zh else ("part1" if "第一部" in current_part_zh else "")

        import re

        stage_no = 0
        m_st = re.search(r"关卡(\d+)", norm)
        if m_st:
            stage_no = int(m_st.group(1))

        # Prefer matching both code AND title first (disambiguates Part 1 `1-1` vs Part 2 `1-1`)
        for a in self.areas:
            if want_part and a.part != want_part:
                continue
            t_norm = normalize_text(a.title)
            c_compact = a.code.replace("-", "")
            if t_norm and t_norm in norm:
                return a, stage_no
            if a.code in stage_title_text and (not t_norm or t_norm[:2] in norm):
                return a, stage_no
            if c_compact and stage_title_text.startswith(a.code):
                return a, stage_no
        return None, stage_no

    def lookup_hero(self, text: str) -> HeroAttributeInfo | None:
        """Resolve an on-screen hero label (including `'仙度瑞拉+2'` or `'Lv.26 米娅+3'`) to catalog entry."""
        norm = normalize_text(text)
        if not norm:
            return None
        if norm in self._norm_hero_map:
            return self._norm_hero_map[norm]

        import re

        cleaned = re.sub(r"^(?:lv\.?\s*\d+|等级\s*\d+)", "", norm).strip()
        cleaned = re.sub(r"[\+＋十t]\d+$", "", cleaned).strip()
        if cleaned and cleaned in self._norm_hero_map:
            return self._norm_hero_map[cleaned]
        return None

    def extract_named_hero_from_condition(self, condition_text: str) -> HeroAttributeInfo | None:
        """Detect `StageStarConditionData` `conditionType=40` (`队伍中有 <特定英雄名>`)."""
        norm = normalize_text(condition_text)
        if "队伍中有" not in norm or any(k in norm for k in ("系英雄", "属性", "类型", "型的英雄")):
            return None
        after = norm.split("队伍中有", 1)[1].strip()
        if not after:
            return None
        if after in self._norm_hero_map:
            return self._norm_hero_map[after]
        for h_norm, info in sorted(self._norm_hero_map.items(), key=lambda kv: len(kv[0]), reverse=True):
            if len(h_norm) >= 2 and h_norm in after:
                return info
        return None


def _default_configs_dir() -> Path:
    return app_paths.configs_dir()


def load_crusade_catalog(configs_dir: Path | None = None) -> CrusadeCatalog:
    """Load verified Crusade stage index & hero attribute table from `configs/`."""
    base = configs_dir or _default_configs_dir()
    stage_path = base / "crusade_stage_index.json"
    hero_path = base / "hero_attributes_zhcn.json"

    part2_lv = 40
    areas: list[CrusadeAreaInfo] = []
    if stage_path.is_file():
        raw_stage = json.loads(stage_path.read_text(encoding="utf-8"))
        part2_lv = int(raw_stage.get("part2_min_unlock_lv", 40))
        for item in raw_stage.get("areas", []):
            st_list = tuple(
                CrusadeStageInfo(
                    section_no=int(s.get("section_no", i + 1)),
                    energy_cost=int(s.get("energy_cost", 6)),
                    suggest_cp=int(s.get("suggest_cp", 0)),
                    star_conditions=tuple(str(c) for c in s.get("star_conditions", [])),
                )
                for i, s in enumerate(item.get("stages", []))
            )
            areas.append(
                CrusadeAreaInfo(
                    area_id=int(item["area_id"]),
                    part=str(item.get("part", "part1")),
                    chapter_no=int(item.get("chapter_no", 1)),
                    sub_no=int(item.get("sub_no", 1)),
                    code=str(item.get("code", "")),
                    title=str(item.get("title", "")),
                    display_name=str(item.get("display_name", "")),
                    unlock_lv=int(item.get("unlock_lv", 1)),
                    stage_count=int(item.get("stage_count", len(st_list) or 6)),
                    star_chests=tuple(int(x) for x in item.get("star_chests", (6, 12, 18))),
                    stages=st_list,
                )
            )

    heroes: dict[str, HeroAttributeInfo] = {}
    if hero_path.is_file():
        raw_hero = json.loads(hero_path.read_text(encoding="utf-8"))
        for name, h in raw_hero.get("heroes", {}).items():
            heroes[str(name)] = HeroAttributeInfo(
                name=str(name),
                element=str(h.get("element", "")),
                attack_type=str(h.get("attack_type", "")),
                job=str(h.get("job", "")),
            )

    return CrusadeCatalog(
        part2_min_unlock_lv=part2_lv,
        areas=tuple(areas),
        heroes=heroes,
    )
