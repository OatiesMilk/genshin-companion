import asyncio
import json
import threading
from pathlib import Path
from unittest.mock import AsyncMock

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.routers.ws import WebSocketHub
from app.services import minimap_cv as cv
from app.services import underground_floors


def map_frame():
    rng = np.random.default_rng(456)
    atlas = np.full((1500, 1500, 3), (115, 143, 97), np.uint8)
    for x, y, r, c in rng.integers(0, 1500, (3000, 4)):
        cv2.circle(atlas, (x, y), r % 22 + 2, (60, int(c % 200 + 32), 75), -1)
    ref = cv.ReferenceMap.from_bgr(atlas, max_dim=1500)
    frame = atlas[300:1020, 100:1380].copy()
    cv2.fillPoly(
        frame, [np.int32([[645, 347], [635, 371], [645, 366], [655, 371]])], (255, 222, 32)
    )
    return ref, frame


def test_full_map_registration():
    ref, frame = map_frame()
    result = cv.match_full_map(cv2.resize(frame, (1920, 1080)), ref)
    assert result and result.confidence >= 0.78
    assert (result.x, result.y) == pytest.approx(ref.atlas_px_to_world(745, 659), abs=10)
    assert cv.match_full_map(ref.atlas_bgr[300:1020, 100:1380], ref) is None
    monkey_frame = cv2.resize(frame, (1920, 1080))
    assert cv._match_snapshot(
        frame=monkey_frame, monitor_index=1, reference_map=ref, active_map_key="teyvat",
        prev_coords=None, underground_dir=Path(),
        confidence_threshold=0.45, hold_fix=result,
    ) is result
    frame[:300] = 0
    frame[410:] = 0
    assert cv.match_full_map(frame, ref) is None


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    (tmp_path / "images").mkdir()
    cv2.imwrite(str(tmp_path / "images/8.png"), np.zeros((80, 80, 3), np.uint8))
    floor = dict(
        floor_id=8,
        name="Cave",
        width=80,
        height=80,
        world_bounds=[0, 0, 80, 80],
        lat_lng_bounds=[[0, 0], [5, 5]],
    )
    (tmp_path / "floors.json").write_text(json.dumps({"floors": [floor]}))
    monkeypatch.setattr(underground_floors, "DEFAULT_UNDERGROUND_DIR", tmp_path)
    return tmp_path


def test_floor_api(catalog):
    app = create_app(
        Settings(_env_file=None, MOCK_MODE=True, DATABASE_PATH=str(catalog / "test.db"))
    )
    path = "/api/map/tracker/"
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        for action in ("floor-lock", "quick-sync"):
            assert client.post(path + action, json={"floor_id": 8}).status_code == 403
        client.headers["X-Genshin-Companion-Action"] = "api"
        for value in [True, 99, "8"]:
            assert client.post(path + "floor-lock", json={"floor_id": value}).status_code == 422
        res = client.post(path + "floor-lock", json={"floor_id": 8})
        assert res.json()["locked_floor_id"] == 8
        assert client.post(path + "quick-sync").status_code == 409
        assert client.post(path + "stop").json()["locked_floor_id"] is None


async def test_lock_pin_reload_and_unlock(catalog, monkeypatch):
    ref, frame = map_frame()
    hub = AsyncMock(spec=WebSocketHub)
    tracker = cv.MinimapTrackerService(Settings(_env_file=None, MOCK_MODE=True), hub, ref)
    await tracker.set_floor_lock(8)
    assert hub.broadcast_tracker_status.call_args.args[0].locked_floor_id == 8
    monkeypatch.setattr(cv, "match_minimap_to_world", lambda *a, **k: (300, 200, 0.99))
    calls = []

    def cave(_, floors, *args, **kwargs):
        calls.append([f.floor_id for f in floors])
        return None

    monkeypatch.setattr(cv, "match_minimap_against_underground_floors", cave)
    frame = np.random.default_rng(1).integers(0, 255, frame.shape, np.uint8)
    assert tracker.process_frame(frame) is None
    assert calls == [[8]]
    await tracker.set_floor_lock(None)
    assert tracker.process_frame(frame).x == 300
    await tracker.set_floor_lock(8)
    assert (await tracker.switch_map("enkanomiya")).locked_floor_id is None
    await tracker.switch_map("teyvat")
    await tracker.set_floor_lock(8)
    (catalog / "images/8.png").unlink()
    await tracker.reload_reference_maps()
    assert tracker.status().locked_floor_id is None


