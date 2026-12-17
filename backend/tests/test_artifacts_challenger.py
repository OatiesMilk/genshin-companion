from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
import os
import sys
import time
from io import BytesIO
from pathlib import Path

import cv2
import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import DATA_DIR, Settings
from app.main import create_app
from app.routers.artifacts import run_hotkey_scan
from app.services import good_export, ocr_scorer
from app.services.hotkey import HotkeyListener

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


def _pil_to_bgr(img: Image.Image) -> np.ndarray:
    return cv2.cvtColor(np.array(img.convert("RGB"), dtype=np.uint8), cv2.COLOR_RGB2BGR)


def _pil_to_b64(img: Image.Image) -> str:
    buf = BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_parser_tricky_stats_apostrophes_and_4line_vs_3line_plus0() -> None:
    # Flower +20 with 4,780 HP main stat + 1,046 flat HP substat + HP 5.3% + DEF +23 vs DEF +7.3%
    parsed_flower = ocr_scorer.parse_artifact_lines(
        [
            "Gladiator's Nostalgia",
            "Flower of Life",
            "HP",
            "4,780",
            "+20",
            "• HP+1,046",
            "• HP+5.3%",
            "• DEF +23",
            "• DEF +7.3%",
            "Gladiators Finale:",
            "2-Piece Set: ATK +18%.",
        ]
    )
    assert parsed_flower.slot == "flower"
    assert parsed_flower.set_name == "Gladiator's Finale"
    assert parsed_flower.level == 20
    assert parsed_flower.main_stat_key == "hp"
    assert parsed_flower.main_stat_value == 4780.0
    assert dict(parsed_flower.substats) == {
        "hp": 1046.0,
        "hp_": 5.3,
        "def": 23.0,
        "def_": 7.3,
    }

    # Noisy DEF +23 vs DEF 7,3 (dropped '+' and '%' with comma decimal) + curly apostrophe set
    parsed_noisy = ocr_scorer.parse_artifact_lines(
        [
            "Plume of Death",
            "ATK 311",
            "★★★★★",
            "+16",
            "DEF 23",
            "DEF 7,3",
            "CRIT Rate 3,5%",
            "CRIT DMG 14 . 0 %",
            "Shimenawa’s Reminiscence:",
            "2-Piece Set: ATK +18%.",
        ]
    )
    assert parsed_noisy.set_name == "Shimenawa's Reminiscence"
    assert dict(parsed_noisy.substats) == {
        "def": 23.0,
        "def_": 7.3,
        "critRate_": 3.5,
        "critDMG_": 14.0,
    }

    # 4-line +0 vs 3-line +0 projections: 4-line has strictly higher max and avg projected CV
    three_line = ocr_scorer.score_parsed_artifact(
        ocr_scorer.ParsedArtifactData(
            set_name="Golden Troupe",
            slot="sands",
            rarity=5,
            level=0,
            main_stat_key="atk_",
            main_stat_value=7.0,
            substats=[("critRate_", 3.9), ("critDMG_", 7.8), ("enerRech_", 5.8)],
            raw_ocr_text="",
        ),
        source_mode="fixture",
    )
    four_line = ocr_scorer.score_parsed_artifact(
        ocr_scorer.ParsedArtifactData(
            set_name="Golden Troupe",
            slot="sands",
            rarity=5,
            level=0,
            main_stat_key="atk_",
            main_stat_value=7.0,
            substats=[("critRate_", 3.9), ("critDMG_", 7.8), ("enerRech_", 5.8), ("hp_", 5.3)],
            raw_ocr_text="",
        ),
        source_mode="fixture",
    )
    assert four_line.projected_max_cv > three_line.projected_max_cv
    assert four_line.projected_avg_cv > three_line.projected_avg_cv
    assert three_line.projected_max_rv == pytest.approx(three_line.rv_percent + 500.0)
    assert four_line.projected_max_rv == pytest.approx(four_line.rv_percent + 500.0)


