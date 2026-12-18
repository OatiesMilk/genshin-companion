"""100% offline tests for Phase 1: Auto HoYoLAB public map version check & atomic asset sync."""

from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.main import create_app
from app.routers.ws import WebSocketHub
from app.services import exploration_layers as exploration_layers_service
from app.services import map_sync as map_sync_service
from app.services import underground_floors as underground_floors_service
from app.services.map_sync import MapAssetSyncService
from app.services.minimap_cv import MinimapTrackerService


def _webp_bytes(color: tuple[int, int, int, int] = (40, 110, 160, 255)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (256, 256), color).save(buf, format="WEBP")
    return buf.getvalue()


def _png_bytes(color: tuple[int, int, int] = (40, 110, 160)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (256, 256), color).save(buf, format="PNG")
    return buf.getvalue()


def _sample_info_payload(map_version: str = "ver_2026_12") -> dict:
    return {
        "data": {
            "info": {
                "detail_v2": {
                    "map_version": map_version,
                    "total_size": [4096, 4096],
                    "padding": [0, 0],
                    "original_map_size": [2048, 2048],
                    "origin": [2048, 2048],
                }
            }
        }
    }


def _sample_points_payload() -> dict:
    return {
        "data": {
            "point_list": [
                {"id": 10, "label_id": 3, "x_pos": 0.0, "y_pos": 0.0},
                {"id": 20, "label_id": 833, "x_pos": 256.0, "y_pos": -256.0},
            ]
        }
    }


def _sample_point_group_payload() -> dict:
    return {
        "data": {
            "list": [
                {
                    "id": 90,
                    "underground_entrance_x_pos": 0.0,
                    "underground_entrance_y_pos": 0.0,
                    "floors": [
                        {
                            "id": 349,
                            "floor_name": "Novokitezhgrad",
                            "floor_name_short": "NK",
                            "overlay": {
                                "url": "https://act-upload.hoyoverse.com/map_manage/349.png",
                                "l_x": -128.0,
                                "l_y": -128.0,
                                "r_x": 128.0,
                                "r_y": 128.0,
                                "width": 256,
                                "height": 256,
                            },
                        }
                    ],
                }
            ]
        }
    }


@pytest.mark.asyncio
async def test_map_sync_mock_mode_never_fetches_network(tmp_path: Path) -> None:
    def _fail_fetch(_url: str) -> bytes:
        raise AssertionError("fetch_bytes must not be called when MOCK_MODE=true")

    map_dir = tmp_path / "map"
    map_dir.mkdir(parents=True)
    (map_dir / "teyvat_meta.json").write_text(
        json.dumps(
            {
                "map_version": "local_v1",
                "res_tier": "N3",
                "origin_native": [2048, 2048],
                "crop_x0_native": 0.0,
                "crop_y0_native": 0.0,
                "side_native": 4096.0,
                "canvas_size": 4096,
            }
        ),
        encoding="utf-8",
    )

    svc = MapAssetSyncService(
        Settings(_env_file=None, MOCK_MODE=True),
        map_dir=map_dir,
        fetch_bytes=_fail_fetch,
    )
    st = await svc.check_status(force=True)
    assert st.state == "idle"
    assert st.local_version == "local_v1"
    assert st.latest_version == "local_v1"
    assert st.update_available is False

    synced = await svc.start_sync()
    assert synced.state == "completed"
    assert synced.update_available is False
    assert synced.progress_percent == 100.0


