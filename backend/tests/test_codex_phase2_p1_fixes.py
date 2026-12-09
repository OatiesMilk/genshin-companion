"""Regression tests for all 3 Codex Phase 2 P1 blockers."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.config import Settings
from app.routers.ws import WebSocketHub
from app.services import minimap_cv
from app.services import underground_floors as underground_service

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fetch_submaps  # noqa: E402


def _make_synthetic_underground_floor(shape: tuple[int, int] = (200, 140)) -> np.ndarray:
    """Create a rich dark-slate underground cave floor PNG (RGBA) with unique features."""
    w, h = shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    b = np.clip(58.0 + 18.0 * np.sin(xx * 0.17 + yy * 0.09), 34, 92)
    g = np.clip(55.0 + 16.0 * np.cos(yy * 0.19 - xx * 0.08), 32, 88)
    r = np.clip(50.0 + 15.0 * np.sin((xx - yy) * 0.14), 28, 84)
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, 0] = b.astype(np.uint8)
    rgba[:, :, 1] = g.astype(np.uint8)
    rgba[:, :, 2] = r.astype(np.uint8)
    rgba[:, :, 3] = 255
    # Distinctive cave chambers & corridors
    cv2.rectangle(rgba, (28, 22), (82, 68), (82, 78, 72, 255), thickness=-1)
    cv2.circle(rgba, (132, 76), 24, (86, 82, 76, 255), thickness=-1)
    cv2.line(rgba, (82, 48), (112, 72), (76, 72, 68, 255), thickness=8)
    return rgba


# ---------------------------------------------------------------------------
# P1 #1: Underground tracking must acquire a fix on cold start & after resync
# ---------------------------------------------------------------------------


async def test_p1_1_underground_cold_start_and_resync_acquire_floor_97_fix(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ug_dir = tmp_path / "underground"
    images_dir = ug_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    floor_rgba = _make_synthetic_underground_floor((200, 140))
    cv2.imwrite(str(images_dir / "97.png"), floor_rgba)
    (ug_dir / "floors.json").write_text(
        json.dumps(
            {
                "source": "test",
                "map_key": "teyvat",
                "floors": [
                    {
                        "floor_id": 97,
                        "group_id": 34,
                        "name": "King Deshret B2",
                        "short_name": "B2",
                        "region": "Sumeru",
                        "world_bounds": [-240.0, -1680.0, -40.0, -1540.0],
                        "lat_lng_bounds": [[-105.0, -15.0], [-96.25, -2.5]],
                        "width": 200,
                        "height": 140,
                        "image_url": "https://act-upload.hoyoverse.com/test/97.png",
                        "local_image": "images/97.png",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(underground_service, "DEFAULT_UNDERGROUND_DIR", ug_dir)

    # Build a synthetic surface atlas (different bright palette so surface match is low)
    atlas = minimap_cv.ReferenceMap.build_synthetic_atlas(1024, minimap_world_span=112.0)

    # Render a cave-style 16:9 frame directly from floor 97 center (world_per_px = 1.0)
    patch_bgr = floor_rgba[14:126, 44:156, :3]  # 112x112 centered around (-140, -1610)
    minimap_256 = cv2.resize(patch_bgr, (256, 256), interpolation=cv2.INTER_LINEAR)
    frame = np.full((1080, 1920, 3), (26, 22, 18), dtype=np.uint8)
    cx = int(round(0.090 * 1920))
    cy = int(round(0.124 * 1080))
    half = int(round(0.090 * 1080))
    resized_patch = cv2.resize(
        minimap_256, (2 * half, 2 * half), interpolation=cv2.INTER_AREA
    )
    frame[cy - half : cy + half, cx - half : cx + half] = resized_patch

    settings = Settings(
        _env_file=None,
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "p1_1.db"),
        MAP_CONFIDENCE_THRESHOLD=0.55,
    )
    tracker = minimap_cv.MinimapTrackerService(
        settings,
        WebSocketHub(),
        reference_map=atlas,
    )

    # 1) Cold start (prev_coords is None): MUST acquire underground floor 97 fix!
    pos_cold = tracker.process_frame(frame)
    assert pos_cold is not None
    assert pos_cold.is_underground is True
    assert pos_cold.active_floor_id == 97
    assert pos_cold.active_floor_name == "King Deshret B2"
    assert -240.0 <= pos_cold.x <= -40.0
    assert -1680.0 <= pos_cold.y <= -1540.0

    # 2) Resync clears previous coordinates; next cave frame MUST re-acquire floor 97!
    await tracker.resync()
    assert tracker.status().last_position is None
    pos_resync = tracker.process_frame(frame)
    assert pos_resync is not None
    assert pos_resync.is_underground is True
    assert pos_resync.active_floor_id == 97


async def test_p1_1_underground_rolling_batch_acquires_floor_beyond_first_24_candidates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With 24 non-matching floors ahead of floor 97 & zero surface hint, repeated frames lock."""
    ug_dir = tmp_path / "underground"
    images_dir = ug_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    floors_entries: list[dict] = []
    # Put 24 distinct non-matching bright-striped floors BEFORE floor 97
    for idx in range(1, 25):
        dummy = np.full((120, 120, 4), (210, 40, 210, 255), dtype=np.uint8)
        cv2.line(dummy, (0, idx * 4 % 120), (119, (idx * 7) % 120), (20, 240, 20, 255), 3)
        cv2.imwrite(str(images_dir / f"{idx}.png"), dummy)
        floors_entries.append(
            {
                "floor_id": idx,
                "group_id": idx,
                "name": f"Dummy Floor {idx}",
                "short_name": f"D{idx}",
                "region": "Sumeru",
                "world_bounds": [-2000.0 + idx * 50, -2000.0, -1880.0 + idx * 50, -1880.0],
                "lat_lng_bounds": [[-125.0, -125.0], [-117.5, -117.5]],
                "width": 120,
                "height": 120,
                "image_url": f"https://act-upload.hoyoverse.com/test/{idx}.png",
                "local_image": f"images/{idx}.png",
            }
        )

    floor_rgba = _make_synthetic_underground_floor((200, 140))
    cv2.imwrite(str(images_dir / "97.png"), floor_rgba)
    floors_entries.append(
        {
            "floor_id": 97,
            "group_id": 34,
            "name": "King Deshret B2",
            "short_name": "B2",
            "region": "Sumeru",
            "world_bounds": [-240.0, -1680.0, -40.0, -1540.0],
            "lat_lng_bounds": [[-105.0, -15.0], [-96.25, -2.5]],
            "width": 200,
            "height": 140,
            "image_url": "https://act-upload.hoyoverse.com/test/97.png",
            "local_image": "images/97.png",
        }
    )

    (ug_dir / "floors.json").write_text(
        json.dumps({"source": "test", "map_key": "teyvat", "floors": floors_entries}),
        encoding="utf-8",
    )
    monkeypatch.setattr(underground_service, "DEFAULT_UNDERGROUND_DIR", ug_dir)
    # Stub zero-confidence surface match so there is no surface hint at all
    monkeypatch.setattr(minimap_cv, "match_minimap_to_world", lambda *a, **kw: (0.0, 0.0, 0.0))

    atlas = minimap_cv.ReferenceMap.build_synthetic_atlas(1024, minimap_world_span=112.0)
    patch_bgr = floor_rgba[14:126, 44:156, :3]
    minimap_256 = cv2.resize(patch_bgr, (256, 256), interpolation=cv2.INTER_LINEAR)
    frame = np.full((1080, 1920, 3), (26, 22, 18), dtype=np.uint8)
    cx, cy, half = int(round(0.090 * 1920)), int(round(0.124 * 1080)), int(round(0.090 * 1080))
    frame[cy - half : cy + half, cx - half : cx + half] = cv2.resize(
        minimap_256, (2 * half, 2 * half), interpolation=cv2.INTER_AREA
    )

    settings = Settings(
        _env_file=None,
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "p1_1_rolling.db"),
        MAP_CONFIDENCE_THRESHOLD=0.55,
    )
    tracker = minimap_cv.MinimapTrackerService(settings, WebSocketHub(), reference_map=atlas)

    # Cold start: batch 1 scans floors 1..24 (miss), batch 2 scans floor 97 (lock!)
    locked_cold = None
    for _ in range(3):
        locked_cold = tracker.process_frame(frame)
        if locked_cold is not None:
            break
    assert locked_cold is not None
    assert locked_cold.is_underground is True
    assert locked_cold.active_floor_id == 97

    # Post-resync: offset resets to 0, rolling batches again acquire floor 97 on stationary frames
    await tracker.resync()
    locked_resync = None
    for _ in range(3):
        locked_resync = tracker.process_frame(frame)
        if locked_resync is not None:
            break
    assert locked_resync is not None
    assert locked_resync.is_underground is True
    assert locked_resync.active_floor_id == 97


