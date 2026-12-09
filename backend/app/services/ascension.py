from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field

from app.config import DATA_DIR
from app.schemas.planner import (
    AscensionCalculateResponse,
    DayOfWeek,
    MaterialRequirementItem,
)

# Cumulative character EXP from Lv 1 to level i (1..90).
# Derived directly from official Genshin Impact AvatarLevelExcelConfigData:
# 1->20: 120,175 | 20->40: 578,325 | 40->50: 579,100 | 50->60: 854,125 |
# 60->70: 1,195,925 | 70->80: 1,611,875 | 80->90: 3,423,125 | 1->90: 8,362,650.
LEVEL_EXP_CUMULATIVE: dict[int, int] = {
    1: 0,
    2: 1000,
    3: 2325,
    4: 4025,
    5: 6175,
    6: 8800,
    7: 11950,
    8: 15675,
    9: 20025,
    10: 25025,
    11: 30725,
    12: 37175,
    13: 44400,
    14: 52450,
    15: 61375,
    16: 71200,
    17: 81950,
    18: 93675,
    19: 106400,
    20: 120175,
    21: 135050,
    22: 151850,
    23: 169850,
    24: 189100,
    25: 209650,
    26: 231525,
    27: 254775,
    28: 279425,
    29: 305525,
    30: 333100,
    31: 362200,
    32: 392850,
    33: 425100,
    34: 458975,
    35: 494525,
    36: 531775,
    37: 570750,
    38: 611500,
    39: 654075,
    40: 698500,
    41: 744800,
    42: 795425,
    43: 848125,
    44: 902900,
    45: 959800,
    46: 1018875,
    47: 1080150,
    48: 1143675,
    49: 1209475,
    50: 1277600,
    51: 1348075,
    52: 1424575,
    53: 1503625,
    54: 1585275,
    55: 1669550,
    56: 1756500,
    57: 1846150,
    58: 1938550,
    59: 2033725,
    60: 2131725,
    61: 2232600,
    62: 2341550,
    63: 2453600,
    64: 2568775,
    65: 2687100,
    66: 2808625,
    67: 2933400,
    68: 3061475,
    69: 3192875,
    70: 3327650,
    71: 3465825,
    72: 3614525,
    73: 3766900,
    74: 3922975,
    75: 4082800,
    76: 4246400,
    77: 4413825,
    78: 4585125,
    79: 4760350,
    80: 4939525,
    81: 5122700,
    82: 5338925,
    83: 5581950,
    84: 5855050,
    85: 6161850,
    86: 6506450,
    87: 6893400,
    88: 7327825,
    89: 7815450,
    90: 8362650,
}


@dataclass(frozen=True)
class AscensionPhaseCost:
    mora: int
    boss_drop: int
    specialty: int
    gem_sliver: int
    gem_fragment: int
    gem_chunk: int
    gem_gemstone: int
    mob_t1: int
    mob_t2: int
    mob_t3: int


ASCENSION_PHASES: dict[int, AscensionPhaseCost] = {
    1: AscensionPhaseCost(20_000, 0, 3, 1, 0, 0, 0, 3, 0, 0),
    2: AscensionPhaseCost(40_000, 2, 10, 0, 3, 0, 0, 15, 0, 0),
    3: AscensionPhaseCost(60_000, 4, 20, 0, 6, 0, 0, 0, 12, 0),
    4: AscensionPhaseCost(80_000, 8, 30, 0, 0, 3, 0, 0, 18, 0),
    5: AscensionPhaseCost(100_000, 12, 45, 0, 0, 6, 0, 0, 0, 12),
    6: AscensionPhaseCost(120_000, 20, 60, 0, 0, 0, 6, 0, 0, 24),
}


@dataclass(frozen=True)
class TalentStepCost:
    mora: int
    book_t2: int
    book_t3: int
    book_t4: int
    mob_t1: int
    mob_t2: int
    mob_t3: int
    weekly_boss: int
    crown: int


