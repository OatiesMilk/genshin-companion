from __future__ import annotations

import base64
import importlib.util
import sys
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services import ocr_scorer

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _load_fixture_renderer():
    spec = importlib.util.spec_from_file_location(
        "generate_fixtures",
        FIXTURES_DIR / "generate_fixtures.py",
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.render_artifact_card_image


render_artifact_card_image = _load_fixture_renderer()


def _png_file_to_b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _pil_to_b64(img) -> str:
    buf = BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _substat_map(payload: dict) -> dict[str, dict]:
    return {sub["key"]: sub for sub in payload["substats"]}


@pytest.fixture()
def scorer_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "scorer_test.db"),
    )
    app = create_app(settings)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        yield client


def test_5star_roll_constants_match_spec() -> None:
    expected_max = {
        "critRate_": 3.89,
        "critDMG_": 7.77,
        "atk_": 5.83,
        "hp_": 5.83,
        "def_": 7.29,
        "enerRech_": 6.48,
        "eleMas": 23.31,
        "atk": 19.45,
        "hp": 298.75,
        "def": 23.15,
    }
    expected_avg = {
        "critRate_": 3.305,
        "critDMG_": 6.605,
        "atk_": 4.955,
        "hp_": 4.955,
        "def_": 6.195,
        "enerRech_": 5.505,
        "eleMas": 19.815,
        "atk": 16.535,
        "hp": 253.94,
        "def": 19.675,
    }
    for key, val in expected_max.items():
        assert ocr_scorer.MAX_5STAR_ROLL[key] == pytest.approx(val)
    for key, val in expected_avg.items():
        assert ocr_scorer.AVG_5STAR_ROLL[key] == pytest.approx(val)


def test_ocr_1080p_emblem_er_sands_with_thousands_comma_substat(
    scorer_client: TestClient,
) -> None:
    fixture_path = FIXTURES_DIR / "artifact_1080p_emblem_sands_20.png"
    res = scorer_client.post(
        "/api/artifacts/scan",
        json={"image_base64": _png_file_to_b64(fixture_path)},
    )
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["set"] == "Emblem of Severed Fate"
    assert data["set_key"] == "EmblemOfSeveredFate"
    assert data["slot"] == "sands"
    assert data["slot_label"] == "Sands of Eon"
    assert data["rarity"] == 5
    assert data["level"] == 20
    assert data["main_stat_key"] == "enerRech_"
    assert data["main_stat_value"] == pytest.approx(51.8, abs=0.1)
    assert data["main_stat_is_percent"] is True
    assert data["source_mode"] == "fixture"

    subs = _substat_map(data)
    assert set(subs.keys()) == {"critRate_", "critDMG_", "hp", "atk_"}
    assert subs["critRate_"]["value"] == pytest.approx(10.5, abs=0.1)
    assert subs["critRate_"]["is_percent"] is True
    assert subs["critDMG_"]["value"] == pytest.approx(21.0, abs=0.1)
    assert subs["hp"]["value"] == pytest.approx(1046.0, abs=1.0)
    assert subs["hp"]["is_percent"] is False
    assert subs["atk_"]["value"] == pytest.approx(5.3, abs=0.1)
    assert subs["atk_"]["is_percent"] is True

    assert data["cv"] == pytest.approx(42.0, abs=0.2)
    assert data["rv_percent"] == pytest.approx(981.2, abs=1.5)
    assert data["projected_min_cv"] == pytest.approx(data["cv"], abs=0.1)
    assert data["projected_max_cv"] == pytest.approx(data["cv"], abs=0.1)
    assert data["projected_avg_cv"] == pytest.approx(data["cv"], abs=0.1)
    assert data["projected_min_rv"] == pytest.approx(data["rv_percent"], abs=0.1)
    assert data["projected_max_rv"] == pytest.approx(data["rv_percent"], abs=0.1)

    top_names = [m["name"] for m in data["top_characters"]]
    assert len(top_names) == 3
    assert "Raiden Shogun" in top_names


