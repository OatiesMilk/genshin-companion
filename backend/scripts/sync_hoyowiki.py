from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent
APP_DIR = BACKEND_DIR / "app"
DATA_DIR = APP_DIR / "data"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.good_export import canonicalize_set_name  # noqa: E402

HOYOWIKI_LIST_URL = "https://sg-wiki-api.hoyolab.com/hoyowiki/genshin/wapi/get_entry_page_list"
HOYOWIKI_DETAIL_URL = "https://sg-wiki-api-static.hoyolab.com/hoyowiki/genshin/wapi/entry_page"

DEFAULT_CHARACTERS_PATH = DATA_DIR / "characters_full.json"
DEFAULT_WEAPONS_PATH = DATA_DIR / "weapons_full.json"
DEFAULT_DOMAINS_PATH = DATA_DIR / "domains.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "x-rpc-language": "en-us",
    "Referer": "https://wiki.hoyolab.com/",
    "Origin": "https://wiki.hoyolab.com",
    "Content-Type": "application/json",
}

_EXCLUDED_CHARACTER_PREFIXES = ("Traveler",)
_EXCLUDED_CHARACTER_NAMES = {"manekin", "manekina"}
_GEM_SUFFIXES = (" Sliver", " Fragment", " Chunk", " Gemstone")
_GEM_BY_ELEMENT: dict[str, str] = {
    "Pyro": "Agnidus Agate",
    "Hydro": "Varunada Lazurite",
    "Electro": "Vajrada Amethyst",
    "Cryo": "Shivada Jade",
    "Anemo": "Vayuda Turquoise",
    "Geo": "Prithiva Topaz",
    "Dendro": "Nagadus Emerald",
}
_WEAPON_SUBSTAT_MAP: dict[str, str] = {
    "ATK Percentage": "ATK%",
    "HP Percentage": "HP%",
    "DEF Percentage": "DEF%",
    "Energy Recharge": "Energy Recharge",
    "Elemental Mastery": "Elemental Mastery",
    "CRIT Rate": "CRIT Rate",
    "CRIT DMG": "CRIT DMG",
    "Physical DMG Bonus": "Physical DMG Bonus",
}
_KNOWN_BOSS_BY_DROP: dict[str, tuple[str, str]] = {
    "Damaged Flint": ("chimeric_shellspinner", "Chimeric Shellspinner"),
}
_KNOWN_WEEKLY_DOMAIN_BY_DROP: dict[str, str] = {
    "Effulgent Illusion's Crown": "Matrix of Eternally Transcendent Algorithms",
    "Effulgent Illusion's Essence": "Matrix of Eternally Transcendent Algorithms",
    "Effulgent Illusion's Armor": "Matrix of Eternally Transcendent Algorithms",
}


def normalize_display_name(name: str) -> str:
    """Normalize curly quotes/wrapping double-quotes so wiki names match local datasets."""
    cleaned = name.strip().replace("\u2019", "'").replace("\u2018", "'")
    if len(cleaned) >= 2 and cleaned.startswith('"') and cleaned.endswith('"'):
        cleaned = cleaned[1:-1].strip()
    return cleaned


def slugify_key(name: str) -> str:
    """Convert an English Genshin entity/material name to a snake_case planner key."""
    normalized = normalize_display_name(name).lower().replace("'", "")
    return re.sub(r"[^a-z0-9]+", "_", normalized).strip("_")


def extract_material_names(obj: Any) -> list[str]:
    """Walk HoYoWiki component JSON and return unique material names in traversal order."""
    out: list[str] = []

    def _walk(node: Any) -> None:
        if isinstance(node, str):
            for match in re.finditer(r"\$(\[.*?\])\$", node):
                try:
                    items = json.loads(match.group(1))
                except json.JSONDecodeError:
                    continue
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    raw_name = item.get("nickname") or item.get("name")
                    if not isinstance(raw_name, str):
                        continue
                    cleaned = normalize_display_name(raw_name)
                    if (
                        cleaned
                        and cleaned not in {"Mora", "Crown of Insight"}
                        and cleaned not in out
                    ):
                        out.append(cleaned)
        elif isinstance(node, list):
            for child in node:
                _walk(child)
        elif isinstance(node, dict):
            for value in node.values():
                _walk(value)

    _walk(obj)
    return out


def _get_filter_value(page: dict[str, Any], key: str) -> str:
    filters = page.get("filter_values") or {}
    entry = filters.get(key) or {}
    vals = entry.get("values") or []
    return str(vals[0]).strip() if vals else ""