@pytest.mark.asyncio
async def test_map_sync_check_ttl_force_atomic_commit_and_hot_reload(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    map_dir = tmp_path / "map"
    map_dir.mkdir(parents=True)
    (map_dir / "teyvat_meta.json").write_text(
        json.dumps(
            {
                "map_version": "old_ver_1",
                "res_tier": "N3",
                "origin_native": [2048, 2048],
                "crop_x0_native": 0.0,
                "crop_y0_native": 0.0,
                "side_native": 4096.0,
                "canvas_size": 1024,
            }
        ),
        encoding="utf-8",
    )
    old_png = _webp_bytes((10, 20, 30, 255))
    (map_dir / "teyvat.png").write_bytes(old_png)

    tile_bytes = _webp_bytes((35, 130, 175, 255))
    fetch_calls: list[str] = []
    remote_version = "new_ver_2"

    def _fake_fetch(url: str) -> bytes:
        fetch_calls.append(url)
        if "map/info" in url:
            return json.dumps(_sample_info_payload(remote_version)).encode("utf-8")
        if "point/list" in url:
            return json.dumps(_sample_points_payload()).encode("utf-8")
        if "point_group" in url:
            return json.dumps(_sample_point_group_payload()).encode("utf-8")
        if url.endswith("_N3.webp"):
            return tile_bytes
        raise AssertionError(f"Unexpected URL fetched: {url}")

    monkeypatch.setattr(
        exploration_layers_service,
        "DEFAULT_LAYERS_CACHE_PATH",
        map_dir / "exploration_layers.json",
    )
    monkeypatch.setattr(
        underground_floors_service,
        "DEFAULT_UNDERGROUND_DIR",
        map_dir / "underground",
    )

    svc = MapAssetSyncService(
        Settings(_env_file=None, MOCK_MODE=False),
        map_dir=map_dir,
        fetch_bytes=_fake_fetch,
        check_ttl_seconds=3600.0,
    )

    # 1. Check detects update & caches within TTL
    st1 = await svc.check_status(force=False)
    assert st1.local_version == "old_ver_1"
    assert st1.latest_version == "new_ver_2"
    assert st1.update_available is True
    assert len(fetch_calls) == 1

    st_cached = await svc.check_status(force=False)
    assert st_cached.latest_version == "new_ver_2"
    assert len(fetch_calls) == 1

    # force=True re-fetches
    remote_version = "new_ver_3"
    st_forced = await svc.check_status(force=True)
    assert st_forced.latest_version == "new_ver_3"
    assert len(fetch_calls) == 2

    # 2. Full sync writes all 4 calibrated files atomically and hot-reloads tracker
    tracker = MinimapTrackerService(
        Settings(
            _env_file=None,
            MOCK_MODE=False,
            MAP_REFERENCE_PATH=str(map_dir / "teyvat.png"),
        ),
        WebSocketHub(),
    )
    old_epoch = tracker._state_epoch

    start_res = await svc.start_sync(tracker_service=tracker)
    assert start_res.state in ("syncing", "completed")
    for _ in range(80):
        if svc.status().state in ("completed", "error"):
            break
        await asyncio.sleep(0.02)

    final_st = svc.status()
    assert final_st.state == "completed", final_st.error
    assert final_st.local_version == "new_ver_3"
    assert final_st.latest_version == "new_ver_3"
    assert final_st.update_available is False
    assert final_st.progress_percent == 100.0

    # No leftover .tmp files
    assert list(map_dir.rglob("*.tmp")) == []

    # Verify all 4 written files & contents
    saved_meta = json.loads((map_dir / "teyvat_meta.json").read_text(encoding="utf-8"))
    assert saved_meta["map_version"] == "new_ver_3"
    assert saved_meta["canvas_size"] == 1024
    with Image.open(map_dir / "teyvat.png") as saved_img:
        assert saved_img.size == (1024, 1024)

    layers_data = json.loads((map_dir / "exploration_layers.json").read_text(encoding="utf-8"))
    assert len(layers_data["layers"]["waypoints"]["nodes"]) == 1
    assert layers_data["layers"]["oculi"]["nodes"][0]["subtype"] == "Cryoculus"

    floors_data = json.loads(
        (map_dir / "underground" / "floors.json").read_text(encoding="utf-8")
    )
    assert len(floors_data["floors"]) == 1
    assert floors_data["floors"][0]["floor_id"] == 349

    # Tracker reference hot-reloaded & epoch bumped
    assert tracker._state_epoch > old_epoch
    assert tracker.reference_map is not None
    await tracker.stop()


@pytest.mark.asyncio
async def test_map_sync_failure_preserves_existing_files_and_cleans_tmp(
    tmp_path: Path,
) -> None:
    map_dir = tmp_path / "map"
    ug_dir = map_dir / "underground"
    ug_dir.mkdir(parents=True)

    orig_png = b"ORIGINAL_PNG_SENTINEL"
    orig_meta = json.dumps({"map_version": "keep_v1", "res_tier": "N3", "canvas_size": 1024})
    orig_layers = '{"source":"keep","layers":{}}'
    orig_floors = '{"source":"keep","map_key":"teyvat","floors":[]}'

    (map_dir / "teyvat.png").write_bytes(orig_png)
    (map_dir / "teyvat_meta.json").write_text(orig_meta, encoding="utf-8")
    (map_dir / "exploration_layers.json").write_text(orig_layers, encoding="utf-8")
    (ug_dir / "floors.json").write_text(orig_floors, encoding="utf-8")

    tile_bytes = _webp_bytes((35, 130, 175, 255))

    def _failing_point_group_fetch(url: str) -> bytes:
        if "map/info" in url:
            return json.dumps(_sample_info_payload("broken_v2")).encode("utf-8")
        if "point/list" in url:
            return json.dumps(_sample_points_payload()).encode("utf-8")
        if "point_group" in url:
            raise RuntimeError("Simulated HoYoLAB CDN outage")
        return tile_bytes

    svc = MapAssetSyncService(
        Settings(_env_file=None, MOCK_MODE=False),
        map_dir=map_dir,
        fetch_bytes=_failing_point_group_fetch,
    )
    await svc.start_sync()
    for _ in range(80):
        if svc.status().state in ("completed", "error"):
            break
        await asyncio.sleep(0.02)

    st = svc.status()
    assert st.state == "error"
    assert "Simulated HoYoLAB CDN outage" in (st.error or "")
    assert (map_dir / "teyvat.png").read_bytes() == orig_png
    assert (map_dir / "teyvat_meta.json").read_text(encoding="utf-8") == orig_meta
    assert (map_dir / "exploration_layers.json").read_text(encoding="utf-8") == orig_layers
    assert (ug_dir / "floors.json").read_text(encoding="utf-8") == orig_floors
    assert list(map_dir.rglob("*.tmp")) == []

    # Rejects unsafe path traversal map_version cleanly
    with pytest.raises(ValueError, match="Invalid HoYoLAB map_version"):
        map_sync_service.extract_remote_map_version(_sample_info_payload("../evil"))


def test_map_assets_endpoints_and_origin_guard(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            _env_file=None,
            MOCK_MODE=True,
            DATABASE_PATH=str(tmp_path / "map_assets.db"),
        )
    )
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as client:
        st_res = client.get("/api/map/assets/status")
        assert st_res.status_code == 200
        assert st_res.json()["update_available"] is False

        # Untrusted Origin rejected with 403
        bad_sync = client.post(
            "/api/map/assets/sync",
            headers={"Origin": "https://evil.example"},
        )
        assert bad_sync.status_code == 403

        ok_sync = client.post(
            "/api/map/assets/sync",
            headers={"Origin": "http://localhost:5173"},
        )
        assert ok_sync.status_code == 200
        assert ok_sync.json()["state"] == "completed"