def test_ocr_1440p_crimson_pyro_goblet_flat_vs_percent(
    scorer_client: TestClient,
) -> None:
    fixture_path = FIXTURES_DIR / "artifact_1440p_crimson_goblet_20.png"
    res = scorer_client.post(
        "/api/artifacts/scan",
        json={"image_base64": _png_file_to_b64(fixture_path)},
    )
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["set"] == "Crimson Witch of Flames"
    assert data["set_key"] == "CrimsonWitchOfFlames"
    assert data["slot"] == "goblet"
    assert data["level"] == 20
    assert data["main_stat_key"] == "pyro_dmg_"
    assert data["main_stat_value"] == pytest.approx(46.6, abs=0.1)
    assert data["main_stat_is_percent"] is True

    subs = _substat_map(data)
    assert set(subs.keys()) == {"critRate_", "critDMG_", "eleMas", "atk"}
    assert subs["critRate_"]["value"] == pytest.approx(7.0, abs=0.1)
    assert subs["critDMG_"]["value"] == pytest.approx(20.2, abs=0.1)
    assert subs["eleMas"]["value"] == pytest.approx(42.0, abs=0.5)
    assert subs["eleMas"]["is_percent"] is False
    assert subs["atk"]["value"] == pytest.approx(19.0, abs=0.5)
    assert subs["atk"]["is_percent"] is False

    assert data["cv"] == pytest.approx(34.2, abs=0.2)
    assert len(data["top_characters"]) == 3
    assert any(m["element"] == "Pyro" for m in data["top_characters"])


def test_ocr_1080p_flower_main_stat_4780_thousands_comma(
    scorer_client: TestClient,
) -> None:
    fixture_path = FIXTURES_DIR / "artifact_1080p_flower_20.png"
    res = scorer_client.post(
        "/api/artifacts/scan",
        json={"image_base64": _png_file_to_b64(fixture_path)},
    )
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["set"] == "Gladiator's Finale"
    assert data["set_key"] == "GladiatorsFinale"
    assert data["slot"] == "flower"
    assert data["level"] == 20
    assert data["main_stat_key"] == "hp"
    assert data["main_stat_value"] == pytest.approx(4780.0, abs=1.0)
    assert data["main_stat_is_percent"] is False

    subs = _substat_map(data)
    assert subs["hp_"]["value"] == pytest.approx(5.8, abs=0.1)
    assert subs["hp_"]["is_percent"] is True
    assert subs["def"]["value"] == pytest.approx(21.0, abs=0.5)
    assert subs["def"]["is_percent"] is False
    assert data["cv"] == pytest.approx(34.2, abs=0.2)


def test_ocr_1080p_3line_plus0_projection(scorer_client: TestClient) -> None:
    fixture_path = FIXTURES_DIR / "artifact_1080p_golden_sands_0.png"
    res = scorer_client.post(
        "/api/artifacts/scan",
        json={"image_base64": _png_file_to_b64(fixture_path)},
    )
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["set"] == "Golden Troupe"
    assert data["set_key"] == "GoldenTroupe"
    assert data["slot"] == "sands"
    assert data["level"] == 0
    assert data["main_stat_key"] == "atk_"
    assert data["main_stat_value"] == pytest.approx(7.0, abs=0.1)
    assert len(data["substats"]) == 3

    assert data["cv"] == pytest.approx(14.8, abs=0.1)
    assert data["rv_percent"] == pytest.approx(279.9, abs=0.5)
    assert data["projected_min_rv"] == pytest.approx(629.9, abs=0.5)
    assert data["projected_max_rv"] == pytest.approx(779.9, abs=0.5)
    assert data["projected_min_cv"] == pytest.approx(14.8, abs=0.1)
    # 3-line starter with both CR and CD already present -> 4 remaining upgrade rolls
    assert data["projected_max_cv"] == pytest.approx(45.9, abs=0.2)
    assert data["projected_avg_cv"] == pytest.approx(28.0, abs=0.2)


def test_ocr_precrop_4line_plus4_and_plus12_projections(
    scorer_client: TestClient,
) -> None:
    circlet_path = FIXTURES_DIR / "artifact_cropped_circlet_4.png"
    res4 = scorer_client.post(
        "/api/artifacts/scan",
        json={"image_base64": _png_file_to_b64(circlet_path)},
    )
    assert res4.status_code == 200, res4.text
    d4 = res4.json()

    assert d4["set_key"] == "MarechausseeHunter"
    assert d4["slot"] == "circlet"
    assert d4["level"] == 4
    assert d4["main_stat_key"] == "critDMG_"
    assert d4["main_stat_value"] == pytest.approx(21.6, abs=0.1)
    assert len(d4["substats"]) == 4
    assert d4["cv"] == pytest.approx(7.0, abs=0.1)
    assert d4["projected_min_cv"] == pytest.approx(7.0, abs=0.1)
    assert d4["projected_max_cv"] == pytest.approx(38.1, abs=0.2)
    assert d4["projected_avg_cv"] == pytest.approx(13.6, abs=0.2)

    plume_path = FIXTURES_DIR / "artifact_cropped_plume_12.png"
    res12 = scorer_client.post(
        "/api/artifacts/scan",
        json={"image_base64": _png_file_to_b64(plume_path)},
    )
    assert res12.status_code == 200, res12.text
    d12 = res12.json()

    assert d12["set_key"] == "EmblemOfSeveredFate"
    assert d12["slot"] == "plume"
    assert d12["level"] == 12
    assert d12["main_stat_key"] == "atk"
    assert d12["main_stat_value"] == pytest.approx(205.0, abs=1.0)
    assert d12["main_stat_is_percent"] is False
    assert d12["cv"] == pytest.approx(26.4, abs=0.1)
    assert d12["projected_max_cv"] == pytest.approx(42.0, abs=0.2)
    assert d12["projected_avg_cv"] == pytest.approx(33.0, abs=0.2)