def _parse_rarity(raw: str) -> int | None:
    match = re.search(r"(\d)", raw)
    return int(match.group(1)) if match else None


def _get_component_json(page: dict[str, Any], component_id: str) -> Any:
    for mod in page.get("modules") or []:
        for comp in mod.get("components") or []:
            if comp.get("component_id") == component_id:
                raw = comp.get("data")
                if not raw:
                    return None
                if isinstance(raw, str):
                    return json.loads(raw)
                return raw
    return None


def _build_lookups(
    characters: list[dict[str, Any]],
    domains: list[dict[str, Any]],
) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
    dict[str, tuple[str, str]],
    dict[str, str],
]:
    talent_domains_by_series = {
        d["series_name"]: d for d in domains if d.get("category") == "talent"
    }
    weapon_domains_by_mat: dict[str, dict[str, Any]] = {}
    for domain in domains:
        if domain.get("category") == "weapon":
            for mat in domain.get("materials") or []:
                weapon_domains_by_mat[mat] = domain

    boss_by_drop = dict(_KNOWN_BOSS_BY_DROP)
    weekly_domain_by_drop = dict(_KNOWN_WEEKLY_DOMAIN_BY_DROP)
    for ch in characters:
        bd_name = ch.get("boss_drop_name")
        b_key = ch.get("boss_key")
        b_name = ch.get("boss_name")
        if bd_name and b_key and b_name and bd_name not in boss_by_drop:
            boss_by_drop[bd_name] = (b_key, b_name)

        wb_name = ch.get("weekly_boss_name")
        wb_domain = ch.get("weekly_boss_domain")
        if wb_name and wb_domain and wb_name not in weekly_domain_by_drop:
            weekly_domain_by_drop[wb_name] = wb_domain

    return (
        talent_domains_by_series,
        weapon_domains_by_mat,
        boss_by_drop,
        weekly_domain_by_drop,
    )