# ---------------------------------------------------------------------------
# P1 #2: Failed sub-map tile download must retain existing working cache
# ---------------------------------------------------------------------------


def test_p1_2_failed_submap_tile_download_preserves_existing_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    submap_dir = tmp_path / "enkanomiya"
    submap_dir.mkdir(parents=True, exist_ok=True)
    existing_map = submap_dir / "map.png"
    existing_meta = submap_dir / "meta.json"
    existing_layers = submap_dir / "exploration_layers.json"

    original_map_bytes = b"ORIGINAL-VALID-PNG-BYTES"
    original_meta_text = '{"map_key":"enkanomiya","preserved":true}'
    original_layers_text = '{"source":"preserved","layers":{}}'
    existing_map.write_bytes(original_map_bytes)
    existing_meta.write_text(original_meta_text, encoding="utf-8")
    existing_layers.write_text(original_layers_text, encoding="utf-8")

    # Valid map/info metadata, but CDN tile download times out
    def fake_fetch_json(url: str, timeout: int = 25) -> dict:
        if "map/info" in url:
            return {
                "data": {
                    "info": {
                        "detail_v2": {
                            "map_version": "v_timeout",
                            "total_size": [256, 256],
                            "original_map_size": [256, 256],
                            "padding": [0, 0],
                            "origin": [128, 128],
                        }
                    }
                }
            }
        return {"data": {"point_list": []}}

    def fake_fetch_bytes(url: str, timeout: int = 25) -> bytes:
        raise TimeoutError("Simulated CDN timeout")

    monkeypatch.setattr(fetch_submaps, "_fetch_json", fake_fetch_json)
    monkeypatch.setattr(fetch_submaps, "_fetch_bytes", fake_fetch_bytes)

    with pytest.raises(RuntimeError, match="retaining existing cached map"):
        fetch_submaps.fetch_and_save_submap(
            "enkanomiya",
            output_dir=tmp_path,
            skip_images=False,
            workers=1,
        )

    # Existing working cache MUST remain completely intact, with no .tmp leftovers
    assert existing_map.read_bytes() == original_map_bytes
    assert existing_meta.read_text(encoding="utf-8") == original_meta_text
    assert existing_layers.read_text(encoding="utf-8") == original_layers_text
    assert not list(submap_dir.glob("*.tmp"))