def _seed_old_map_generation(
    map_dir: Path,
    *,
    version: str = "old_ver_1",
) -> dict[Path, bytes]:
    ug_dir = map_dir / "underground"
    ug_dir.mkdir(parents=True, exist_ok=True)
    png_bytes = _webp_bytes((12, 24, 36, 255))
    meta_bytes = json.dumps(
        {
            "map_version": version,
            "res_tier": "N3",
            "origin_native": [2048, 2048],
            "crop_x0_native": 0.0,
            "crop_y0_native": 0.0,
            "side_native": 4096.0,
            "canvas_size": 1024,
        }
    ).encode("utf-8")
    layers_bytes = b'{"source":"old","layers":{}}'
    floors_bytes = b'{"source":"old","map_key":"teyvat","floors":[]}'

    targets: dict[Path, bytes] = {
        map_dir / "teyvat.png": png_bytes,
        map_dir / "teyvat_meta.json": meta_bytes,
        map_dir / "exploration_layers.json": layers_bytes,
        ug_dir / "floors.json": floors_bytes,
    }
    for path, content in targets.items():
        path.write_bytes(content)
    return targets


@pytest.mark.asyncio
async def test_map_sync_tile_timeout_aborts_before_publication_and_empty_tiles_succeed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    map_dir = tmp_path / "map"
    seeded = _seed_old_map_generation(map_dir, version="old_ver_1")
    monkeypatch.setattr(
        exploration_layers_service,
        "DEFAULT_LAYERS_CACHE_PATH",
        map_dir / "exploration_layers.json",
    )
    monkeypatch.setattr(
        underground_floors_service,
        "DEFAULT_UNDERGROUND_DIR",
        map_dir / "underground",
    )

    tracker = MinimapTrackerService(
        Settings(
            _env_file=None,
            MOCK_MODE=False,
            MAP_REFERENCE_PATH=str(map_dir / "teyvat.png"),
        ),
        WebSocketHub(),
    )
    old_epoch = tracker._state_epoch
    tile_bytes = _webp_bytes((45, 140, 185, 255))
    fail_populated_tile = True

    def _fetch(url: str) -> bytes:
        if "map/info" in url:
            return json.dumps(_sample_info_payload("new_ver_ok")).encode("utf-8")
        if "point/list" in url:
            return json.dumps(_sample_points_payload()).encode("utf-8")
        if "point_group" in url:
            return json.dumps(_sample_point_group_payload()).encode("utf-8")
        if fail_populated_tile and url.endswith("/1_1_N3.webp"):
            raise TimeoutError("Timed out reading populated tile 1_1")
        if url.endswith("/0_0_N3.webp"):
            req = httpx.Request("GET", url)
            raise httpx.HTTPStatusError(
                "404 Not Found",
                request=req,
                response=httpx.Response(404, request=req),
            )
        if url.endswith("/1_0_N3.webp"):
            return b""
        return tile_bytes

    svc = MapAssetSyncService(
        Settings(_env_file=None, MOCK_MODE=False),
        map_dir=map_dir,
        fetch_bytes=_fetch,
        tile_max_attempts=2,
        tile_retry_delay_seconds=0.0,
    )

    # Part A: Persistent tile timeout aborts before publication
    await svc.start_sync(tracker_service=tracker)
    for _ in range(100):
        if svc.status().state in ("completed", "error"):
            break
        await asyncio.sleep(0.01)

    failed_st = svc.status()
    assert failed_st.state == "error"
    assert failed_st.local_version == "old_ver_1"
    assert tracker._state_epoch == old_epoch
    for path, expected in seeded.items():
        assert path.read_bytes() == expected

    # Part B: Confirmed empty tiles (HTTP 404 & empty payload) succeed cleanly
    fail_populated_tile = False
    await svc.start_sync(tracker_service=tracker)
    for _ in range(100):
        if svc.status().state in ("completed", "error"):
            break
        await asyncio.sleep(0.01)

    ok_st = svc.status()
    assert ok_st.state == "completed", ok_st.error
    assert ok_st.local_version == "new_ver_ok"
    assert tracker._state_epoch > old_epoch
    await tracker.stop()