async def test_quick_sync_rejects_weak_or_invalid_and_snaps(monkeypatch):
    ref, frame = map_frame()
    tracker = cv.MinimapTrackerService(
        Settings(_env_file=None, MOCK_MODE=False), WebSocketHub(), ref
    )
    tracker._running = True
    monkeypatch.setattr(cv, "capture_minimap_monitor_frame", lambda *_: frame)
    for x, conf in [(1, 0.779), (4500, 0.99), (1, float("nan"))]:
        monkeypatch.setattr(
            cv, "match_full_map", lambda *_, x=x, conf=conf: cv._RawCvMatch(x, 2, 0, conf, "teyvat")
        )
        with pytest.raises(ValueError):
            await tracker.quick_sync()
        assert tracker.status().last_position is None
    monkeypatch.setattr(cv, "match_full_map", lambda *_: cv._RawCvMatch(42, 2, 0, 0.91, "teyvat"))
    assert (await tracker.quick_sync()).last_position.x == 42


@pytest.mark.parametrize("live_confidence", [0.98, 0.1, None])
async def test_late_sync_only_yields_to_accepted_live_fix(monkeypatch, live_confidence):
    hub = AsyncMock(spec=WebSocketHub)
    tracker = cv.MinimapTrackerService(
        Settings(_env_file=None, MOCK_MODE=False, HDR_MODE="off"),
        hub, cv.ReferenceMap.build_synthetic_atlas(512),
    )
    tracker._running = True
    captured, release = threading.Event(), threading.Event()
    tick_done = asyncio.Event()
    manual = cv._RawCvMatch(42, 2, 0, 0.99, "teyvat")

    def full_map(*args):
        captured.set()
        assert release.wait(5)
        return manual

    def live(**kwargs):
        if live_confidence is None:
            raise RuntimeError("failed match")
        return cv._RawCvMatch(800, 50, 10, live_confidence, "teyvat")

    handle = tracker._handle_tick_result_locked

    async def observe(pos):
        await handle(pos)
        tick_done.set()

    monkeypatch.setattr(tracker, "_handle_tick_result_locked", observe)
    monkeypatch.setattr(cv, "capture_minimap_monitor_frame", lambda *_: np.zeros((8, 8, 3)))
    monkeypatch.setattr(cv, "match_full_map", full_map)
    monkeypatch.setattr(cv, "_match_snapshot", live)
    sync = asyncio.create_task(tracker.quick_sync())
    try:
        assert await asyncio.to_thread(captured.wait, 3)
        tracker._task = asyncio.create_task(tracker._run_loop())
        await asyncio.wait_for(tick_done.wait(), 3)
        before = tracker.status().last_position
        release.set()
        if live_confidence == 0.98:
            with pytest.raises(ValueError, match="Stale sync"):
                await sync
            assert before.x == 800
            assert tracker.status().last_position == before
            assert tracker._full_map_fix is None
        else:
            assert before is None
            assert (await sync).last_position.x == manual.x
            assert tracker._full_map_fix is manual
        expected = tracker.status().last_position
        assert tracker.smoother.current == expected
        assert hub.broadcast_player_position.await_args.args[0] == expected
    finally:
        release.set()
        await tracker.stop()
        await asyncio.gather(sync, return_exceptions=True)
