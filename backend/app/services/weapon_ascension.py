from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.config import DATA_DIR
from app.schemas.planner import (
    DayOfWeek,
    MaterialRequirementItem,
    WeaponCalculateResponse,
    WeaponType,
    normalize_weapon_ascended,
    weapon_ascension_phase,
)
from app.services.ascension import is_domain_open_today, slugify

# Cumulative weapon EXP from Lv 1 to level i (1..90).
# Derived directly from official Genshin Impact WeaponLevelExcelConfigData:
# 4★: 1->20: 81,000 | 20->40: 415,125 | 40->50: 418,725 | 50->60: 618,400 |
#     60->70: 866,050 | 70->80: 1,166,875 | 80->90: 2,476,475 | 1->90: 6,042,650.
WEAPON_4_EXP_CUMULATIVE: dict[int, int] = {
    1: 0,
    2: 400,
    3: 1025,
    4: 1925,
    5: 3125,
    6: 4675,
    7: 6625,
    8: 8975,
    9: 11775,
    10: 15075,
    11: 18875,
    12: 23225,
    13: 28150,
    14: 33675,
    15: 39825,
    16: 46625,
    17: 54125,
    18: 62325,
    19: 71275,
    20: 81000,
    21: 91500,
    22: 103400,
    23: 116175,
    24: 129875,
    25: 144525,
    26: 160150,
    27: 176775,
    28: 194425,
    29: 213125,
    30: 232900,
    31: 253800,
    32: 275825,
    33: 299025,
    34: 323400,
    35: 349000,
    36: 375825,
    37: 403925,
    38: 433325,
    39: 464050,
    40: 496125,
    41: 529550,
    42: 566125,
    43: 604200,
    44: 643800,
    45: 684950,
    46: 727675,
    47: 772000,
    48: 817950,
    49: 865550,
    50: 914850,
    51: 965850,
    52: 1021225,
    53: 1078450,
    54: 1137550,
    55: 1198575,
    56: 1261525,
    57: 1326450,
    58: 1393350,
    59: 1462275,
    60: 1533250,
    61: 1606300,
    62: 1685200,
    63: 1766325,
    64: 1849725,
    65: 1935425,
    66: 2023450,
    67: 2113825,
    68: 2206575,
    69: 2301725,
    70: 2399300,
    71: 2499350,
    72: 2607025,
    73: 2717350,
    74: 2830350,
    75: 2946050,
    76: 3064475,
    77: 3185675,
    78: 3309675,
    79: 3436500,
    80: 3566175,
    81: 3698750,
    82: 3855225,
    83: 4031100,
    84: 4228700,
    85: 4450675,
    86: 4699975,
    87: 4979925,
    88: 5294175,
    89: 5646875,
    90: 6042650,
}

# 5★: 1->20: 121,550 | 20->40: 622,800 | 40->50: 628,150 | 50->60: 927,675 |
#     60->70: 1,299,125 | 70->80: 1,750,375 | 80->90: 3,714,775 | 1->90: 9,064,450.
WEAPON_5_EXP_CUMULATIVE: dict[int, int] = {
    1: 0,
    2: 600,
    3: 1550,
    4: 2900,
    5: 4700,
    6: 7025,
    7: 9950,
    8: 13475,
    9: 17675,
    10: 22625,
    11: 28325,
    12: 34850,
    13: 42250,
    14: 50550,
    15: 59775,
    16: 69975,
    17: 81225,
    18: 93525,
    19: 106950,
    20: 121550,
    21: 137300,
    22: 155150,
    23: 174325,
    24: 194875,
    25: 216850,
    26: 240300,
    27: 265250,
    28: 291725,
    29: 319775,
    30: 349450,
    31: 380800,
    32: 413850,
    33: 448650,
    34: 485225,
    35: 523625,
    36: 563875,
    37: 606025,
    38: 650125,
    39: 696225,
    40: 744350,
    41: 794500,
    42: 849375,
    43: 906500,
    44: 965900,
    45: 1027625,
    46: 1091725,
    47: 1158225,
    48: 1227150,
    49: 1298550,
    50: 1372500,
    51: 1449000,
    52: 1532075,
    53: 1617925,
    54: 1706575,
    55: 1798125,
    56: 1892550,
    57: 1989950,
    58: 2090300,
    59: 2193700,
    60: 2300175,
    61: 2409750,
    62: 2528100,
    63: 2649800,
    64: 2774900,
    65: 2903450,
    66: 3035500,
    67: 3171075,
    68: 3310200,
    69: 3452925,
    70: 3599300,
    71: 3749375,
    72: 3910900,
    73: 4076400,
    74: 4245900,
    75: 4419450,
    76: 4597100,
    77: 4778900,
    78: 4964900,
    79: 5155150,
    80: 5349675,
    81: 5548550,
    82: 5783275,
    83: 6047100,
    84: 6343500,
    85: 6676475,
    86: 7050425,
    87: 7470350,
    88: 7941725,
    89: 8470775,
    90: 9064450,
}


