from __future__ import annotations

import json

import pytest

from app.config import DATA_DIR
from app.services import good_export, ocr_scorer

NEW_CHARACTERS_31: tuple[str, ...] = (
    # Natlan & late-5.x (9)
    "Citlali",
    "Kinich",
    "Mualani",
    "Varesa",
    "Escoffier",
    "Skirk",
    "Iansan",
    "Ororon",
    "Emilie",
    # Nod-Krai 6.x (7)
    "Ineffa",
    "Lauma",
    "Flins",
    "Nefer",
    "Durin",
    "Columbina",
    "Zibai",
    # Missing staples (15)
    "Xiao",
    "Ganyu",
    "Tartaglia",
    "Keqing",
    "Wanderer",
    "Yae Miko",
    "Tighnari",
    "Shenhe",
    "Kamisato Ayato",
    "Baizhu",
    "Lyney",
    "Chiori",
    "Xianyun",
    "Chevreuse",
    "Gaming",
)

NEW_6X_SETS: tuple[tuple[str, str], ...] = (
    ("Night of the Sky's Unveiling", "NightOfTheSkysUnveiling"),
    ("Silken Moon's Serenade", "SilkenMoonsSerenade"),
    ("Aubade of Morningstar and Moon", "AubadeOfMorningstarAndMoon"),
    ("A Day Carved From Rising Winds", "ADayCarvedFromRisingWinds"),
)

NEW_7X_SETS: tuple[tuple[str, str], ...] = (
    ("Disenchantment in Deep Shadow", "DisenchantmentInDeepShadow"),
    ("Celestial Gift", "CelestialGift"),
    ("Heart of the Furnace", "HeartOfTheFurnace"),
    ("Scarlet Proof", "ScarletProof"),
    ("Empyrean Sojourn", "EmpyreanSojourn"),
    ("Epochal Advent", "EpochalAdvent"),
)


def _artifact_card_lines(*set_lines: str) -> list[str]:
    return [
        "Sands of Eon",
        "Energy Recharge",
        "51.8%",
        "+20",
        "CRIT Rate+10.5%",
        "CRIT DMG+21.0%",
        "ATK+5.3%",
        "HP+508",
        *set_lines,
    ]


def test_artifact_builds_cover_all_60_characters_and_match_full_catalog() -> None:
    builds = json.loads((DATA_DIR / "artifact_builds.json").read_text(encoding="utf-8"))
    characters_full = json.loads(
        (DATA_DIR / "characters_full.json").read_text(encoding="utf-8")
    )

    assert len(builds) == 60
    names = [b["name"] for b in builds]
    assert len(names) == len(set(names)), "Duplicate character build entries found"

    builds_by_name = {b["name"]: b for b in builds}
    chars_by_name = {c["name"]: c for c in characters_full}

    for char_name in (*NEW_CHARACTERS_31, "Danica", "Anastasya"):
        assert char_name in builds_by_name, f"Missing curated build for {char_name}"

    xiao = builds_by_name["Xiao"]
    assert "Long Night's Oath" in xiao["preferred_sets"] + xiao["acceptable_sets"]

    for build in builds:
        name = build["name"]
        assert name in chars_by_name, f"{name} missing from characters_full.json"
        assert build["element"] == chars_by_name[name]["element"]


def test_artifact_builds_sets_slots_and_substat_weights_integrity() -> None:
    builds = json.loads((DATA_DIR / "artifact_builds.json").read_text(encoding="utf-8"))
    valid_slots = {"flower", "plume", "sands", "goblet", "circlet"}
    valid_main_stats = set(good_export.STAT_KEY_TO_MAIN_LABEL.keys())
    valid_substats = set(ocr_scorer.ALL_SUBSTAT_KEYS)

    for build in builds:
        all_sets = build.get("preferred_sets", []) + build.get("acceptable_sets", [])
        assert len(all_sets) >= 1, f"{build['name']} has no artifact sets"
        for set_name in all_sets:
            assert set_name in good_export.ARTIFACT_SET_KEY_MAP, (
                f"Unknown set {set_name!r} on {build['name']}"
            )
            assert good_export.to_good_set_key(set_name) == (
                good_export.ARTIFACT_SET_KEY_MAP[set_name]
            )

        main_stats = build.get("preferred_main_stats", {})
        assert main_stats, f"{build['name']} missing preferred_main_stats"
        for slot, keys in main_stats.items():
            assert slot in valid_slots, f"Invalid slot {slot!r} on {build['name']}"
            assert len(keys) >= 1
            for key in keys:
                assert key in valid_main_stats, (
                    f"Invalid main stat {key!r} for {build['name']}.{slot}"
                )

        weights = build.get("substat_weights", {})
        assert weights, f"{build['name']} missing substat_weights"
        for sub_key, weight in weights.items():
            assert sub_key in valid_substats, (
                f"Invalid substat weight key {sub_key!r} on {build['name']}"
            )
            assert isinstance(weight, int | float)
            assert 0.0 < float(weight) <= 1.0