def parse_character_page(
    page: dict[str, Any],
    *,
    talent_domains_by_series: dict[str, dict[str, Any]],
    boss_by_drop: dict[str, tuple[str, str]],
    weekly_domain_by_drop: dict[str, str],
) -> dict[str, Any] | None:
    """Parse a HoYoWiki character page dict into characters_full.json schema."""
    name = normalize_display_name(str(page.get("name") or ""))
    if not name:
        return None
    if name.startswith(_EXCLUDED_CHARACTER_PREFIXES):
        return None
    if name.lower() in _EXCLUDED_CHARACTER_NAMES:
        return None

    element = _get_filter_value(page, "character_vision")
    weapon_type = _get_filter_value(page, "character_weapon")
    rarity = _parse_rarity(_get_filter_value(page, "character_rarity"))
    region = _get_filter_value(page, "character_region") or "Teyvat"
    if not element or not weapon_type or rarity is None:
        return None

    asc_data = _get_component_json(page, "ascension")
    talent_data = _get_component_json(page, "talent")
    if not asc_data or not talent_data:
        return None

    asc_rows = asc_data.get("list") or []
    asc_all = extract_material_names(asc_data)
    talent_all = extract_material_names(talent_data)
    if not asc_rows or not asc_all or not talent_all:
        return None

    # Gem prefix
    gem_prefix = _GEM_BY_ELEMENT.get(element, "")
    for item in asc_all:
        for suffix in _GEM_SUFFIXES:
            if item.endswith(suffix):
                gem_prefix = item[: -len(suffix)]
                break
        if gem_prefix:
            break

    # Talent books + weekly boss drop from talent table
    teachings = next((m for m in talent_all if m.startswith("Teachings of ")), None)
    guide = next((m for m in talent_all if m.startswith("Guide to ")), None)
    philosophies = next((m for m in talent_all if m.startswith("Philosophies of ")), None)
    if not teachings or not guide or not philosophies:
        return None

    talent_series = teachings.removeprefix("Teachings of ").strip()
    domain_entry = talent_domains_by_series.get(talent_series)
    if domain_entry is None:
        return None

    talent_books = [teachings, guide, philosophies]
    talent_book_set = set(talent_books)

    # First non-empty ascension row (Lv20->40) never uses a world boss drop; later rows do.
    lv20_mats = next(
        (set(row_mats) for row in asc_rows if (row_mats := extract_material_names(row))),
        set(),
    )
    non_gem_asc = [
        m for m in asc_all if not any(m.endswith(suffix) for suffix in _GEM_SUFFIXES)
    ]

    # Common mob drops appear in BOTH character ascension and talent upgrades.
    mob_drop_series = [m for m in non_gem_asc if m in talent_all and m not in talent_book_set]
    mob_drop_set = set(mob_drop_series)

    # Local specialty appears in Lv20->40 and is not a gem or mob drop.
    specialty_candidates = [
        m
        for m in non_gem_asc
        if m in lv20_mats and m not in mob_drop_set
    ]
    specialty_name = specialty_candidates[0] if specialty_candidates else None

    # World boss drop appears only after Lv20->40 and is not a gem or mob drop.
    boss_candidates = [
        m
        for m in non_gem_asc
        if m not in lv20_mats and m not in mob_drop_set and m != specialty_name
    ]
    boss_drop_name = boss_candidates[0] if boss_candidates else None

    weekly_candidates = [
        m for m in talent_all if m not in talent_book_set and m not in mob_drop_set
    ]
    weekly_boss_name = weekly_candidates[-1] if weekly_candidates else None

    if (
        not specialty_name
        or not boss_drop_name
        or not weekly_boss_name
        or len(mob_drop_series) != 3
    ):
        return None

    boss_key, boss_name = boss_by_drop.get(
        boss_drop_name,
        (slugify_key(boss_drop_name), boss_drop_name),
    )
    weekly_boss_domain = weekly_domain_by_drop.get(weekly_boss_name, "")

    return {
        "key": slugify_key(name),
        "name": name,
        "element": element,
        "rarity": rarity,
        "weapon_type": weapon_type,
        "region": region,
        "talent_series": talent_series,
        "talent_domain": domain_entry["domain_name"],
        "open_days": list(domain_entry["schedule_days"]),
        "specialty_key": slugify_key(specialty_name),
        "specialty_name": specialty_name,
        "boss_drop_key": slugify_key(boss_drop_name),
        "boss_drop_name": boss_drop_name,
        "boss_key": boss_key,
        "boss_name": boss_name,
        "weekly_boss_key": slugify_key(weekly_boss_name),
        "weekly_boss_name": weekly_boss_name,
        "weekly_boss_domain": weekly_boss_domain,
        "gem_prefix": gem_prefix,
        "talent_books": talent_books,
        "mob_drop_series": mob_drop_series,
    }