@pytest.mark.parametrize(
    ("name", "render_kwargs", "expected"),
    [
        (
            "1080p_flower_4780_hp_1046_hp_pct_def",
            {
                "width": 1920,
                "height": 1080,
                "piece_name": "Gladiator's Nostalgia",
                "slot_label": "Flower of Life",
                "main_stat_label": "HP",
                "main_stat_value": "4,780",
                "rarity": 5,
                "level": 20,
                "substats": ("HP+1,046", "HP+5.3%", "DEF+23", "DEF+7.3%"),
                "set_name": "Gladiator's Finale",
                "two_piece_text": "2-Piece Set: ATK +18%.",
                "full_frame_16_9": True,
            },
            (
                "Gladiator's Finale",
                "flower",
                20,
                "hp",
                4780.0,
                {"hp": 1046.0, "hp_": 5.3, "def": 23.0, "def_": 7.3},
            ),
        ),
        (
            "1080p_4line_plus0_shimenawa_er",
            {
                "width": 1920,
                "height": 1080,
                "piece_name": "Hopeful Heart",
                "slot_label": "Sands of Eon",
                "main_stat_label": "Energy Recharge",
                "main_stat_value": "51.8%",
                "rarity": 5,
                "level": 0,
                "substats": (
                    "CRIT Rate+3.9%",
                    "CRIT DMG+7.8%",
                    "ATK+5.3%",
                    "Elemental Mastery+23",
                ),
                "set_name": "Shimenawa's Reminiscence",
                "two_piece_text": "2-Piece Set: ATK +18%.",
                "full_frame_16_9": True,
            },
            (
                "Shimenawa's Reminiscence",
                "sands",
                0,
                "enerRech_",
                51.8,
                {"critRate_": 3.9, "critDMG_": 7.8, "atk_": 5.3, "eleMas": 23.0},
            ),
        ),
        (
            "1440p_physical_goblet_noblesse",
            {
                "width": 2560,
                "height": 1440,
                "piece_name": "Royal Silver Urn",
                "slot_label": "Goblet of Eonothem",
                "main_stat_label": "Physical DMG Bonus",
                "main_stat_value": "58.3%",
                "rarity": 5,
                "level": 20,
                "substats": ("CRIT Rate+10.5%", "CRIT DMG+14.0%", "ATK+19", "DEF+7.3%"),
                "set_name": "Noblesse Oblige",
                "two_piece_text": "2-Piece Set: Elemental Burst DMG +20%.",
                "full_frame_16_9": True,
            },
            (
                "Noblesse Oblige",
                "goblet",
                20,
                "physical_dmg_",
                58.3,
                {"critRate_": 10.5, "critDMG_": 14.0, "atk": 19.0, "def_": 7.3},
            ),
        ),
        (
            "4k_em_sands_cinder_city",
            {
                "width": 3840,
                "height": 2160,
                "piece_name": "Beast Tamer's Talisman",
                "slot_label": "Sands of Eon",
                "main_stat_label": "Elemental Mastery",
                "main_stat_value": "187",
                "rarity": 5,
                "level": 20,
                "substats": ("Energy Recharge+16.2%", "CRIT Rate+7.0%", "DEF+23", "HP+5.8%"),
                "set_name": "Scroll of the Hero of Cinder City",
                "two_piece_text": "2-Piece Set: Regenerates 6 Elemental Energy.",
                "full_frame_16_9": True,
            },
            (
                "Scroll of the Hero of Cinder City",
                "sands",
                20,
                "eleMas",
                187.0,
                {"enerRech_": 16.2, "critRate_": 7.0, "def": 23.0, "hp_": 5.8},
            ),
        ),
    ],
)
def test_ocr_end_to_end_1080p_1440p_4k_and_warm_latency(
    name: str,
    render_kwargs: dict,
    expected: tuple[str, str, int, str, float, dict[str, float]],
) -> None:
    bgr = _pil_to_bgr(render_artifact_card_image(**render_kwargs))
    # Prime ONNX dynamic tensor shapes for this frame geometry, then measure steady-state warm scan
    _ = ocr_scorer.run_ocr_on_frame(bgr)
    t0 = time.perf_counter()
    parsed = ocr_scorer.run_ocr_on_frame(bgr)
    scored = ocr_scorer.score_parsed_artifact(parsed, source_mode="ocr")
    elapsed = time.perf_counter() - t0

    exp_set, exp_slot, exp_lvl, exp_mk, exp_mv, exp_subs = expected
    assert scored.set == exp_set, name
    assert scored.slot == exp_slot, name
    assert scored.level == exp_lvl, name
    assert scored.main_stat_key == exp_mk, name
    assert scored.main_stat_value == pytest.approx(exp_mv, abs=0.1), name
    assert {s.key: s.value for s in scored.substats} == exp_subs, name
    max_latency = 3.0 if os.environ.get("CI") == "true" else 1.5
    assert elapsed < max_latency, (
        f"Warm OCR+score latency exceeded {max_latency:.1f}s for {name}: {elapsed:.3f}s"
    )


