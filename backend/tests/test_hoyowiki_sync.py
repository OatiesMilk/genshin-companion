from __future__ import annotations

import json
import sys
from pathlib import Path

from app.config import DATA_DIR

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import sync_hoyowiki as sh  # noqa: E402


def _make_mat_token(name: str) -> str:
    return "$" + json.dumps([{"nickname": name, "name": name}]) + "$"


def test_hoyowiki_helpers_and_parsers_offline() -> None:
    assert sh.normalize_display_name("“The Catch”") == "“The Catch”"
    assert sh.normalize_display_name('"The Catch"') == "The Catch"
    assert sh.normalize_display_name("Crimson Moon\u2019s Semblance") == (
        "Crimson Moon's Semblance"
    )
    assert sh.slugify_key("Effulgent Illusion's Crown") == "effulgent_illusions_crown"

    domains = json.loads((DATA_DIR / "domains.json").read_text(encoding="utf-8"))
    chars = json.loads((DATA_DIR / "characters_full.json").read_text(encoding="utf-8"))
    td, wd, bd, wbd = sh._build_lookups(chars, domains)

    sample_char_page = {
        "name": "Test Snezhnayan",
        "filter_values": {
            "character_vision": {"values": ["Cryo"]},
            "character_weapon": {"values": ["Bow"]},
            "character_rarity": {"values": ["5-Star"]},
            "character_region": {"values": ["Snezhnaya"]},
        },
        "modules": [
            {
                "name": "Ascend",
                "components": [
                    {
                        "component_id": "ascension",
                        "data": json.dumps(
                            {
                                "list": [
                                    {"materials": []},
                                    {"materials": []},
                                    {
                                        "materials": [
                                            _make_mat_token("Mora"),
                                            _make_mat_token("Shivada Jade Sliver"),
                                            _make_mat_token("Fairy Wormwood"),
                                            _make_mat_token("Chimeric Core"),
                                        ]
                                    },
                                    {
                                        "materials": [
                                            _make_mat_token("Shivada Jade Fragment"),
                                            _make_mat_token("Shattered Stability Anchor"),
                                            _make_mat_token("Fairy Wormwood"),
                                            _make_mat_token("Chimeric Core"),
                                        ]
                                    },
                                    {
                                        "materials": [
                                            _make_mat_token("Shivada Jade Chunk"),
                                            _make_mat_token("Symbiotic Chimeric Nucleus"),
                                        ]
                                    },
                                    {
                                        "materials": [
                                            _make_mat_token("Shivada Jade Gemstone"),
                                            _make_mat_token("Prime Chimeric Nexus"),
                                        ]
                                    },
                                ]
                            }
                        ),
                    },
                    {
                        "component_id": "talent",
                        "data": json.dumps(
                            {
                                "list": [
                                    {
                                        "materials": [
                                            _make_mat_token("Teachings of Charity"),
                                            _make_mat_token("Guide to Charity"),
                                            _make_mat_token("Philosophies of Charity"),
                                            _make_mat_token("Chimeric Core"),
                                            _make_mat_token("Symbiotic Chimeric Nucleus"),
                                            _make_mat_token("Prime Chimeric Nexus"),
                                            _make_mat_token("Effulgent Illusion's Crown"),
                                            _make_mat_token("Crown of Insight"),
                                        ]
                                    }
                                ]
                            }
                        ),
                    },
                ],
            }
        ],
    }

    parsed_char = sh.parse_character_page(
        sample_char_page,
        talent_domains_by_series=td,
        boss_by_drop=bd,
        weekly_domain_by_drop=wbd,
    )
    assert parsed_char is not None
    assert parsed_char["key"] == "test_snezhnayan"
    assert parsed_char["talent_domain"] == "Relics of the Fallen Grace"
    assert parsed_char["open_days"] == ["Monday", "Thursday", "Sunday"]
    assert parsed_char["boss_key"] == "wavebinder"
    assert parsed_char["weekly_boss_domain"] == (
        "Matrix of Eternally Transcendent Algorithms"
    )
    assert parsed_char["gem_prefix"] == "Shivada Jade"

    # Traveler variants & Manekina must be excluded
    assert (
        sh.parse_character_page(
            {**sample_char_page, "name": "Traveler (Cryo)"},
            talent_domains_by_series=td,
            boss_by_drop=bd,
            weekly_domain_by_drop=wbd,
        )
        is None
    )

    sample_weap_page = {
        "name": "Sample Frost Bow",
        "filter_values": {
            "weapon_type": {"values": ["Bow"]},
            "weapon_rarity": {"values": ["5-Star"]},
            "weapon_property": {"values": ["ATK Percentage"]},
        },
        "modules": [
            {
                "name": "Ascend",
                "components": [
                    {
                        "component_id": "ascension",
                        "data": json.dumps(
                            {
                                "list": [
                                    {
                                        "materials": [
                                            _make_mat_token("Rise of the Pale Star Army"),
                                            _make_mat_token("Accreted Fragment"),
                                            _make_mat_token("Chimeric Core"),
                                            _make_mat_token("Muster of the Pale Star Army"),
                                            _make_mat_token("Accreted Mass"),
                                            _make_mat_token("Symbiotic Chimeric Nucleus"),
                                            _make_mat_token("Clarion of the Pale Star Army"),
                                            _make_mat_token("Accreted Growth"),
                                            _make_mat_token("Prime Chimeric Nexus"),
                                            _make_mat_token("Triumph of the Pale Star Army"),
                                        ]
                                    }
                                ]
                            }
                        ),
                    }
                ],
            }
        ],
    }
    parsed_weap = sh.parse_weapon_page(sample_weap_page, weapon_domains_by_mat=wd)
    assert parsed_weap is not None
    assert parsed_weap["substat"] == "ATK%"
    assert parsed_weap["domain_name"] == "Scars of Cursed Obsession"
    assert parsed_weap["elite_materials"] == [
        "Accreted Fragment",
        "Accreted Mass",
        "Accreted Growth",
    ]
    assert parsed_weap["common_materials"] == [
        "Chimeric Core",
        "Symbiotic Chimeric Nucleus",
        "Prime Chimeric Nexus",
    ]

    # Empty ascension data (unreleased/unfinished HoYoWiki stub) is skipped cleanly
    empty_weap_page = {
        **sample_weap_page,
        "name": "Exaiphanes Blade",
        "modules": [
            {
                "name": "Ascend",
                "components": [{"component_id": "ascension", "data": "{}"}],
            }
        ],
    }
    assert sh.parse_weapon_page(empty_weap_page, weapon_domains_by_mat=wd) is None