@dataclass(frozen=True)
class WeaponAscensionPhaseCost:
    mora: int
    domain_t2: int
    domain_t3: int
    domain_t4: int
    domain_t5: int
    elite_t2: int
    elite_t3: int
    elite_t4: int
    common_t1: int
    common_t2: int
    common_t3: int


WEAPON_4_ASCENSION_PHASES: dict[int, WeaponAscensionPhaseCost] = {
    1: WeaponAscensionPhaseCost(5_000, 3, 0, 0, 0, 3, 0, 0, 2, 0, 0),
    2: WeaponAscensionPhaseCost(15_000, 0, 3, 0, 0, 12, 0, 0, 8, 0, 0),
    3: WeaponAscensionPhaseCost(20_000, 0, 6, 0, 0, 0, 6, 0, 0, 6, 0),
    4: WeaponAscensionPhaseCost(30_000, 0, 0, 3, 0, 0, 12, 0, 0, 9, 0),
    5: WeaponAscensionPhaseCost(35_000, 0, 0, 6, 0, 0, 0, 9, 0, 0, 6),
    6: WeaponAscensionPhaseCost(45_000, 0, 0, 0, 4, 0, 0, 18, 0, 0, 12),
}

WEAPON_5_ASCENSION_PHASES: dict[int, WeaponAscensionPhaseCost] = {
    1: WeaponAscensionPhaseCost(10_000, 5, 0, 0, 0, 5, 0, 0, 3, 0, 0),
    2: WeaponAscensionPhaseCost(20_000, 0, 5, 0, 0, 18, 0, 0, 12, 0, 0),
    3: WeaponAscensionPhaseCost(30_000, 0, 9, 0, 0, 0, 9, 0, 0, 9, 0),
    4: WeaponAscensionPhaseCost(45_000, 0, 0, 5, 0, 0, 18, 0, 0, 14, 0),
    5: WeaponAscensionPhaseCost(55_000, 0, 0, 9, 0, 0, 0, 14, 0, 0, 9),
    6: WeaponAscensionPhaseCost(65_000, 0, 0, 0, 6, 0, 0, 27, 0, 0, 18),
}


class WeaponFullRecord(BaseModel):
    key: str
    name: str
    rarity: Literal[4, 5]
    weapon_type: WeaponType
    material_series: str
    domain_name: str
    domain_region: str
    open_days: list[DayOfWeek]
    domain_materials: list[str] = Field(min_length=4, max_length=4)
    elite_materials: list[str] = Field(min_length=3, max_length=3)
    common_materials: list[str] = Field(min_length=3, max_length=3)
    substat: str | None = None