@pytest.mark.parametrize(("set_name", "expected_key"), NEW_6X_SETS)
def test_new_nod_krai_sets_good_export_round_trip(
    set_name: str, expected_key: str
) -> None:
    assert good_export.ARTIFACT_SET_KEY_MAP[set_name] == expected_key
    assert good_export.to_good_set_key(set_name) == expected_key

    parsed = ocr_scorer.parse_artifact_lines(
        _artifact_card_lines(f"{set_name}:", "2-Piece Set: Bonus"),
        detected_rarity=5,
    )
    assert parsed.set_name == set_name

    scored = ocr_scorer.score_parsed_artifact(parsed, source_mode="ocr")
    assert scored.set == set_name
    assert scored.set_key == expected_key

    exported = good_export.build_good_export([scored])
    assert exported.format == "GOOD"
    assert exported.version == 2
    assert len(exported.artifacts) == 1
    assert exported.artifacts[0].setKey == expected_key


@pytest.mark.parametrize(
    ("set_lines", "expected_set"),
    [
        # Single-line exact titles for the 4 new sets
        (
            ("Night of the Sky's Unveiling:", "2-Piece Set: EM +80."),
            "Night of the Sky's Unveiling",
        ),
        (
            ("Silken Moon's Serenade:", "2-Piece Set: Energy Recharge +20%."),
            "Silken Moon's Serenade",
        ),
        (
            ("Aubade of Morningstar and Moon:", "2-Piece Set: EM +80."),
            "Aubade of Morningstar and Moon",
        ),
        (
            ("A Day Carved From Rising Winds:", "2-Piece Set: ATK +18%."),
            "A Day Carved From Rising Winds",
        ),
        # Wrapped 2-line OCR titles
        (
            ("Night of the Sky's", "Unveiling:", "2-Piece Set: EM +80."),
            "Night of the Sky's Unveiling",
        ),
        (
            ("Silken Moon's", "Serenade", "2-Piece Set: Energy Recharge +20%."),
            "Silken Moon's Serenade",
        ),
        (
            ("Aubade of Morningstar", "and Moon", "2-Piece Set: EM +80."),
            "Aubade of Morningstar and Moon",
        ),
        (
            ("A Day Carved From", "Rising Winds", "2-Piece Set: ATK +18%."),
            "A Day Carved From Rising Winds",
        ),
        # Short-word wrapped titles (< 4 char line preserved before joining)
        (
            ("Long Night's", "Oath", "2-Piece Set: Plunging Attack DMG +25%."),
            "Long Night's Oath",
        ),
        (
            ("The", "Exile", "2-Piece Set: Energy Recharge +20%."),
            "The Exile",
        ),
        # Fuzzy 2-line OCR match with minor typo
        (
            ("Aubade of Morn1ngstar", "and M0on", "2-Piece Set: EM +80."),
            "Aubade of Morningstar and Moon",
        ),
    ],
)
def test_parse_artifact_lines_single_and_wrapped_two_line_titles(
    set_lines: tuple[str, ...],
    expected_set: str,
) -> None:
    parsed = ocr_scorer.parse_artifact_lines(
        _artifact_card_lines(*set_lines),
        detected_rarity=5,
    )
    assert parsed.set_name == expected_set


def test_detect_set_name_respects_section_boundary_and_single_line_precedence() -> None:
    # Must NOT join across a "2-Piece Set:" boundary (whereas ["The", "Exile"] alone joins)
    separated = [
        "The",
        "2-Piece Set: Energy Recharge +20%.",
        "Exile",
    ]
    assert ocr_scorer._detect_set_name(separated, None) == "Unknown Set"

    # Single-line exact match wins over any 2-line candidate
    lines_with_single_exact = [
        "Night of the Sky's",
        "Silken Moon's Serenade",
        "2-Piece Set: Energy Recharge +20%.",
    ]
    assert (
        ocr_scorer._detect_set_name(lines_with_single_exact, 2)
        == "Silken Moon's Serenade"
    )


@pytest.mark.parametrize(("set_name", "expected_good_key"), NEW_7X_SETS)
def test_new_7x_sets_good_export_and_ocr_parsing(
    set_name: str,
    expected_good_key: str,
) -> None:
    assert good_export.canonicalize_set_name(set_name) == set_name
    assert good_export.to_good_set_key(set_name) == expected_good_key

    parsed = ocr_scorer.parse_artifact_lines(
        _artifact_card_lines(f"{set_name}:", "2-Piece Set: Test bonus."),
        detected_rarity=5,
    )
    assert parsed.set_name == set_name


def test_73_characters_recommended_on_matching_7x_sets() -> None:
    danica_piece = ocr_scorer.ParsedArtifactData(
        set_name="Epochal Advent",
        slot="flower",
        rarity=5,
        level=20,
        main_stat_key="hp",
        main_stat_value=4780.0,
        substats=[
            ("critRate_", 10.5),
            ("critDMG_", 21.0),
            ("atk_", 9.9),
            ("enerRech_", 6.5),
        ],
        raw_ocr_text="Epochal Advent",
    )
    danica_scored = ocr_scorer.score_parsed_artifact(danica_piece, source_mode="mock")
    assert any(m.name == "Danica" for m in danica_scored.top_characters)

    anastasya_piece = ocr_scorer.ParsedArtifactData(
        set_name="Empyrean Sojourn",
        slot="flower",
        rarity=5,
        level=20,
        main_stat_key="hp",
        main_stat_value=4780.0,
        substats=[
            ("critRate_", 10.5),
            ("critDMG_", 21.0),
            ("atk_", 9.9),
            ("enerRech_", 11.0),
        ],
        raw_ocr_text="Empyrean Sojourn",
    )
    anastasya_scored = ocr_scorer.score_parsed_artifact(anastasya_piece, source_mode="mock")
    assert any(m.name == "Anastasya" for m in anastasya_scored.top_characters)