# Keyed by target talent level (step (lvl-1) -> lvl)
TALENT_STEP_COSTS: dict[int, TalentStepCost] = {
    2: TalentStepCost(12_500, 3, 0, 0, 6, 0, 0, 0, 0),
    3: TalentStepCost(17_500, 0, 2, 0, 0, 3, 0, 0, 0),
    4: TalentStepCost(25_000, 0, 4, 0, 0, 4, 0, 0, 0),
    5: TalentStepCost(30_000, 0, 6, 0, 0, 6, 0, 0, 0),
    6: TalentStepCost(37_500, 0, 9, 0, 0, 9, 0, 0, 0),
    7: TalentStepCost(120_000, 0, 0, 4, 0, 0, 4, 1, 0),
    8: TalentStepCost(260_000, 0, 0, 6, 0, 0, 6, 1, 0),
    9: TalentStepCost(450_000, 0, 0, 12, 0, 0, 9, 2, 0),
    10: TalentStepCost(700_000, 0, 0, 16, 0, 0, 12, 2, 1),
}

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def slugify(name: str) -> str:
    """Canonical SPEC slugify: lowercase, strip apostrophes, collapse non-[a-z0-9]+ to '_'."""
    cleaned = name.lower().replace("'", "").replace("’", "")
    return _NON_ALNUM_RE.sub("_", cleaned).strip("_")


class CharacterFullRecord(BaseModel):
    key: str
    name: str
    element: str
    rarity: int = Field(ge=4, le=5)
    weapon_type: str
    region: str
    talent_series: str
    talent_domain: str
    open_days: list[DayOfWeek]
    specialty_key: str
    specialty_name: str
    boss_drop_key: str | None = None
    boss_drop_name: str | None = None
    boss_key: str | None = None
    boss_name: str | None = None
    weekly_boss_key: str
    weekly_boss_name: str
    weekly_boss_domain: str
    gem_prefix: str
    talent_books: list[str]
    mob_drop_series: list[str]
    talent_mob_drop_series: list[str] | None = None
    talent_book_by_level: dict[str, str] | None = None