def test_3line_plus0_with_unlocked_crit_in_pool_projection(
    scorer_client: TestClient,
) -> None:
    img = render_artifact_card_image(
        width=650,
        height=840,
        piece_name="Storm Cage",
        slot_label="Sands of Eon",
        main_stat_label="ATK",
        main_stat_value="7.0%",
        rarity=5,
        level=0,
        substats=("CRIT Rate+3.5%", "ATK+18", "HP+5.3%"),
        set_name="Emblem of Severed Fate",
        two_piece_text="2-Piece Set: Energy Recharge +20%.",
        full_frame_16_9=False,
    )
    res = scorer_client.post(
        "/api/artifacts/scan",
        json={"image_base64": _pil_to_b64(img)},
    )
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["level"] == 0
    assert len(data["substats"]) == 3
    assert data["cv"] == pytest.approx(7.0, abs=0.1)
    # 1 crit line existing + critDMG_ in pool (1/6 chance to unlock) -> max 5 crit rolls
    assert data["projected_max_cv"] == pytest.approx(45.9, abs=0.2)
    assert data["projected_avg_cv"] == pytest.approx(15.8, abs=0.2)


def test_parser_edge_cases_comma_decimal_dropped_percent_and_set_noise(
    scorer_client: TestClient,
) -> None:
    img = render_artifact_card_image(
        width=650,
        height=840,
        piece_name="Goblet of the Sojourner",
        slot_label="Goblet of Eonothem",
        main_stat_label="Hydro DMG Bonus",
        main_stat_value="46,6%",
        rarity=5,
        level=16,
        substats=(
            "CRIT Rate+10,5%",
            "CRIT DMG+14.0",
            "ATK+5.3",
            "HP+299",
        ),
        set_name="Obsidian Codex",
        two_piece_text="2-Piece Set: CRIT Rate +12%, ATK +18%.",
        four_piece_text="4-Piece Set: Energy Recharge +20%.",
        full_frame_16_9=False,
    )
    res = scorer_client.post(
        "/api/artifacts/scan",
        json={"image_base64": _pil_to_b64(img)},
    )
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["set_key"] == "ObsidianCodex"
    assert data["slot"] == "goblet"
    assert data["level"] == 16
    assert data["main_stat_key"] == "hydro_dmg_"
    assert data["main_stat_value"] == pytest.approx(46.6, abs=0.1)
    assert data["main_stat_is_percent"] is True

    subs = _substat_map(data)
    assert set(subs.keys()) == {"critRate_", "critDMG_", "atk_", "hp"}
    assert subs["critRate_"]["value"] == pytest.approx(10.5, abs=0.1)
    assert subs["critDMG_"]["value"] == pytest.approx(14.0, abs=0.1)
    assert subs["critDMG_"]["is_percent"] is True
    assert subs["atk_"]["value"] == pytest.approx(5.3, abs=0.1)
    assert subs["atk_"]["is_percent"] is True
    assert subs["hp"]["value"] == pytest.approx(299.0, abs=1.0)
    assert subs["hp"]["is_percent"] is False