def parse_weapon_page(
    page: dict[str, Any],
    *,
    weapon_domains_by_mat: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """Parse a HoYoWiki 4★/5★ weapon page dict into weapons_full.json schema."""
    name = normalize_display_name(str(page.get("name") or ""))
    weapon_type = _get_filter_value(page, "weapon_type")
    rarity = _parse_rarity(_get_filter_value(page, "weapon_rarity"))
    raw_prop = _get_filter_value(page, "weapon_property")
    if not name or not weapon_type or rarity is None or rarity < 4:
        return None

    asc_data = _get_component_json(page, "ascension")
    asc_all = extract_material_names(asc_data) if asc_data else []
    if not asc_all:
        return None

    domain_mats = [m for m in asc_all if m in weapon_domains_by_mat]
    if len(domain_mats) != 4:
        return None

    domain_entry = weapon_domains_by_mat[domain_mats[0]]
    non_domain = [m for m in asc_all if m not in set(domain_mats)]
    if len(non_domain) != 6:
        return None

    # Weapon ascension alternates [elite_t1, common_t1, elite_t2, common_t2, elite_t3, common_t3].
    elite_materials = [non_domain[0], non_domain[2], non_domain[4]]
    common_materials = [non_domain[1], non_domain[3], non_domain[5]]

    return {
        "key": slugify_key(name),
        "name": name,
        "rarity": rarity,
        "weapon_type": weapon_type,
        "material_series": domain_entry["series_name"],
        "domain_name": domain_entry["domain_name"],
        "domain_region": domain_entry["region"],
        "open_days": list(domain_entry["schedule_days"]),
        "domain_materials": list(domain_entry["materials"]),
        "elite_materials": elite_materials,
        "common_materials": common_materials,
        "substat": _WEAPON_SUBSTAT_MAP.get(raw_prop, raw_prop),
    }


def _fetch_wiki_list(menu_id: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    page_num = 1
    while True:
        payload = json.dumps(
            {
                "filters": [],
                "menu_id": str(menu_id),
                "page_num": page_num,
                "page_size": 50,
                "use_es": True,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            HOYOWIKI_LIST_URL,
            data=payload,
            headers=HEADERS,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        lst = (body.get("data") or {}).get("list") or []
        items.extend(lst)
        total = int((body.get("data") or {}).get("total") or 0)
        if not lst or len(items) >= total or page_num >= 20:
            break
        page_num += 1
    return items


def _fetch_wiki_detail(entry_page_id: str) -> dict[str, Any]:
    url = f"{HOYOWIKI_DETAIL_URL}?entry_page_id={entry_page_id}"
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))["data"]["page"]


def sync_hoyowiki(
    *,
    apply_changes: bool = False,
    characters_path: Path = DEFAULT_CHARACTERS_PATH,
    weapons_path: Path = DEFAULT_WEAPONS_PATH,
    domains_path: Path = DEFAULT_DOMAINS_PATH,
) -> dict[str, list[str]]:
    """Compare live public HoYoWiki entries against local datasets and optionally merge updates."""
    characters = json.loads(characters_path.read_text(encoding="utf-8"))
    weapons = json.loads(weapons_path.read_text(encoding="utf-8"))
    domains = json.loads(domains_path.read_text(encoding="utf-8"))

    (
        talent_domains_by_series,
        weapon_domains_by_mat,
        boss_by_drop,
        weekly_domain_by_drop,
    ) = _build_lookups(characters, domains)

    existing_char_names = {normalize_display_name(c["name"]).lower() for c in characters}
    existing_weap_names = {normalize_display_name(w["name"]).lower() for w in weapons}

    added_chars: list[str] = []
    for entry in _fetch_wiki_list("2"):
        norm = normalize_display_name(str(entry.get("name") or ""))
        if not norm or norm.lower() in existing_char_names:
            continue
        if (
            norm.startswith(_EXCLUDED_CHARACTER_PREFIXES)
            or norm.lower() in _EXCLUDED_CHARACTER_NAMES
        ):
            continue
        page = _fetch_wiki_detail(str(entry["entry_page_id"]))
        parsed = parse_character_page(
            page,
            talent_domains_by_series=talent_domains_by_series,
            boss_by_drop=boss_by_drop,
            weekly_domain_by_drop=weekly_domain_by_drop,
        )
        if parsed is not None:
            characters.append(parsed)
            existing_char_names.add(norm.lower())
            added_chars.append(parsed["name"])

    added_weaps: list[str] = []
    for entry in _fetch_wiki_list("4"):
        norm = normalize_display_name(str(entry.get("name") or ""))
        if not norm or norm.lower() in existing_weap_names:
            continue
        page = _fetch_wiki_detail(str(entry["entry_page_id"]))
        parsed = parse_weapon_page(page, weapon_domains_by_mat=weapon_domains_by_mat)
        if parsed is not None:
            weapons.append(parsed)
            existing_weap_names.add(norm.lower())
            added_weaps.append(parsed["name"])

    missing_artifact_sets: list[str] = []
    for entry in _fetch_wiki_list("5"):
        norm = normalize_display_name(str(entry.get("name") or ""))
        if norm and canonicalize_set_name(norm) is None:
            missing_artifact_sets.append(norm)

    if apply_changes:
        if added_chars:
            characters.sort(key=lambda c: c["key"])
            characters_path.write_text(
                json.dumps(characters, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        if added_weaps:
            weapons.sort(key=lambda w: w["key"])
            weapons_path.write_text(
                json.dumps(weapons, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

    return {
        "added_characters": added_chars,
        "added_weapons": added_weaps,
        "missing_artifact_sets": missing_artifact_sets,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Sync missing characters and 4★/5★ weapons from public HoYoWiki API."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write newly discovered characters and weapons to backend/app/data/*.json.",
    )
    args = parser.parse_args()
    result = sync_hoyowiki(apply_changes=args.apply)
    mode = "APPLIED" if args.apply else "DRY-RUN"
    print(
        f"[{mode}] New characters ({len(result['added_characters'])}): "
        f"{result['added_characters']}"
    )
    print(f"[{mode}] New weapons ({len(result['added_weapons'])}): {result['added_weapons']}")
    print(
        f"[{mode}] Unmapped artifact sets ({len(result['missing_artifact_sets'])}): "
        f"{result['missing_artifact_sets']}"
    )


if __name__ == "__main__":
    main()