def test_good_v2_schema_all_slots_stats_and_build_matcher_integrity() -> None:
    valid_slots = ("flower", "plume", "sands", "goblet", "circlet")
    all_stat_keys = (
        "hp",
        "hp_",
        "atk",
        "atk_",
        "def",
        "def_",
        "eleMas",
        "enerRech_",
        "critRate_",
        "critDMG_",
        "heal_",
        "pyro_dmg_",
        "hydro_dmg_",
        "electro_dmg_",
        "cryo_dmg_",
        "dendro_dmg_",
        "anemo_dmg_",
        "geo_dmg_",
        "physical_dmg_",
    )

    builds = json.loads((DATA_DIR / "artifact_builds.json").read_text(encoding="utf-8"))
    characters = json.loads((DATA_DIR / "characters.json").read_text(encoding="utf-8"))
    assert len(builds) >= 24
    assert {c["name"] for c in characters}.issubset({b["name"] for b in builds})

    for build in builds:
        for set_name in build.get("preferred_sets", []) + build.get("acceptable_sets", []):
            assert set_name in good_export.ARTIFACT_SET_KEY_MAP
        for slot, keys in build.get("preferred_main_stats", {}).items():
            assert slot in valid_slots
            assert all(k in all_stat_keys for k in keys)
        assert all(k in all_stat_keys for k in build.get("substat_weights", {}))

    scored_items = []
    for idx, stat_key in enumerate(all_stat_keys):
        slot = (
            "flower"
            if stat_key == "hp"
            else (
                "plume"
                if stat_key == "atk"
                else (
                    "circlet"
                    if stat_key in ("critRate_", "critDMG_", "heal_")
                    else ("goblet" if stat_key.endswith("_dmg_") else "sands")
                )
            )
        )
        sub_keys = [k for k in ocr_scorer.ALL_SUBSTAT_KEYS if k != stat_key][:4]
        parsed = ocr_scorer.ParsedArtifactData(
            set_name=list(good_export.ARTIFACT_SET_KEY_MAP.keys())[idx],
            slot=slot,
            rarity=5,
            level=20,
            main_stat_key=stat_key,
            main_stat_value=46.6 if good_export.is_percent_stat(stat_key) else 187.0,
            substats=[(k, 5.3 if good_export.is_percent_stat(k) else 23.0) for k in sub_keys],
            raw_ocr_text="",
        )
        scored_items.append(
            ocr_scorer.score_parsed_artifact(parsed, source_mode="ocr", artifact_id=idx + 1)
        )

    exported = good_export.build_good_export(scored_items).model_dump(mode="json")
    assert exported["format"] == "GOOD"
    assert exported["version"] == 2
    assert exported["source"] == "Genshin Companion"
    assert {a["slotKey"] for a in exported["artifacts"]} == set(valid_slots)
    assert {a["mainStatKey"] for a in exported["artifacts"]} == set(all_stat_keys)
    for art in exported["artifacts"]:
        assert set(art.keys()) == {
            "setKey",
            "slotKey",
            "level",
            "rarity",
            "mainStatKey",
            "location",
            "lock",
            "substats",
        }
        assert art["location"] == ""
        assert art["lock"] is False