@lru_cache(maxsize=4)
def load_characters_full(data_dir: Path = DATA_DIR) -> list[CharacterFullRecord]:
    path = data_dir / "characters_full.json"
    if not path.exists():
        raise FileNotFoundError(f"Required static dataset file not found: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"Expected JSON array in {path}")
    return [CharacterFullRecord.model_validate(item) for item in raw]


@lru_cache(maxsize=4)
def get_characters_full_by_key(data_dir: Path = DATA_DIR) -> dict[str, CharacterFullRecord]:
    return {char.key: char for char in load_characters_full(data_dir)}


def get_character_full_or_none(
    character_key: str,
    data_dir: Path = DATA_DIR,
) -> CharacterFullRecord | None:
    return get_characters_full_by_key(data_dir).get(character_key.strip().lower())


def current_ascension_phase(level: int, current_ascended: bool) -> int:
    if level < 20:
        return 0
    if level == 20:
        return 1 if current_ascended else 0
    if level < 40:
        return 1
    if level == 40:
        return 2 if current_ascended else 1
    if level < 50:
        return 2
    if level == 50:
        return 3 if current_ascended else 2
    if level < 60:
        return 3
    if level == 60:
        return 4 if current_ascended else 3
    if level < 70:
        return 4
    if level == 70:
        return 5 if current_ascended else 4
    if level < 80:
        return 5
    if level == 80:
        return 6 if current_ascended else 5
    return 6


def target_ascension_phase(target_level: int) -> int:
    if target_level > 80:
        return 6
    if target_level > 70:
        return 5
    if target_level > 60:
        return 4
    if target_level > 50:
        return 3
    if target_level > 40:
        return 2
    if target_level > 20:
        return 1
    return 0


def required_ascension_phase_for_talent(max_talent_level: int) -> int:
    """Minimum character ascension phase required to unlock max_talent_level in Genshin Impact."""
    if max_talent_level <= 1:
        return 0
    if max_talent_level == 2:
        return 2
    if max_talent_level <= 4:
        return 3
    if max_talent_level <= 6:
        return 4
    if max_talent_level <= 8:
        return 5
    return 6


def is_domain_open_today(open_days: list[DayOfWeek], server_day: DayOfWeek) -> bool:
    return server_day == "Sunday" or server_day in open_days


def get_character_material_keys(char: CharacterFullRecord) -> set[str]:
    keys = {
        char.specialty_key,
        slugify(char.talent_books[0]),
        slugify(char.talent_books[1]),
        slugify(char.talent_books[2]),
        char.weekly_boss_key,
        "crown_of_insight",
        slugify(f"{char.gem_prefix} Sliver"),
        slugify(f"{char.gem_prefix} Fragment"),
        slugify(f"{char.gem_prefix} Chunk"),
        slugify(f"{char.gem_prefix} Gemstone"),
        slugify(char.mob_drop_series[0]),
        slugify(char.mob_drop_series[1]),
        slugify(char.mob_drop_series[2]),
        "heros_wit",
        "mora",
    }
    if char.boss_drop_key is not None:
        keys.add(char.boss_drop_key)
    if char.talent_book_by_level:
        for book_name in char.talent_book_by_level.values():
            keys.add(slugify(book_name))
    if char.talent_mob_drop_series:
        for mob_name in char.talent_mob_drop_series:
            keys.add(slugify(mob_name))
    return keys


@dataclass(frozen=True)
class ComputedAscensionMaterials:
    core_materials: list[MaterialRequirementItem]
    extra_materials: list[MaterialRequirementItem]
    estimated_resin: int
    total_mora: int
    total_exp: int


def compute_ascension_materials(
    char: CharacterFullRecord,
    *,
    current_level: int,
    current_ascended: bool,
    target_level: int,
    normal_current: int,
    normal_target: int,
    skill_current: int,
    skill_target: int,
    burst_current: int,
    burst_target: int,
    progress: dict[str, int] | None = None,
) -> ComputedAscensionMaterials:
    owned_map = progress or {}

    p_cur = current_ascension_phase(current_level, current_ascended)
    max_target_talent = max(normal_target, skill_target, burst_target)
    p_tgt = max(
        target_ascension_phase(target_level),
        required_ascension_phase_for_talent(max_target_talent),
    )

    ascension_mora = 0
    boss_drop_req = 0
    specialty_req = 0
    gem_sliver_req = 0
    gem_fragment_req = 0
    gem_chunk_req = 0
    gem_gemstone_req = 0
    mob_t1_req = 0
    mob_t2_req = 0
    mob_t3_req = 0

    for phase_idx in range(p_cur + 1, p_tgt + 1):
        phase = ASCENSION_PHASES[phase_idx]
        ascension_mora += phase.mora
        if char.boss_drop_key is not None:
            boss_drop_req += phase.boss_drop
        specialty_req += phase.specialty
        gem_sliver_req += phase.gem_sliver
        gem_fragment_req += phase.gem_fragment
        gem_chunk_req += phase.gem_chunk
        gem_gemstone_req += phase.gem_gemstone
        mob_t1_req += phase.mob_t1
        mob_t2_req += phase.mob_t2
        mob_t3_req += phase.mob_t3

    exp_needed = LEVEL_EXP_CUMULATIVE[target_level] - LEVEL_EXP_CUMULATIVE[current_level]
    heros_wit_req = math.ceil(exp_needed / 20_000) if exp_needed > 0 else 0
    exp_mora = exp_needed // 5

    talent_mora = 0
    weekly_boss_req = 0
    crown_req = 0

    # Track talent books by (book_name, category) in deterministic order so characters
    # with rotating per-level books (e.g. Traveler) emit exact step-by-step book series.
    book_reqs: dict[tuple[str, str], int] = {}
    if not char.talent_book_by_level:
        book_reqs[(char.talent_books[0], "talent_book_t2")] = 0
        book_reqs[(char.talent_books[1], "talent_book_t3")] = 0
        book_reqs[(char.talent_books[2], "talent_book_t4")] = 0

    separate_talent_mobs = (
        char.talent_mob_drop_series is not None
        and len(char.talent_mob_drop_series) == 3
        and list(char.talent_mob_drop_series) != list(char.mob_drop_series)
    )
    talent_mob_t1_req = 0
    talent_mob_t2_req = 0
    talent_mob_t3_req = 0

    for t_cur, t_tgt in (
        (normal_current, normal_target),
        (skill_current, skill_target),
        (burst_current, burst_target),
    ):
        for step_lvl in range(t_cur + 1, t_tgt + 1):
            step = TALENT_STEP_COSTS[step_lvl]
            talent_mora += step.mora
            if char.talent_book_by_level and str(step_lvl) in char.talent_book_by_level:
                step_book = char.talent_book_by_level[str(step_lvl)]
                if step.book_t2 > 0:
                    key_pair = (step_book, "talent_book_t2")
                    book_reqs[key_pair] = book_reqs.get(key_pair, 0) + step.book_t2
                if step.book_t3 > 0:
                    key_pair = (step_book, "talent_book_t3")
                    book_reqs[key_pair] = book_reqs.get(key_pair, 0) + step.book_t3
                if step.book_t4 > 0:
                    key_pair = (step_book, "talent_book_t4")
                    book_reqs[key_pair] = book_reqs.get(key_pair, 0) + step.book_t4
            else:
                if step.book_t2 > 0:
                    key_pair = (char.talent_books[0], "talent_book_t2")
                    book_reqs[key_pair] = book_reqs.get(key_pair, 0) + step.book_t2
                if step.book_t3 > 0:
                    key_pair = (char.talent_books[1], "talent_book_t3")
                    book_reqs[key_pair] = book_reqs.get(key_pair, 0) + step.book_t3
                if step.book_t4 > 0:
                    key_pair = (char.talent_books[2], "talent_book_t4")
                    book_reqs[key_pair] = book_reqs.get(key_pair, 0) + step.book_t4

            if separate_talent_mobs:
                talent_mob_t1_req += step.mob_t1
                talent_mob_t2_req += step.mob_t2
                talent_mob_t3_req += step.mob_t3
            else:
                mob_t1_req += step.mob_t1
                mob_t2_req += step.mob_t2
                mob_t3_req += step.mob_t3
            weekly_boss_req += step.weekly_boss
            crown_req += step.crown

    # If a character uses per-level rotating books and has owned progress for books not in
    # the active step range, include them cleanly so progress is never dropped.
    if char.talent_book_by_level:
        for lvl_str, b_name in sorted(
            char.talent_book_by_level.items(), key=lambda kv: int(kv[0])
        ):
            lvl_int = int(lvl_str)
            cat = (
                "talent_book_t2"
                if lvl_int == 2
                else ("talent_book_t3" if lvl_int <= 6 else "talent_book_t4")
            )
            owned_book = max(0, int(owned_map.get(slugify(b_name), 0)))
            if (b_name, cat) not in book_reqs and owned_book > 0:
                book_reqs[(b_name, cat)] = 0

    total_mora = ascension_mora + exp_mora + talent_mora

    core_specs: list[tuple[str, str, str, int, str | None]] = [
        (
            char.specialty_key,
            char.specialty_name,
            "local_specialty",
            specialty_req,
            char.specialty_key,
        ),
    ]
    if char.boss_drop_key is not None and char.boss_drop_name is not None:
        core_specs.append(
            (
                char.boss_drop_key,
                char.boss_drop_name,
                "world_boss",
                boss_drop_req,
                char.boss_drop_key,
            )
        )
    for (book_name, book_cat), book_qty in book_reqs.items():
        core_specs.append((slugify(book_name), book_name, book_cat, book_qty, None))
    core_specs.extend(
        [
            (
                char.weekly_boss_key,
                char.weekly_boss_name,
                "weekly_boss",
                weekly_boss_req,
                None,
            ),
            (
                "crown_of_insight",
                "Crown of Insight",
                "crown",
                crown_req,
                None,
            ),
        ]
    )

    core_materials: list[MaterialRequirementItem] = []
    for key, name, category, req, map_key in core_specs:
        owned = max(0, int(owned_map.get(key, 0)))
        if req == 0 and owned == 0:
            continue
        core_materials.append(
            MaterialRequirementItem(
                key=key,
                name=name,
                category=category,  # type: ignore[arg-type]
                tier="core",
                required=req,
                owned=owned,
                map_material_key=map_key,
            )
        )

    extra_specs: list[tuple[str, str, str, int]] = [
        (
            slugify(f"{char.gem_prefix} Sliver"),
            f"{char.gem_prefix} Sliver",
            "gem_sliver",
            gem_sliver_req,
        ),
        (
            slugify(f"{char.gem_prefix} Fragment"),
            f"{char.gem_prefix} Fragment",
            "gem_fragment",
            gem_fragment_req,
        ),
        (
            slugify(f"{char.gem_prefix} Chunk"),
            f"{char.gem_prefix} Chunk",
            "gem_chunk",
            gem_chunk_req,
        ),
        (
            slugify(f"{char.gem_prefix} Gemstone"),
            f"{char.gem_prefix} Gemstone",
            "gem_gemstone",
            gem_gemstone_req,
        ),
        (
            slugify(char.mob_drop_series[0]),
            char.mob_drop_series[0],
            "mob_t1",
            mob_t1_req,
        ),
        (
            slugify(char.mob_drop_series[1]),
            char.mob_drop_series[1],
            "mob_t2",
            mob_t2_req,
        ),
        (
            slugify(char.mob_drop_series[2]),
            char.mob_drop_series[2],
            "mob_t3",
            mob_t3_req,
        ),
    ]
    if separate_talent_mobs and char.talent_mob_drop_series is not None:
        extra_specs.extend(
            [
                (
                    slugify(char.talent_mob_drop_series[0]),
                    char.talent_mob_drop_series[0],
                    "mob_t1",
                    talent_mob_t1_req,
                ),
                (
                    slugify(char.talent_mob_drop_series[1]),
                    char.talent_mob_drop_series[1],
                    "mob_t2",
                    talent_mob_t2_req,
                ),
                (
                    slugify(char.talent_mob_drop_series[2]),
                    char.talent_mob_drop_series[2],
                    "mob_t3",
                    talent_mob_t3_req,
                ),
            ]
        )
    extra_specs.extend(
        [
            (
                "heros_wit",
                "Hero's Wit",
                "exp_wit",
                heros_wit_req,
            ),
            (
                "mora",
                "Mora",
                "mora",
                total_mora,
            ),
        ]
    )

    extra_materials: list[MaterialRequirementItem] = []
    for key, name, category, req in extra_specs:
        owned = max(0, int(owned_map.get(key, 0)))
        if req == 0 and owned == 0:
            continue
        extra_materials.append(
            MaterialRequirementItem(
                key=key,
                name=name,
                category=category,  # type: ignore[arg-type]
                tier="extra",
                required=req,
                owned=owned,
                map_material_key=None,
            )
        )

    # Deterministic resin estimate (SPEC §5.4)
    rem_boss = (
        max(0, boss_drop_req - max(0, int(owned_map.get(char.boss_drop_key, 0))))
        if char.boss_drop_key is not None
        else 0
    )
    boss_resin = math.ceil(rem_boss / 2.5) * 40 if rem_boss > 0 else 0

    t2_equiv = 0
    for (book_name, book_cat), book_qty in book_reqs.items():
        rem_b = max(0, book_qty - max(0, int(owned_map.get(slugify(book_name), 0))))
        if book_cat == "talent_book_t2":
            t2_equiv += rem_b
        elif book_cat == "talent_book_t3":
            t2_equiv += 3 * rem_b
        elif book_cat == "talent_book_t4":
            t2_equiv += 9 * rem_b
    book_runs = math.ceil(t2_equiv / 9.0) if t2_equiv > 0 else 0
    book_resin = book_runs * 20

    rem_weekly = max(0, weekly_boss_req - max(0, int(owned_map.get(char.weekly_boss_key, 0))))
    weekly_resin = math.ceil(rem_weekly / 2.4) * 30 if rem_weekly > 0 else 0

    estimated_resin = boss_resin + book_resin + weekly_resin

    return ComputedAscensionMaterials(
        core_materials=core_materials,
        extra_materials=extra_materials,
        estimated_resin=estimated_resin,
        total_mora=total_mora,
        total_exp=exp_needed,
    )


def build_calculate_response(
    char: CharacterFullRecord,
    *,
    server_day: DayOfWeek,
    current_level: int,
    current_ascended: bool,
    target_level: int,
    normal_current: int,
    normal_target: int,
    skill_current: int,
    skill_target: int,
    burst_current: int,
    burst_target: int,
) -> AscensionCalculateResponse:
    computed = compute_ascension_materials(
        char,
        current_level=current_level,
        current_ascended=current_ascended,
        target_level=target_level,
        normal_current=normal_current,
        normal_target=normal_target,
        skill_current=skill_current,
        skill_target=skill_target,
        burst_current=burst_current,
        burst_target=burst_target,
    )
    return AscensionCalculateResponse(
        character_key=char.key,
        character_name=char.name,
        element=char.element,
        rarity=char.rarity,
        region=char.region,
        talent_series=char.talent_series,
        talent_domain=char.talent_domain,
        open_days=char.open_days,
        open_today=is_domain_open_today(char.open_days, server_day),
        current_level=current_level,
        current_ascended=current_ascended,
        target_level=target_level,
        normal_current=normal_current,
        normal_target=normal_target,
        skill_current=skill_current,
        skill_target=skill_target,
        burst_current=burst_current,
        burst_target=burst_target,
        core_materials=computed.core_materials,
        extra_materials=computed.extra_materials,
        estimated_resin=computed.estimated_resin,
        total_mora=computed.total_mora,
        total_exp=computed.total_exp,
    )
