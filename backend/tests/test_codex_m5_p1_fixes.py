"""Regression tests for Codex Milestone 5 P1 blockers."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.schedule import get_open_domains
from app.services.weapon_ascension import load_weapons_full


def test_p1_1_every_catalog_weapon_matches_scheduled_domain_on_open_days() -> None:
    weapons = load_weapons_full()
    assert len(weapons) >= 200

    for weapon in weapons:
        for day in weapon.open_days:
            open_domains = get_open_domains(day)
            matching = [
                d
                for d in open_domains
                if d.category == "weapon"
                and d.domain_name.strip().lower() == weapon.domain_name.strip().lower()
                and d.series_name.strip().lower() == weapon.material_series.strip().lower()
            ]
            assert len(matching) == 1, (
                f"Weapon '{weapon.name}' ({weapon.domain_name} / {weapon.material_series}) "
                f"failed to match scheduled weapon domains on {day}"
            )


def test_p1_2_partial_range_weapon_builds_keep_all_four_domain_tiers(
    tmp_path: Path,
) -> None:
    app = create_app(
        Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "m5_p1_2.db"))
    )
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        # 1) Staff of Homa Lv 20 -> 20+ (only T2 required=5; T3, T4, T5 required=0)
        calc_20 = client.post(
            "/api/planner/weapons/calculate",
            json={
                "weapon_key": "staff_of_homa",
                "current_level": 20,
                "current_ascended": False,
                "target_level": 20,
                "target_ascended": True,
            },
        )
        assert calc_20.status_code == 200
        core_20 = calc_20.json()["core_materials"]
        assert [m["category"] for m in core_20] == [
            "weapon_domain_t2",
            "weapon_domain_t3",
            "weapon_domain_t4",
            "weapon_domain_t5",
        ]
        assert [m["required"] for m in core_20] == [5, 0, 0, 0]

        # 2) Staff of Homa Lv 80+ -> 90 (all 4 domain tiers required=0, still returned!)
        build_80 = client.post(
            "/api/planner/weapons/builds",
            json={
                "weapon_key": "staff_of_homa",
                "current_level": 80,
                "current_ascended": True,
                "target_level": 90,
            },
        )
        assert build_80.status_code == 201
        build_body = build_80.json()
        core_80 = build_body["core_materials"]
        assert [m["category"] for m in core_80] == [
            "weapon_domain_t2",
            "weapon_domain_t3",
            "weapon_domain_t4",
            "weapon_domain_t5",
        ]
        assert [m["required"] for m in core_80] == [0, 0, 0, 0]

        # Users can still record owned inventory on a 0-required tier
        t5_key = core_80[3]["key"]
        patch_res = client.patch(
            f"/api/planner/weapons/builds/{build_body['id']}/materials/{t5_key}",
            json={"owned_count": 3},
        )
        assert patch_res.status_code == 200
        patched_t5 = next(
            m for m in patch_res.json()["core_materials"] if m["key"] == t5_key
        )
        assert patched_t5["owned"] == 3
        assert patched_t5["required"] == 0