@pytest.mark.parametrize(
    ("slot_label", "main_label", "main_val", "expected_key", "expected_pct"),
    [
        ("Goblet of Eonothem", "Electro DMG Bonus", "46.6%", "electro_dmg_", True),
        ("Goblet of Eonothem", "Physical DMG Bonus", "58.3%", "physical_dmg_", True),
        ("Circlet of Logos", "Healing Bonus", "35.9%", "heal_", True),
        ("Sands of Eon", "Elemental Mastery", "187", "eleMas", False),
    ],
)
def test_main_stat_key_mappings(
    scorer_client: TestClient,
    slot_label: str,
    main_label: str,
    main_val: str,
    expected_key: str,
    expected_pct: bool,
) -> None:
    img = render_artifact_card_image(
        width=650,
        height=840,
        piece_name="Test Piece",
        slot_label=slot_label,
        main_stat_label=main_label,
        main_stat_value=main_val,
        rarity=5,
        level=20,
        substats=("CRIT Rate+3.5%", "CRIT DMG+7.0%", "ATK+5.3%", "HP+239"),
        set_name="Emblem of Severed Fate",
        two_piece_text="2-Piece Set: Energy Recharge +20%.",
        full_frame_16_9=False,
    )
    res = scorer_client.post(
        "/api/artifacts/scan",
        json={"image_base64": _pil_to_b64(img)},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["main_stat_key"] == expected_key
    assert data["main_stat_is_percent"] is expected_pct


def test_roll_tiers_and_4star_rarity_cap(scorer_client: TestClient) -> None:
    # Check all four roll tiers: max (>=95), high (>=85), mid (>=75), low (<75)
    img_tiers = render_artifact_card_image(
        width=650,
        height=840,
        piece_name="Royal Flora",
        slot_label="Flower of Life",
        main_stat_label="HP",
        main_stat_value="4,780",
        rarity=5,
        level=20,
        substats=(
            "CRIT Rate+3.8%",  # 97.7% -> max
            "CRIT DMG+7.0%",   # 90.1% -> high
            "ATK+4.7%",        # 80.6% -> mid
            "HP+4.1%",         # 70.3% -> low
        ),
        set_name="Noblesse Oblige",
        two_piece_text="2-Piece Set: Elemental Burst DMG +20%.",
        full_frame_16_9=False,
    )
    res_tiers = scorer_client.post(
        "/api/artifacts/scan",
        json={"image_base64": _pil_to_b64(img_tiers)},
    )
    assert res_tiers.status_code == 200, res_tiers.text
    subs = _substat_map(res_tiers.json())
    assert subs["critRate_"]["roll_tier"] == "max"
    assert subs["critRate_"]["estimated_rolls"] == 1
    assert subs["critDMG_"]["roll_tier"] == "high"
    assert subs["atk_"]["roll_tier"] == "mid"
    assert subs["hp_"]["roll_tier"] == "low"

    # 4-star artifact at +8 has max_level=16 -> only 2 remaining triggers (+12, +16)
    img_4star = render_artifact_card_image(
        width=650,
        height=840,
        piece_name="Instructor's Brooch",
        slot_label="Flower of Life",
        main_stat_label="HP",
        main_stat_value="2,200",
        rarity=4,
        level=8,
        substats=(
            "CRIT Rate+3.1%",
            "CRIT DMG+6.2%",
            "Elemental Mastery+19",
            "Energy Recharge+5.2%",
        ),
        set_name="Instructor",
        two_piece_text="2-Piece Set: Increases Elemental Mastery by 80.",
        full_frame_16_9=False,
    )
    res_4star = scorer_client.post(
        "/api/artifacts/scan",
        json={"image_base64": _pil_to_b64(img_4star)},
    )
    assert res_4star.status_code == 200, res_4star.text
    d4 = res_4star.json()
    assert d4["rarity"] == 4
    assert d4["level"] == 8
    assert d4["projected_min_rv"] == pytest.approx(d4["rv_percent"] + 140.0, abs=0.2)
    assert d4["projected_max_rv"] == pytest.approx(d4["rv_percent"] + 200.0, abs=0.2)


def test_wrong_main_stat_penalty_caps_build_match_score(
    scorer_client: TestClient,
) -> None:
    # DEF% Goblet on Emblem of Severed Fate despite strong crit substats
    img = render_artifact_card_image(
        width=650,
        height=840,
        piece_name="Scarlet Vessel",
        slot_label="Goblet of Eonothem",
        main_stat_label="DEF",
        main_stat_value="58.3%",
        rarity=5,
        level=20,
        substats=(
            "CRIT Rate+10.5%",
            "CRIT DMG+21.0%",
            "Energy Recharge+11.0%",
            "ATK+5.3%",
        ),
        set_name="Emblem of Severed Fate",
        two_piece_text="2-Piece Set: Energy Recharge +20%.",
        full_frame_16_9=False,
    )
    res = scorer_client.post(
        "/api/artifacts/scan",
        json={"image_base64": _pil_to_b64(img)},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["main_stat_key"] == "def_"
    assert len(data["top_characters"]) == 3
    # Non-DEF-scaling Emblem characters (or all non-DEF goblet builds) must be capped <= 42.0
    for match in data["top_characters"]:
        if match["name"] not in {"Xilonen", "Albedo", "Itto", "Noelle", "Chiori", "Yun Jin"}:
            assert match["score"] <= 42.0