@lru_cache(maxsize=4)
def load_weapons_full(data_dir: Path = DATA_DIR) -> list[WeaponFullRecord]:
    path = data_dir / "weapons_full.json"
    if not path.exists():
        raise FileNotFoundError(f"Required static dataset file not found: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"Expected JSON array in {path}")
    return [WeaponFullRecord.model_validate(item) for item in raw]


@lru_cache(maxsize=4)
def get_weapons_full_by_key(data_dir: Path = DATA_DIR) -> dict[str, WeaponFullRecord]:
    return {weapon.key: weapon for weapon in load_weapons_full(data_dir)}


def get_weapon_full_or_none(
    weapon_key: str,
    data_dir: Path = DATA_DIR,
) -> WeaponFullRecord | None:
    return get_weapons_full_by_key(data_dir).get(weapon_key.strip().lower())


def get_weapon_by_name_or_slug(
    name_or_key: str,
    data_dir: Path = DATA_DIR,
) -> WeaponFullRecord | None:
    cleaned = name_or_key.strip()
    if not cleaned:
        return None
    by_key = get_weapons_full_by_key(data_dir)
    direct = by_key.get(cleaned.lower())
    if direct is not None:
        return direct
    return by_key.get(slugify(cleaned))


def get_weapon_material_keys(weapon: WeaponFullRecord) -> set[str]:
    keys = {slugify(name) for name in weapon.domain_materials}
    keys.update(slugify(name) for name in weapon.elite_materials)
    keys.update(slugify(name) for name in weapon.common_materials)
    keys.add("mystic_enhancement_ore")
    keys.add("mora")
    return keys


@dataclass(frozen=True)
class ComputedWeaponAscensionMaterials:
    core_materials: list[MaterialRequirementItem]
    extra_materials: list[MaterialRequirementItem]
    estimated_resin: int
    total_mora: int
    total_exp: int
    mystic_ores_required: int


def compute_weapon_ascension_materials(
    weapon: WeaponFullRecord,
    *,
    current_level: int,
    current_ascended: bool,
    target_level: int,
    target_ascended: bool = False,
    progress: dict[str, int] | None = None,
) -> ComputedWeaponAscensionMaterials:
    owned_map = progress or {}

    norm_cur = normalize_weapon_ascended(current_level, current_ascended)
    norm_tgt = normalize_weapon_ascended(target_level, target_ascended)
    p_cur = weapon_ascension_phase(current_level, norm_cur)
    p_tgt = weapon_ascension_phase(target_level, norm_tgt)

    phases = WEAPON_5_ASCENSION_PHASES if weapon.rarity == 5 else WEAPON_4_ASCENSION_PHASES

    ascension_mora = 0
    domain_t2_req = 0
    domain_t3_req = 0
    domain_t4_req = 0
    domain_t5_req = 0
    elite_t2_req = 0
    elite_t3_req = 0
    elite_t4_req = 0
    common_t1_req = 0
    common_t2_req = 0
    common_t3_req = 0

    for phase_idx in range(p_cur + 1, p_tgt + 1):
        phase = phases[phase_idx]
        ascension_mora += phase.mora
        domain_t2_req += phase.domain_t2
        domain_t3_req += phase.domain_t3
        domain_t4_req += phase.domain_t4
        domain_t5_req += phase.domain_t5
        elite_t2_req += phase.elite_t2
        elite_t3_req += phase.elite_t3
        elite_t4_req += phase.elite_t4
        common_t1_req += phase.common_t1
        common_t2_req += phase.common_t2
        common_t3_req += phase.common_t3

    exp_table = WEAPON_5_EXP_CUMULATIVE if weapon.rarity == 5 else WEAPON_4_EXP_CUMULATIVE
    exp_needed = max(0, exp_table[target_level] - exp_table[current_level])
    mystic_ores_required = math.ceil(exp_needed / 10_000) if exp_needed > 0 else 0
    exp_mora = exp_needed // 10
    total_mora = ascension_mora + exp_mora

    domain_specs = [
        (
            slugify(weapon.domain_materials[0]),
            weapon.domain_materials[0],
            "weapon_domain_t2",
            domain_t2_req,
        ),
        (
            slugify(weapon.domain_materials[1]),
            weapon.domain_materials[1],
            "weapon_domain_t3",
            domain_t3_req,
        ),
        (
            slugify(weapon.domain_materials[2]),
            weapon.domain_materials[2],
            "weapon_domain_t4",
            domain_t4_req,
        ),
        (
            slugify(weapon.domain_materials[3]),
            weapon.domain_materials[3],
            "weapon_domain_t5",
            domain_t5_req,
        ),
    ]

    core_materials: list[MaterialRequirementItem] = []
    for key, name, category, req in domain_specs:
        owned = max(0, int(owned_map.get(key, 0)))
        core_materials.append(
            MaterialRequirementItem(
                key=key,
                name=name,
                category=category,  # type: ignore[arg-type]
                tier="core",
                required=req,
                owned=owned,
                map_material_key=None,
            )
        )

    extra_specs = [
        (slugify(weapon.elite_materials[0]), weapon.elite_materials[0], "elite_t2", elite_t2_req),
        (slugify(weapon.elite_materials[1]), weapon.elite_materials[1], "elite_t3", elite_t3_req),
        (slugify(weapon.elite_materials[2]), weapon.elite_materials[2], "elite_t4", elite_t4_req),
        (slugify(weapon.common_materials[0]), weapon.common_materials[0], "mob_t1", common_t1_req),
        (slugify(weapon.common_materials[1]), weapon.common_materials[1], "mob_t2", common_t2_req),
        (slugify(weapon.common_materials[2]), weapon.common_materials[2], "mob_t3", common_t3_req),
        (
            "mystic_enhancement_ore",
            "Mystic Enhancement Ore",
            "weapon_exp_ore",
            mystic_ores_required,
        ),
        ("mora", "Mora", "mora", total_mora),
    ]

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

    # Deterministic Resin estimate (SPEC §5.4): 12.0 T2-equivalents per 20-Resin domain run
    def _rem(mat_name: str, req: int) -> int:
        return max(0, req - max(0, int(owned_map.get(slugify(mat_name), 0))))

    rem_t2 = _rem(weapon.domain_materials[0], domain_t2_req)
    rem_t3 = _rem(weapon.domain_materials[1], domain_t3_req)
    rem_t4 = _rem(weapon.domain_materials[2], domain_t4_req)
    rem_t5 = _rem(weapon.domain_materials[3], domain_t5_req)
    t2_equiv = rem_t2 + 3 * rem_t3 + 9 * rem_t4 + 27 * rem_t5
    domain_runs = math.ceil(t2_equiv / 12.0) if t2_equiv > 0 else 0
    estimated_resin = domain_runs * 20

    return ComputedWeaponAscensionMaterials(
        core_materials=core_materials,
        extra_materials=extra_materials,
        estimated_resin=estimated_resin,
        total_mora=total_mora,
        total_exp=exp_needed,
        mystic_ores_required=mystic_ores_required,
    )


def build_weapon_calculate_response(
    weapon: WeaponFullRecord,
    *,
    server_day: DayOfWeek,
    current_level: int,
    current_ascended: bool,
    target_level: int,
    target_ascended: bool = False,
) -> WeaponCalculateResponse:
    norm_cur = normalize_weapon_ascended(current_level, current_ascended)
    norm_tgt = normalize_weapon_ascended(target_level, target_ascended)
    computed = compute_weapon_ascension_materials(
        weapon,
        current_level=current_level,
        current_ascended=norm_cur,
        target_level=target_level,
        target_ascended=norm_tgt,
    )
    return WeaponCalculateResponse(
        weapon_key=weapon.key,
        weapon_name=weapon.name,
        weapon_type=weapon.weapon_type,
        rarity=weapon.rarity,
        material_series=weapon.material_series,
        domain_name=weapon.domain_name,
        domain_region=weapon.domain_region,
        open_days=weapon.open_days,
        open_today=is_domain_open_today(weapon.open_days, server_day),
        current_level=current_level,
        current_ascended=norm_cur,
        target_level=target_level,
        target_ascended=norm_tgt,
        core_materials=computed.core_materials,
        extra_materials=computed.extra_materials,
        estimated_resin=computed.estimated_resin,
        total_mora=computed.total_mora,
        total_exp=computed.total_exp,
        mystic_ores_required=computed.mystic_ores_required,
    )