def test_73_characters_weapons_domains_and_spawns_integrity() -> None:
    chars = {
        c["key"]: c
        for c in json.loads((DATA_DIR / "characters_full.json").read_text(encoding="utf-8"))
    }
    weaps = {
        w["key"]: w
        for w in json.loads((DATA_DIR / "weapons_full.json").read_text(encoding="utf-8"))
    }
    domains = json.loads((DATA_DIR / "domains.json").read_text(encoding="utf-8"))
    spawns = json.loads((DATA_DIR / "material_spawns.json").read_text(encoding="utf-8"))

    talent_series = {d["series_name"] for d in domains if d["category"] == "talent"}
    weapon_series = {d["series_name"] for d in domains if d["category"] == "weapon"}

    for char_key in ("danica", "anastasya"):
        assert char_key in chars
        ch = chars[char_key]
        assert ch["talent_series"] in talent_series
        assert ch["specialty_key"] in spawns
        assert len(spawns[ch["specialty_key"]]["nodes"]) > 0
        assert ch["boss_drop_key"] in spawns
        assert len(spawns[ch["boss_drop_key"]]["nodes"]) > 0

    for weap_key in ("torrents_of_spring", "silverdawn"):
        assert weap_key in weaps
        assert weaps[weap_key]["material_series"] in weapon_series
