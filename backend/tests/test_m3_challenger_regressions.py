from __future__ import annotations

import asyncio
import math
from pathlib import Path

import httpx
import numpy as np
import pytest

from app.config import Settings
from app.main import create_app
from app.schemas.map import PlayerPosition
from app.services.minimap_cv import (
    MinimapTrackerService,
    PositionSmoother,
    ReferenceMap,
    crop_minimap_from_frame,
    estimate_player_angle,
    match_minimap_to_world,
)


@pytest.mark.parametrize(
    ("resolution", "wx", "wy"),
    [
        ((1920, 1080), 520.0, -960.0),
        ((2560, 1440), 520.0, -960.0),
        ((1920, 1080), -2840.0, -1120.0),
        ((2560, 1440), -2840.0, -1120.0),
    ],
)
def test_minimap_cv_matches_curated_landmarks_at_1080p_and_1440p(
    resolution: tuple[int, int],
    wx: float,
    wy: float,
) -> None:
    """Regression: 1080p/1440p crops at curated landmarks must not jump to false peaks."""
    atlas = ReferenceMap.build_synthetic_atlas(1024)
    frame = atlas.render_synthetic_frame(wx, wy, 148.0, resolution=resolution)
    crop = crop_minimap_from_frame(frame)
    mx, my, conf = match_minimap_to_world(crop, atlas)
    assert conf >= 0.70
    assert abs(mx - wx) <= 48.0
    assert abs(my - wy) <= 48.0


def test_position_smoother_rejects_non_finite_confidence() -> None:
    """Regression: NaN/Inf confidence must be rejected rather than clamped to 1.0."""
    smoother = PositionSmoother(alpha=0.35, confidence_threshold=0.55)
    assert smoother.update(100.0, 100.0, 45.0, float("nan")) is None
    assert smoother.current is None
    assert smoother.update(100.0, 100.0, 45.0, float("inf")) is None
    assert smoother.current is None
    assert smoother.update(100.0, 100.0, 45.0, float("-inf")) is None
    assert smoother.current is None


@pytest.mark.parametrize("angle", [-1e-16, -1e-17, -1e-18, -0.0, 0.0, 360.0])
def test_player_position_normalizes_boundary_angles_strictly_below_360(
    angle: float,
) -> None:
    """Regression: tiny negative floats where (angle % 360.0) == 360.0 must wrap cleanly to 0.0."""
    pos = PlayerPosition(x=0.0, y=0.0, angle=angle, confidence=0.9)
    assert 0.0 <= pos.angle < 360.0
    assert pos.angle == 0.0


async def test_tracker_start_stop_broadcasts_status_in_state_transition_order(
    tmp_path: Path,
) -> None:
    """Regression: concurrent start/stop must broadcast status in transition order."""

    class YieldingWsHub:
        def __init__(self) -> None:
            self.events: list[tuple[str, bool]] = []

        async def broadcast_player_position(self, pos: PlayerPosition) -> None:
            await asyncio.sleep(0)

        async def broadcast_tracker_status(self, status: object) -> None:
            running = bool(status.running)  # type: ignore[attr-defined]
            await asyncio.sleep(0.03 if running else 0.005)
            self.events.append(("tracker_status", running))

    settings = Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "race.db"))
    hub = YieldingWsHub()
    svc = MinimapTrackerService(settings, hub)  # type: ignore[arg-type]

    t_start = asyncio.create_task(svc.start())
    await asyncio.sleep(0.005)
    t_stop = asyncio.create_task(svc.stop())
    await asyncio.gather(t_start, t_stop)

    assert svc.status().running is False
    assert hub.events == [("tracker_status", True), ("tracker_status", False)]


def test_minimap_cv_8_compass_directions_and_noise_rejection() -> None:
    """Verify all 8 compass headings and rejection of uniform/gaussian noise and non-16:9 blanks."""
    atlas = ReferenceMap.build_synthetic_atlas(1024)
    for deg in (0.0, 45.0, 90.0, 135.0, 180.0, 225.0, 270.0, 315.0):
        patch = atlas.render_synthetic_minimap_patch(920.0, 1180.0, deg)
        est = estimate_player_angle(patch)
        diff = abs(((est - deg + 540.0) % 360.0) - 180.0)
        assert diff <= 10.0

    rng = np.random.default_rng(123)
    for frame in (
        np.zeros((1080, 1920, 3), dtype=np.uint8),
        np.full((1080, 1920, 3), 255, dtype=np.uint8),
        rng.integers(0, 256, size=(1080, 1920, 3), dtype=np.uint8),
        rng.integers(0, 256, size=(480, 640, 3), dtype=np.uint8),
        rng.integers(0, 256, size=(1080, 2560, 3), dtype=np.uint8),
    ):
        crop = crop_minimap_from_frame(frame)
        _, _, conf = match_minimap_to_world(crop, atlas)
        assert conf < 0.55


async def test_map_pins_concurrent_http_crud_under_sqlite(tmp_path: Path) -> None:
    """Stress concurrent POST/PATCH/DELETE/GET requests on map_pins against shared SQLite."""
    settings = Settings(MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "conc_pins.db"))
    app = create_app(settings, ws_interval_seconds=60.0)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://127.0.0.1:8000", headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        posts = await asyncio.gather(
            *(
                client.post(
                    "/api/map/pins",
                    json={"title": f"Conc-{i}", "x": float(i * 40), "y": float(-i * 40)},
                )
                for i in range(20)
            )
        )
        assert all(r.status_code == 201 for r in posts)
        ids = [r.json()["id"] for r in posts]
        assert len(set(ids)) == 20

        mixed = await asyncio.gather(
            *(
                [
                    client.patch(
                        f"/api/map/pins/{pid}",
                        json={"collected": True, "route_order": idx + 1},
                    )
                    for idx, pid in enumerate(ids[:10])
                ]
                + [client.delete(f"/api/map/pins/{pid}") for pid in ids[10:]]
                + [client.get("/api/map/pins") for _ in range(5)]
            )
        )
        assert all(r.status_code in (200, 204) for r in mixed)
        assert not math.isnan(posts[0].json()["x"])