async def test_concurrent_scans_and_image_validation_boundaries(tmp_path: Path) -> None:
    app = create_app(Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "concurrent.db")))
    fixture_b64 = base64.b64encode(
        (FIXTURES_DIR / "artifact_1080p_emblem_sands_20.png").read_bytes()
    ).decode("ascii")

    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://127.0.0.1:8000", headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        # Dimension limits (>8192 width or height), empty data URI, non-image bytes -> 422
        wide_b64 = _pil_to_b64(Image.new("RGB", (8193, 10), (20, 26, 38)))
        tall_b64 = _pil_to_b64(Image.new("RGB", (10, 8193), (20, 26, 38)))
        assert (
            await client.post("/api/artifacts/scan", json={"image_base64": wide_b64})
        ).status_code == 422
        assert (
            await client.post("/api/artifacts/scan", json={"image_base64": tall_b64})
        ).status_code == 422
        assert (
            await client.post(
                "/api/artifacts/scan", json={"image_base64": "data:image/png;base64,"}
            )
        ).status_code == 422

        # Concurrent mixed valid + invalid scan requests
        responses = await asyncio.gather(
            client.post("/api/artifacts/scan", json={}),
            client.post("/api/artifacts/scan", json={"image_base64": fixture_b64}),
            client.post("/api/artifacts/scan", json={"image_base64": "bad-base64"}),
            client.post("/api/artifacts/scan", json={}),
            client.post("/api/artifacts/scan", json={"image_base64": fixture_b64}),
            client.post("/api/artifacts/scan", json={"fixture_name": "does_not_exist"}),
        )
        assert [r.status_code for r in responses] == [200, 200, 422, 200, 200, 422]
        history = (await client.get("/api/artifacts/history")).json()
        assert history["total"] == 4


def test_monitor_fallback_503_ws_error_and_hotkey_degradation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Out-of-range MONITOR_INDEX falls back cleanly to monitor 1
    grabbed_monitors: list[dict] = []

    class _SingleMonitorMSS:
        monitors = [
            {"left": 0, "top": 0, "width": 64, "height": 64},
            {"left": 0, "top": 0, "width": 64, "height": 64},
        ]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def grab(self, mon: dict):
            grabbed_monitors.append(mon)
            return np.zeros((64, 64, 4), dtype=np.uint8)

    monkeypatch.setattr(ocr_scorer.mss, "mss", lambda: _SingleMonitorMSS())
    frame = ocr_scorer.capture_monitor_frame(99)
    assert frame.shape == (64, 64, 3)
    assert len(grabbed_monitors) == 1

    # 2. Screen capture failure returns 503 on REST and broadcasts artifact_error on hotkey scan
    class _EmptyMSS:
        monitors: list[dict] = []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(ocr_scorer.mss, "mss", lambda: _EmptyMSS())
    live_app = create_app(Settings(MOCK_MODE=False, DATABASE_PATH=str(tmp_path / "live_err.db")))
    with TestClient(
        live_app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc:
        assert tc.post("/api/artifacts/scan").status_code == 503
        with tc.websocket_connect("ws://127.0.0.1:8000/ws") as ws:
            _ = ws.receive_json()
            assert tc.portal is not None
            tc.portal.call(
                lambda: run_hotkey_scan(
                    artifact_service=live_app.state.artifact_service,
                    scan_lock=live_app.state.artifact_scan_lock,
                    db=live_app.state.db,
                    ws_hub=live_app.state.ws_hub,
                )
            )
            ws_err = ws.receive_json()
            assert ws_err["type"] == "artifact_error"
            assert "detail" in ws_err["payload"]

    # 3. Invalid hotkey string degrades gracefully in HotkeyListener & app lifespan
    invalid_app = create_app(
        Settings(
            MOCK_MODE=True,
            DATABASE_PATH=str(tmp_path / "invalid_hk.db"),
            ARTIFACT_HOTKEY="INVALID_KEY",
        ),
        enable_hotkey=True,
    )
    with TestClient(
        invalid_app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as tc_hk:
        cfg = tc_hk.get("/api/artifacts/config").json()
        assert cfg["hotkey"] == "INVALID_KEY"
        assert cfg["hotkey_enabled"] is False


async def test_hotkey_listener_start_stop_and_invalid_specs() -> None:
    loop = asyncio.get_running_loop()

    async def _noop() -> None:
        return None

    for bad_spec in ("", "   ", "BOGUS_KEY", "F25", "META+F9"):
        listener = HotkeyListener(bad_spec, _noop, loop)
        assert listener.start() is False
        assert listener.is_registered is False
        listener.stop()

    if sys.platform == "win32":
        hl1 = HotkeyListener("CTRL+ALT+F12", _noop, loop, hotkey_id=95)
        try:
            assert hl1.start() is True
            assert hl1.is_registered is True
            hl2 = HotkeyListener("CTRL+ALT+F12", _noop, loop, hotkey_id=96)
            assert hl2.start() is False
            assert hl2.is_registered is False
            hl2.stop()
        finally:
            hl1.stop()
            assert hl1.is_registered is False