@pytest.mark.asyncio
async def test_map_sync_swap_failure_rolls_back_all_four_files_and_retries_cleanly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tile_bytes = _webp_bytes((50, 150, 200, 255))

    def _fetch(url: str) -> bytes:
        if "map/info" in url:
            return json.dumps(_sample_info_payload("new_v2")).encode("utf-8")
        if "point/list" in url:
            return json.dumps(_sample_points_payload()).encode("utf-8")
        if "point_group" in url:
            return json.dumps(_sample_point_group_payload()).encode("utf-8")
        return tile_bytes

    for fail_name in (
        "teyvat.png",
        "exploration_layers.json",
        "floors.json",
        "teyvat_meta.json",
    ):
        map_dir = tmp_path / f"case_{fail_name.replace('.', '_')}"
        seeded = _seed_old_map_generation(map_dir, version="old_v1")
        monkeypatch.setattr(
            exploration_layers_service,
            "DEFAULT_LAYERS_CACHE_PATH",
            map_dir / "exploration_layers.json",
        )
        monkeypatch.setattr(
            underground_floors_service,
            "DEFAULT_UNDERGROUND_DIR",
            map_dir / "underground",
        )

        svc = MapAssetSyncService(
            Settings(_env_file=None, MOCK_MODE=False),
            map_dir=map_dir,
            fetch_bytes=_fetch,
            tile_retry_delay_seconds=0.0,
        )
        orig_replace = svc._replace_file
        fault_state = {"active": True}

        def _faulty_replace(
            src: Path,
            dst: Path,
            *,
            _orig=orig_replace,
            _target=fail_name,
            _fault=fault_state,
        ) -> None:
            if _fault["active"] and dst.name == _target:
                raise PermissionError(f"Simulated lock on {dst.name}")
            _orig(src, dst)

        monkeypatch.setattr(svc, "_replace_file", _faulty_replace)

        await svc.start_sync()
        for _ in range(100):
            if svc.status().state in ("completed", "error"):
                break
            await asyncio.sleep(0.01)

        st = svc.status()
        assert st.state == "error"
        assert st.local_version == "old_v1"
        for path, expected in seeded.items():
            assert path.read_bytes() == expected, f"Mismatch for {path} when {fail_name} failed"
        assert not (map_dir / ".sync_journal.json").exists()
        assert not (map_dir / ".sync_backup").exists()
        assert not (map_dir / ".sync_staging").exists()
        assert list(map_dir.rglob("*.tmp")) == []

        # Recreated service also sees exact intact old generation
        recreated = MapAssetSyncService(
            Settings(_env_file=None, MOCK_MODE=False),
            map_dir=map_dir,
            fetch_bytes=_fetch,
        )
        assert recreated.status().local_version == "old_v1"
        for path, expected in seeded.items():
            assert path.read_bytes() == expected

        # Retry succeeds cleanly once lock clears
        fault_state["active"] = False
        await svc.start_sync()
        for _ in range(100):
            if svc.status().state in ("completed", "error"):
                break
            await asyncio.sleep(0.01)
        assert svc.status().state == "completed", svc.status().error
        assert svc.status().local_version == "new_v2"

    # Startup crash recovery rolls back partial files left under .sync_journal.json
    crash_dir = tmp_path / "crash_recovery"
    seeded_crash = _seed_old_map_generation(crash_dir, version="old_v1")
    backup_dir = crash_dir / ".sync_backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(crash_dir / "teyvat_meta.json", backup_dir / "teyvat_meta.json")
    shutil.copy2(crash_dir / "exploration_layers.json", backup_dir / "exploration_layers.json")
    (crash_dir / "teyvat_meta.json").write_text('{"map_version":"half_written"}', encoding="utf-8")
    (crash_dir / "exploration_layers.json").write_text('{"corrupt":true}', encoding="utf-8")
    (crash_dir / ".sync_journal.json").write_text(
        json.dumps(
            {
                "state": "committing",
                "entries": [
                    {
                        "target": "exploration_layers.json",
                        "backup": ".sync_backup/exploration_layers.json",
                        "existed": True,
                    },
                    {
                        "target": "teyvat_meta.json",
                        "backup": ".sync_backup/teyvat_meta.json",
                        "existed": True,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    recovered = MapAssetSyncService(
        Settings(_env_file=None, MOCK_MODE=False),
        map_dir=crash_dir,
        fetch_bytes=_fetch,
    )
    assert recovered.status().local_version == "old_v1"
    for path, expected in seeded_crash.items():
        assert path.read_bytes() == expected
    assert not (crash_dir / ".sync_journal.json").exists()


@pytest.mark.asyncio
async def test_map_sync_stale_check_cannot_clobber_active_or_terminal_sync(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    map_dir = tmp_path / "map"
    _seed_old_map_generation(map_dir, version="old_v1")
    monkeypatch.setattr(
        exploration_layers_service,
        "DEFAULT_LAYERS_CACHE_PATH",
        map_dir / "exploration_layers.json",
    )
    monkeypatch.setattr(
        underground_floors_service,
        "DEFAULT_UNDERGROUND_DIR",
        map_dir / "underground",
    )

    check_entered = threading.Event()
    check_release = threading.Event()
    worker_entered = threading.Event()
    worker_release = threading.Event()
    tile_bytes = _webp_bytes((40, 120, 170, 255))
    check_should_fail = False
    worker_should_fail = False

    def _fetch(url: str) -> bytes:
        if "map/info" in url:
            if not check_entered.is_set():
                check_entered.set()
                check_release.wait(timeout=5.0)
                if check_should_fail:
                    raise RuntimeError("Late check network failure")
            return json.dumps(_sample_info_payload("new_v2")).encode("utf-8")
        if url.endswith("_N3.webp"):
            worker_entered.set()
            worker_release.wait(timeout=5.0)
            if worker_should_fail:
                raise RuntimeError("Worker failed during sync")
            return tile_bytes
        if "point/list" in url:
            return json.dumps(_sample_points_payload()).encode("utf-8")
        if "point_group" in url:
            return json.dumps(_sample_point_group_payload()).encode("utf-8")
        raise AssertionError(url)

    # Case 1: Late check succeeds after sync starts; sync finishes completed
    svc = MapAssetSyncService(
        Settings(_env_file=None, MOCK_MODE=False),
        map_dir=map_dir,
        fetch_bytes=_fetch,
        check_ttl_seconds=0.0,
        tile_max_attempts=1,
        tile_retry_delay_seconds=0.0,
    )
    check_task = asyncio.create_task(svc.check_status(force=False))
    await asyncio.to_thread(check_entered.wait, 5.0)

    sync_start = await svc.start_sync()
    assert sync_start.state == "syncing"
    await asyncio.to_thread(worker_entered.wait, 5.0)

    check_release.set()
    late_res = await check_task
    assert late_res.state == "syncing"
    assert (await svc.check_status(force=False)).state == "syncing"

    worker_release.set()
    for _ in range(100):
        if svc.status().state in ("completed", "error"):
            break
        await asyncio.sleep(0.01)

    polled_terminal = await svc.check_status(force=False)
    assert polled_terminal.state == "completed"
    assert polled_terminal.local_version == "new_v2"

    # Case 2: Late check raises exception while worker is syncing and worker fails
    check_entered.clear()
    check_release.clear()
    worker_entered.clear()
    worker_release.clear()
    check_should_fail = True
    worker_should_fail = True

    svc2 = MapAssetSyncService(
        Settings(_env_file=None, MOCK_MODE=False),
        map_dir=map_dir,
        fetch_bytes=_fetch,
        check_ttl_seconds=0.0,
        tile_max_attempts=1,
        tile_retry_delay_seconds=0.0,
    )
    check_task2 = asyncio.create_task(svc2.check_status(force=False))
    await asyncio.to_thread(check_entered.wait, 5.0)
    await svc2.start_sync()
    await asyncio.to_thread(worker_entered.wait, 5.0)

    check_release.set()
    assert (await check_task2).state == "syncing"
    assert (await svc2.check_status(force=False)).state == "syncing"

    worker_release.set()
    for _ in range(100):
        if svc2.status().state in ("completed", "error"):
            break
        await asyncio.sleep(0.01)

    polled_err = await svc2.check_status(force=False)
    assert polled_err.state == "error"
    assert "Worker failed during sync" in (polled_err.error or "")


@pytest.mark.asyncio
async def test_map_sync_aclose_waits_for_worker_and_prevents_late_writes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    map_dir = tmp_path / "map"
    seeded = _seed_old_map_generation(map_dir, version="old_v1")
    monkeypatch.setattr(
        exploration_layers_service,
        "DEFAULT_LAYERS_CACHE_PATH",
        map_dir / "exploration_layers.json",
    )
    monkeypatch.setattr(
        underground_floors_service,
        "DEFAULT_UNDERGROUND_DIR",
        map_dir / "underground",
    )

    worker_entered = threading.Event()
    worker_release = threading.Event()
    late_write_attempted = False
    tile_bytes = _webp_bytes((60, 140, 180, 255))

    def _fetch(url: str) -> bytes:
        nonlocal late_write_attempted
        if "map/info" in url:
            return json.dumps(_sample_info_payload("new_v2")).encode("utf-8")
        if url.endswith("_N3.webp"):
            worker_entered.set()
            worker_release.wait(timeout=5.0)
            return tile_bytes
        if "point/list" in url or "point_group" in url:
            late_write_attempted = True
            raise AssertionError("No post-tile fetches should happen after cancellation")
        return tile_bytes

    svc = MapAssetSyncService(
        Settings(_env_file=None, MOCK_MODE=False),
        map_dir=map_dir,
        fetch_bytes=_fetch,
        tile_max_attempts=1,
        tile_retry_delay_seconds=0.0,
    )
    await svc.start_sync()
    await asyncio.to_thread(worker_entered.wait, 5.0)

    close_task = asyncio.create_task(svc.aclose())
    await asyncio.sleep(0.05)
    assert not close_task.done()

    worker_release.set()
    await close_task

    assert svc._worker_done.is_set()
    assert svc.status().state == "idle"
    assert not late_write_attempted
    for path, expected in seeded.items():
        assert path.read_bytes() == expected
    assert not (map_dir / ".sync_staging").exists()

    # Further start_sync calls after close do not start a worker
    after_close = await svc.start_sync()
    assert after_close.state == "idle"
    assert svc._sync_task is None


@pytest.mark.asyncio
async def test_map_sync_locked_target_never_copied_in_place_and_blocked_rollback_recovers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orig_copyfile = shutil.copyfile
    live_names = {"teyvat.png", "teyvat_meta.json", "exploration_layers.json", "floors.json"}

    def _guard_copyfile(src: object, dst: object, *args: object, **kwargs: object) -> object:
        dst_path = Path(os.fspath(dst))  # type: ignore[arg-type]
        if (
            dst_path.name in live_names
            and ".sync_backup" not in dst_path.parts
            and ".sync_staging" not in dst_path.parts
        ):
            raise AssertionError(f"Direct copyfile to live map asset path is forbidden: {dst_path}")
        return orig_copyfile(src, dst, *args, **kwargs)

    monkeypatch.setattr(map_sync_service.shutil, "copyfile", _guard_copyfile)
    tile_bytes = _webp_bytes((50, 150, 200, 255))

    def _fetch(url: str) -> bytes:
        if "map/info" in url:
            return json.dumps(_sample_info_payload("new_v2")).encode("utf-8")
        if "point/list" in url:
            return json.dumps(_sample_points_payload()).encode("utf-8")
        if "point_group" in url:
            return json.dumps(_sample_point_group_payload()).encode("utf-8")
        return tile_bytes

    # Part A: Locked teyvat.png on index 0 fails atomic replace without touching live PNG
    locked_dir = tmp_path / "locked_png"
    seeded_locked = _seed_old_map_generation(locked_dir, version="old_v1")
    (locked_dir / "teyvat.png").write_bytes(_png_bytes((220, 40, 40)))
    seeded_locked[locked_dir / "teyvat.png"] = (locked_dir / "teyvat.png").read_bytes()
    orig_stat = (locked_dir / "teyvat.png").stat()

    monkeypatch.setattr(
        exploration_layers_service,
        "DEFAULT_LAYERS_CACHE_PATH",
        locked_dir / "exploration_layers.json",
    )
    monkeypatch.setattr(
        underground_floors_service,
        "DEFAULT_UNDERGROUND_DIR",
        locked_dir / "underground",
    )

    svc = MapAssetSyncService(
        Settings(_env_file=None, MOCK_MODE=False),
        map_dir=locked_dir,
        fetch_bytes=_fetch,
        tile_retry_delay_seconds=0.0,
    )
    if not sys.platform.startswith("win"):
        orig_replace = svc._replace_file

        def _nonwin_lock(src: Path, dst: Path) -> None:
            if dst.name == "teyvat.png":
                raise PermissionError("Simulated non-Windows lock on teyvat.png")
            orig_replace(src, dst)

        monkeypatch.setattr(svc, "_replace_file", _nonwin_lock)

    with (locked_dir / "teyvat.png").open("rb"):
        await svc.start_sync()
        for _ in range(100):
            if svc.status().state in ("completed", "error"):
                break
            await asyncio.sleep(0.01)

    st_locked = svc.status()
    assert st_locked.state == "error"
    assert (locked_dir / "teyvat.png").stat().st_size == orig_stat.st_size
    for path, expected in seeded_locked.items():
        assert path.read_bytes() == expected

    # Part B: Swap 0 (teyvat.png) succeeds, swap 1 fails, and rollback rename of swap 0
    # is blocked; journal/backup must survive until unlocked, then recover & sync.
    rb_dir = tmp_path / "blocked_rollback"
    seeded_rb = _seed_old_map_generation(rb_dir, version="old_v1")
    old_png_bytes = _png_bytes((200, 30, 30))
    (rb_dir / "teyvat.png").write_bytes(old_png_bytes)
    seeded_rb[rb_dir / "teyvat.png"] = old_png_bytes

    monkeypatch.setattr(
        exploration_layers_service,
        "DEFAULT_LAYERS_CACHE_PATH",
        rb_dir / "exploration_layers.json",
    )
    monkeypatch.setattr(
        underground_floors_service,
        "DEFAULT_UNDERGROUND_DIR",
        rb_dir / "underground",
    )

    svc2 = MapAssetSyncService(
        Settings(_env_file=None, MOCK_MODE=False),
        map_dir=rb_dir,
        fetch_bytes=_fetch,
        tile_retry_delay_seconds=0.0,
    )
    orig_replace2 = svc2._replace_file
    fault = {"fail_layers": True, "block_png_rollback": True}

    def _blocked_rollback_replace(src: Path, dst: Path) -> None:
        if fault["fail_layers"] and dst.name == "exploration_layers.json":
            raise PermissionError("Locked exploration_layers.json during publication")
        if (
            fault["block_png_rollback"]
            and dst.name == "teyvat.png"
            and src.name.endswith(".rollback.tmp")
        ):
            raise PermissionError("Locked teyvat.png during rollback")
        orig_replace2(src, dst)

    monkeypatch.setattr(svc2, "_replace_file", _blocked_rollback_replace)

    await svc2.start_sync()
    for _ in range(100):
        if svc2.status().state in ("completed", "error"):
            break
        await asyncio.sleep(0.01)

    assert svc2.status().state == "error"
    assert "Locked exploration_layers.json" in (svc2.status().error or "")
    assert (rb_dir / ".sync_journal.json").is_file()
    assert (rb_dir / ".sync_backup" / "teyvat.png").read_bytes() == old_png_bytes

    # Retry while rollback lock still active: must refuse and preserve backup/journal intact
    await svc2.start_sync()
    for _ in range(100):
        if svc2.status().state in ("completed", "error"):
            break
        await asyncio.sleep(0.01)

    assert svc2.status().state == "error"
    assert "Pending map asset rollback" in (svc2.status().error or "")
    assert (rb_dir / ".sync_journal.json").is_file()
    assert (rb_dir / ".sync_backup" / "teyvat.png").read_bytes() == old_png_bytes

    # Clear lock and retry -> recovers pending commit and completes new_v2 sync cleanly
    fault["block_png_rollback"] = False
    fault["fail_layers"] = False
    await svc2.start_sync()
    for _ in range(100):
        if svc2.status().state in ("completed", "error"):
            break
        await asyncio.sleep(0.01)

    assert svc2.status().state == "completed", svc2.status().error
    assert svc2.status().local_version == "new_v2"
    assert not (rb_dir / ".sync_journal.json").exists()
    assert not (rb_dir / ".sync_backup").exists()


def test_app_lifespan_recovers_interrupted_png_before_tracker_caches_atlas(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    map_dir = tmp_path / "map"
    map_dir.mkdir(parents=True)
    red_png = _png_bytes((255, 0, 0))
    blue_png = _png_bytes((0, 0, 255))

    (map_dir / "teyvat_meta.json").write_text(
        json.dumps(
            {
                "map_version": "old_red_v1",
                "res_tier": "N3",
                "origin_native": [2048, 2048],
                "crop_x0_native": 0.0,
                "crop_y0_native": 0.0,
                "side_native": 4096.0,
                "canvas_size": 256,
            }
        ),
        encoding="utf-8",
    )
    # Interrupted commit left blue PNG live while red PNG sits in .sync_backup
    (map_dir / "teyvat.png").write_bytes(blue_png)
    backup_dir = map_dir / ".sync_backup"
    backup_dir.mkdir(parents=True)
    (backup_dir / "teyvat.png").write_bytes(red_png)
    (map_dir / ".sync_journal.json").write_text(
        json.dumps(
            {
                "state": "committing",
                "entries": [
                    {
                        "target": "teyvat.png",
                        "backup": ".sync_backup/teyvat.png",
                        "existed": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(map_sync_service, "get_map_user_dir", lambda: map_dir)

    app = create_app(
        Settings(
            _env_file=None,
            MOCK_MODE=True,
            DATABASE_PATH=str(tmp_path / "lifespan.db"),
            MAP_REFERENCE_PATH=str(map_dir / "teyvat.png"),
        )
    )
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        assert (map_dir / "teyvat.png").read_bytes() == red_png
        assert not (map_dir / ".sync_journal.json").exists()
        assert not (map_dir / ".sync_backup").exists()

        with Image.open(map_dir / "teyvat.png") as restored_img:
            assert restored_img.getpixel((0, 0))[:3] == (255, 0, 0)

        tracker = app.state.tracker_service
        assert tracker.reference_map is not None
        # OpenCV stores BGR: RGB red (255, 0, 0) -> BGR (0, 0, 255)
        assert tuple(int(v) for v in tracker.reference_map.atlas_bgr[0, 0]) == (0, 0, 255)
        cached_atlas = tracker._get_or_load_reference_map("teyvat")
        assert cached_atlas is not None
        assert tuple(int(v) for v in cached_atlas.atlas_bgr[0, 0]) == (0, 0, 255)


def test_app_lifespan_defers_tracker_atlas_when_startup_recovery_locked_then_recovers_on_unlock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    map_dir = tmp_path / "locked_startup_map"
    map_dir.mkdir(parents=True)
    red_png = _png_bytes((255, 0, 0))
    blue_png = _png_bytes((0, 0, 255))

    (map_dir / "teyvat_meta.json").write_text(
        json.dumps(
            {
                "map_version": "old_red_v1",
                "res_tier": "N3",
                "origin_native": [2048, 2048],
                "crop_x0_native": 0.0,
                "crop_y0_native": 0.0,
                "side_native": 4096.0,
                "canvas_size": 256,
            }
        ),
        encoding="utf-8",
    )
    (map_dir / "teyvat.png").write_bytes(blue_png)
    backup_dir = map_dir / ".sync_backup"
    backup_dir.mkdir(parents=True)
    (backup_dir / "teyvat.png").write_bytes(red_png)
    (map_dir / ".sync_journal.json").write_text(
        json.dumps(
            {
                "state": "committing",
                "entries": [
                    {
                        "target": "teyvat.png",
                        "backup": ".sync_backup/teyvat.png",
                        "existed": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(map_sync_service, "get_map_user_dir", lambda: map_dir)

    if not sys.platform.startswith("win"):
        orig_replace = MapAssetSyncService._replace_file
        locked_flag = {"active": True}

        def _nonwin_lock(self: MapAssetSyncService, src: Path, dst: Path) -> None:
            if locked_flag["active"] and dst.name == "teyvat.png":
                raise PermissionError("Simulated startup lock on teyvat.png")
            orig_replace(self, src, dst)

        monkeypatch.setattr(MapAssetSyncService, "_replace_file", _nonwin_lock)

    app = create_app(
        Settings(
            _env_file=None,
            MOCK_MODE=False,
            DATABASE_PATH=str(tmp_path / "locked_lifespan.db"),
            MAP_REFERENCE_PATH=str(map_dir / "teyvat.png"),
        )
    )

    handle = (map_dir / "teyvat.png").open("rb")
    try:
        with TestClient(
            app,
            base_url="http://127.0.0.1:8000",
            headers={"X-Genshin-Companion-Action": "api"},
        ) as client:
            # While locked at startup: journal stays pending and tracker NEVER caches blue PNG
            assert (map_dir / ".sync_journal.json").is_file()
            tracker = app.state.tracker_service
            assert tracker.reference_map is None
            assert tracker._get_or_load_reference_map("teyvat") is None

            # Release read lock and retry sync while metadata download times out
            handle.close()
            if not sys.platform.startswith("win"):
                locked_flag["active"] = False

            def _timeout_fetch(_url: str) -> bytes:
                raise TimeoutError("Metadata fetch timed out after unlock")

            app.state.map_sync_service._fetch_bytes = _timeout_fetch
            start_res = client.post("/api/map/assets/sync")
            assert start_res.status_code == 200

            final_state = None
            for _ in range(100):
                st_res = client.get("/api/map/assets/status")
                assert st_res.status_code == 200
                final_state = st_res.json()["state"]
                if final_state in ("completed", "error"):
                    break
                time.sleep(0.02)

            assert final_state == "error"
            assert not (map_dir / ".sync_journal.json").exists()
            assert (map_dir / "teyvat.png").read_bytes() == red_png
            assert tracker.reference_map is not None
            assert tuple(int(v) for v in tracker.reference_map.atlas_bgr[0, 0]) == (0, 0, 255)
            cached = tracker._get_or_load_reference_map("teyvat")
            assert cached is not None
            assert tuple(int(v) for v in cached.atlas_bgr[0, 0]) == (0, 0, 255)
    finally:
        handle.close()
