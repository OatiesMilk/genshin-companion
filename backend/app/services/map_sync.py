"""Passive HoYoLAB public map version check & atomic asset synchronization.

100% passive and read-only: queries only HoYoLAB's public static map metadata,
tiles, exploration points, and underground floor JSON endpoints (zero cookies,
zero login, zero game process access) via the allowlisted CDN fetcher.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import io
import json
import math
import shutil
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from PIL import Image

from app.config import Settings
from app.paths import MAP_ASSETS_IO_LOCK, get_map_user_dir
from app.schemas.map import MapAssetsStatusResponse, MapAssetSyncState
from app.services import exploration_layers as exploration_layers_service
from app.services import map_tiles as map_tiles_service
from app.services import underground_floors as underground_floors_service

if TYPE_CHECKING:
    from app.services.minimap_cv import MinimapTrackerService

HOYOLAB_MAP_INFO_URL = (
    "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc/v1/map/info"
    "?map_id=2&app_sn=ys_obc&lang=en-us"
)
HOYOLAB_POINT_LIST_URL = (
    "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc/v1/map/point/list"
    "?map_id=2&app_sn=ys_obc&lang=en-us"
)
HOYOLAB_POINT_GROUP_URL = (
    "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc/v2/map/point_group"
    "?map_id=2&app_sn=ys_obc&lang=en-us"
)

MAP_VOID_RGB = (16, 23, 31)  # Matches Leaflet .leaflet-container #10171f
_MAX_PUBLIC_JSON_BYTES = 25 * 1024 * 1024
_MAX_TILE_BYTES = 10 * 1024 * 1024
_DEFAULT_CHECK_TTL_SECONDS = 21600.0  # 6 hours
_DEFAULT_TILE_MAX_ATTEMPTS = 3
_DEFAULT_TILE_RETRY_DELAY_SECONDS = 0.05

_STAGING_DIR_NAME = ".sync_staging"
_BACKUP_DIR_NAME = ".sync_backup"
_JOURNAL_FILE_NAME = ".sync_journal.json"

LAYER_LABEL_MAP: dict[int, tuple[str, str]] = {
    2: ("waypoints", "Statue of The Seven"),
    3: ("waypoints", "Teleport Waypoint"),
    154: ("domains", "Domain"),
    5: ("oculi", "Anemoculus"),
    6: ("oculi", "Geoculus"),
    194: ("oculi", "Electroculus"),
    403: ("oculi", "Dendroculus"),
    508: ("oculi", "Hydroculus"),
    626: ("oculi", "Pyroculus"),
    694: ("oculi", "Lunoculus"),
    833: ("oculi", "Cryoculus"),
    8: ("shrines", "Mondstadt Shrine of Depths"),
    9: ("shrines", "Liyue Shrine of Depths"),
    212: ("shrines", "Inazuma Shrine of Depths"),
    411: ("shrines", "Sumeru Shrine of Depths"),
    509: ("shrines", "Fontaine Shrine of Depths"),
    577: ("shrines", "Natlan Shrine of Depths"),
    703: ("shrines", "Borderland Shrine of Depths"),
    835: ("shrines", "Snezhnaya Shrine of Depths"),
    17: ("chests", "Common Chest"),
    44: ("chests", "Exquisite Chest"),
    45: ("chests", "Precious Chest"),
    46: ("chests", "Luxurious Chest"),
    269: ("chests", "Remarkable Chest"),
}

LAYER_DISPLAY_NAMES: dict[str, str] = {
    "waypoints": "Waypoints & Statues",
    "domains": "Domains",
    "oculi": "Oculi",
    "shrines": "Shrines of Depths",
    "chests": "Chests",
}


class _SyncCancelledError(Exception):
    """Raised internally when cooperative shutdown cancels an in-flight sync."""


def extract_remote_map_version(info_payload: dict[str, Any]) -> str:
    """Validate and return the detail_v2 map_version from HoYoLAB map/info payload."""
    detail = info_payload.get("data", {}).get("info", {}).get("detail_v2")
    if not isinstance(detail, dict):
        raise ValueError("HoYoLAB map/info payload missing detail_v2 metadata.")
    map_ver = detail.get("map_version")
    if not map_tiles_service.is_safe_map_version(map_ver):
        raise ValueError("Invalid HoYoLAB map_version in map/info payload.")
    return str(map_ver)


def _hoyolab_point_to_world(
    x_pos: float,
    y_pos: float,
    meta: dict[str, Any],
    *,
    decimals: int = 2,
) -> tuple[float, float]:
    ox, oy = meta["origin_native"]
    crop_x0 = float(meta["crop_x0_native"])
    crop_y0 = float(meta["crop_y0_native"])
    side = float(meta["side_native"])

    nx = (float(ox) + float(x_pos) - crop_x0) / side
    ny = (float(oy) + float(y_pos) - crop_y0) / side
    wx = round(-4096.0 + nx * 8192.0, decimals)
    wy = round(4096.0 - ny * 8192.0, decimals)
    return wx, wy


def _infer_region_from_world(x: float, y: float) -> str:
    if y >= 1500 and -1600 <= x <= 1400:
        return "Snezhnaya"
    if x >= 1800 and y <= -1350:
        return "Inazuma"
    if x >= 1600 and -420 <= y <= 650:
        return "Mondstadt"
    if 880 <= x < 2350 and -1350 <= y < 350:
        return "Liyue"
    if -300 <= x < 880 and -420 <= y < 1500:
        return "Fontaine"
    if -2400 <= x < -900 and -380 <= y < 1550:
        return "Nod-Krai"
    if -850 <= x <= 1150 and -2200 <= y < -420:
        return "Sumeru"
    if x < -800 and -2300 <= y < -380:
        return "Natlan"
    return "Teyvat"


def build_exploration_layers_dataset(
    points: list[dict[str, Any]],
    meta: dict[str, Any],
) -> dict[str, Any]:
    """Calibrate HoYoLAB public map points into Genshin Companion exploration layers."""
    grouped: dict[str, list[dict[str, Any]]] = {k: [] for k in LAYER_DISPLAY_NAMES}
    for pt in points:
        if not isinstance(pt, dict):
            continue
        try:
            label_id = int(pt.get("label_id", -1))
        except (TypeError, ValueError):
            continue
        mapping = LAYER_LABEL_MAP.get(label_id)
        if mapping is None:
            continue
        layer_key, subtype = mapping
        try:
            x_pos = float(pt["x_pos"])
            y_pos = float(pt["y_pos"])
            pt_id = int(pt["id"])
        except (KeyError, TypeError, ValueError):
            continue

        wx, wy = _hoyolab_point_to_world(x_pos, y_pos, meta, decimals=1)
        if not (-4096.0 <= wx <= 4096.0 and -4096.0 <= wy <= 4096.0):
            continue
        grouped[layer_key].append(
            {
                "node_id": f"{layer_key}_{pt_id}",
                "subtype": subtype,
                "x": wx,
                "y": wy,
            }
        )

    layers_out: dict[str, Any] = {}
    for layer_key, display_name in LAYER_DISPLAY_NAMES.items():
        nodes = sorted(grouped[layer_key], key=lambda item: item["node_id"])
        layers_out[layer_key] = {
            "layer_key": layer_key,
            "label": display_name,
            "nodes": nodes,
        }

    return {
        "source": "hoyolab_detail_v2_public",
        "layers": layers_out,
    }


def build_underground_floors_catalog(
    point_group_payload: dict[str, Any],
    meta: dict[str, Any],
) -> dict[str, Any]:
    """Calibrate HoYoLAB v2 point_group underground floors into local catalog schema."""
    raw_groups = point_group_payload.get("data", {}).get("list", [])
    if not isinstance(raw_groups, list):
        raise ValueError("Unexpected HoYoLAB point_group format.")

    floors_out: list[dict[str, Any]] = []
    seen_floor_ids: set[int] = set()

    for group in raw_groups:
        if not isinstance(group, dict):
            continue
        try:
            group_id = int(group["id"])
        except (KeyError, TypeError, ValueError):
            continue

        ent_x_raw = group.get("underground_entrance_x_pos")
        ent_y_raw = group.get("underground_entrance_y_pos")
        entrance_x: float | None = None
        entrance_y: float | None = None
        if ent_x_raw is not None and ent_y_raw is not None:
            try:
                ex, ey = _hoyolab_point_to_world(float(ent_x_raw), float(ent_y_raw), meta)
                if -4096.0 <= ex <= 4096.0 and -4096.0 <= ey <= 4096.0:
                    entrance_x, entrance_y = ex, ey
            except (TypeError, ValueError):
                pass

        for floor in group.get("floors") or []:
            if not isinstance(floor, dict):
                continue
            try:
                floor_id = int(floor["id"])
            except (KeyError, TypeError, ValueError):
                continue
            if floor_id in seen_floor_ids:
                continue

            overlay = floor.get("overlay")
            if not isinstance(overlay, dict):
                continue
            source_url = str(overlay.get("url") or "").strip()
            if not source_url or not underground_floors_service.is_allowed_cdn_url(source_url):
                continue

            try:
                width = int(overlay["width"])
                height = int(overlay["height"])
                l_x = float(overlay["l_x"])
                l_y = float(overlay["l_y"])
                r_x = float(overlay["r_x"])
                r_y = float(overlay["r_y"])
            except (KeyError, TypeError, ValueError):
                continue

            if width <= 0 or height <= 0:
                continue

            west_wx, north_wy = _hoyolab_point_to_world(l_x, l_y, meta)
            east_wx, south_wy = _hoyolab_point_to_world(r_x, r_y, meta)
            if east_wx <= west_wx or north_wy <= south_wy:
                continue
            if (
                west_wx < -4096.0
                or east_wx > 4096.0
                or south_wy < -4096.0
                or north_wy > 4096.0
            ):
                continue

            center_x = (west_wx + east_wx) * 0.5
            center_y = (south_wy + north_wy) * 0.5
            region = _infer_region_from_world(center_x, center_y)
            name = str(floor.get("floor_name") or f"Floor {floor_id}").replace("\xa0", " ").strip()
            short_name = (
                str(floor.get("floor_name_short") or "").replace("\xa0", " ").strip()
            )

            seen_floor_ids.add(floor_id)
            floors_out.append(
                {
                    "floor_id": floor_id,
                    "group_id": group_id,
                    "name": name,
                    "short_name": short_name,
                    "region": region,
                    "world_bounds": [west_wx, south_wy, east_wx, north_wy],
                    "lat_lng_bounds": [
                        [round(south_wy / 16.0, 4), round(west_wx / 16.0, 4)],
                        [round(north_wy / 16.0, 4), round(east_wx / 16.0, 4)],
                    ],
                    "width": width,
                    "height": height,
                    "entrance_x": entrance_x,
                    "entrance_y": entrance_y,
                    "source_url": source_url,
                    "local_image": f"images/{floor_id}.png",
                }
            )

    floors_out.sort(key=lambda item: (item["group_id"], item["floor_id"]))
    return {
        "source": "hoyolab_v2_point_group_public",
        "map_key": "teyvat",
        "floors": floors_out,
    }


def _default_fetch_bytes(url: str) -> bytes:
    max_bytes = _MAX_TILE_BYTES if url.endswith(".webp") else _MAX_PUBLIC_JSON_BYTES
    return underground_floors_service.fetch_allowed_cdn_bytes(
        url,
        timeout=20.0,
        max_bytes=max_bytes,
    )


def _decode_tile_bytes(raw: bytes) -> Image.Image | None:
    if len(raw) == 0:
        return None
    with Image.open(io.BytesIO(raw)) as loaded:
        rgba = loaded.convert("RGBA")
    if len(raw) < 120 and rgba.getbbox() is None:
        return None
    return rgba


def _clear_reader_caches() -> None:
    exploration_layers_service._CACHE_STATE.clear()
    underground_floors_service._CATALOG_CACHE.clear()


class MapAssetSyncService:
    """Checks HoYoLAB public map_version and atomically syncs base Teyvat assets."""

    def __init__(
        self,
        settings: Settings,
        *,
        map_dir: Path | None = None,
        fetch_bytes: Callable[[str], bytes] | None = None,
        check_ttl_seconds: float = _DEFAULT_CHECK_TTL_SECONDS,
        tile_max_attempts: int = _DEFAULT_TILE_MAX_ATTEMPTS,
        tile_retry_delay_seconds: float = _DEFAULT_TILE_RETRY_DELAY_SECONDS,
    ) -> None:
        self.settings = settings
        self.map_dir = map_dir if map_dir is not None else get_map_user_dir()
        self._fetch_bytes = fetch_bytes or _default_fetch_bytes
        self._check_ttl_seconds = max(0.0, float(check_ttl_seconds))
        self._tile_max_attempts = max(1, int(tile_max_attempts))
        self._tile_retry_delay_seconds = max(0.0, float(tile_retry_delay_seconds))

        self._lock = asyncio.Lock()
        self._state: MapAssetSyncState = "idle"
        self._latest_version: str | None = None
        self._progress_percent: float | None = None
        self._stage: str = ""
        self._last_checked_at: datetime | None = None
        self._last_checked_mono: float | None = None
        self._last_synced_at: datetime | None = None
        self._error: str | None = None
        self._sync_task: asyncio.Task[None] | None = None

        self._epoch: int = 0
        self._sync_terminal_sticky: bool = False
        self._sync_terminal_observed: bool = False
        self._closed: bool = False
        self._cancel_event = threading.Event()
        self._worker_done = threading.Event()
        self._worker_done.set()

        self._recover_interrupted_commit()

    @property
    def _meta_path(self) -> Path:
        return self.map_dir / "teyvat_meta.json"

    @property
    def _staging_dir(self) -> Path:
        return self.map_dir / _STAGING_DIR_NAME

    @property
    def _backup_dir(self) -> Path:
        return self.map_dir / _BACKUP_DIR_NAME

    @property
    def _journal_path(self) -> Path:
        return self.map_dir / _JOURNAL_FILE_NAME

    def _replace_file(self, src: Path, dst: Path) -> None:
        src.replace(dst)

    def _ensure_active(self) -> None:
        if self._cancel_event.is_set():
            raise _SyncCancelledError("Map sync cancelled.")

    def _cleanup_sync_artifacts(self, *, remove_journal: bool) -> None:
        if remove_journal:
            self._journal_path.unlink(missing_ok=True)
            self._journal_path.with_suffix(".json.tmp").unlink(missing_ok=True)
            if self._backup_dir.exists():
                shutil.rmtree(self._backup_dir, ignore_errors=True)
        if self._staging_dir.exists():
            shutil.rmtree(self._staging_dir, ignore_errors=True)

    def _restore_backup_entry(self, entry: dict[str, Any]) -> None:
        target_rel = str(entry.get("target") or "")
        if not target_rel:
            return
        target = self.map_dir / target_rel
        existed = bool(entry.get("existed", False))
        if not existed:
            target.unlink(missing_ok=True)
            return

        backup_rel = str(entry.get("backup") or "")
        backup = self.map_dir / backup_rel
        if not backup.is_file():
            raise FileNotFoundError(f"Missing rollback backup for {target_rel}.")

        target.parent.mkdir(parents=True, exist_ok=True)
        rollback_tmp = target.with_name(f"{target.name}.rollback.tmp")
        try:
            shutil.copy2(backup, rollback_tmp)
            self._replace_file(rollback_tmp, target)
        finally:
            rollback_tmp.unlink(missing_ok=True)

    def _rollback_entries(self, entries: list[dict[str, Any]], max_index: int) -> bool:
        rollback_ok = True
        for idx in range(min(max_index, len(entries) - 1), -1, -1):
            try:
                self._restore_backup_entry(entries[idx])
            except Exception:
                rollback_ok = False
        _clear_reader_caches()
        return rollback_ok

    def recover_interrupted_commit(self) -> bool:
        """Roll back any interrupted map commit journal cleanly; return True if clear."""
        return self._recover_interrupted_commit()

    def _recover_interrupted_commit(self) -> bool:
        with MAP_ASSETS_IO_LOCK:
            if not self.map_dir.exists():
                return True
            if self._journal_path.is_file():
                remove_journal = True
                try:
                    journal = json.loads(self._journal_path.read_text(encoding="utf-8"))
                    if (
                        isinstance(journal, dict)
                        and journal.get("state") == "committing"
                        and isinstance(journal.get("entries"), list)
                    ):
                        entries = [e for e in journal["entries"] if isinstance(e, dict)]
                        remove_journal = self._rollback_entries(entries, len(entries) - 1)
                except Exception:
                    remove_journal = False
                self._cleanup_sync_artifacts(remove_journal=remove_journal)
                return remove_journal
            self._cleanup_sync_artifacts(remove_journal=True)
            return True

    def _read_local_meta(self) -> dict[str, Any] | None:
        return map_tiles_service.load_teyvat_meta(self._meta_path)

    def _local_version(self) -> str | None:
        meta = self._read_local_meta()
        if meta is None:
            return None
        ver = meta.get("map_version")
        return str(ver) if map_tiles_service.is_safe_map_version(ver) else None

    def status(self) -> MapAssetsStatusResponse:
        local_ver = self._local_version()
        latest_ver = self._latest_version
        update_available = (
            False
            if self.settings.MOCK_MODE or latest_ver is None
            else (local_ver is None or latest_ver != local_ver)
        )
        return MapAssetsStatusResponse(
            state=self._state,
            local_version=local_ver,
            latest_version=latest_ver,
            update_available=update_available,
            progress_percent=self._progress_percent,
            stage=self._stage,
            last_checked_at=self._last_checked_at,
            last_synced_at=self._last_synced_at,
            error=self._error,
        )

    async def check_status(self, *, force: bool = False) -> MapAssetsStatusResponse:
        if self._closed or self._state == "syncing":
            return self.status()

        local_ver = self._local_version()
        if self.settings.MOCK_MODE:
            self._state = "idle"
            self._latest_version = local_ver
            self._progress_percent = None
            self._stage = "Offline mock mode."
            self._error = None
            return self.status()

        now_mono = time.monotonic()
        if not force and self._sync_terminal_sticky:
            if not self._sync_terminal_observed:
                self._sync_terminal_observed = True
                return self.status()
            if (
                self._last_checked_mono is not None
                and (now_mono - self._last_checked_mono) < self._check_ttl_seconds
            ):
                return self.status()

        if (
            not force
            and not self._sync_terminal_sticky
            and self._last_checked_mono is not None
            and (now_mono - self._last_checked_mono) < self._check_ttl_seconds
            and self._latest_version is not None
        ):
            return self.status()

        self._sync_terminal_sticky = False
        self._sync_terminal_observed = False
        self._epoch += 1
        check_epoch = self._epoch
        self._state = "checking"
        self._error = None
        try:
            raw_info = await asyncio.to_thread(self._fetch_bytes, HOYOLAB_MAP_INFO_URL)
            if check_epoch != self._epoch or self._state == "syncing" or self._closed:
                return self.status()
            info_payload = json.loads(raw_info.decode("utf-8"))
            latest_ver = extract_remote_map_version(info_payload)
            if check_epoch != self._epoch or self._state == "syncing" or self._closed:
                return self.status()
            self._latest_version = latest_ver
            self._last_checked_at = datetime.now(UTC)
            self._last_checked_mono = time.monotonic()
            self._state = "idle"
            self._progress_percent = None
            self._stage = (
                "Map data is up to date."
                if local_ver == latest_ver
                else "New HoYoLAB map data available."
            )
        except Exception as exc:
            if check_epoch != self._epoch or self._state == "syncing" or self._closed:
                return self.status()
            self._state = "error"
            self._error = f"Failed to check HoYoLAB map version: {exc}"
            self._stage = "Map version check failed."
        return self.status()

    async def start_sync(
        self,
        *,
        tracker_service: MinimapTrackerService | None = None,
    ) -> MapAssetsStatusResponse:
        async with self._lock:
            if self._closed:
                return self.status()

            local_ver = self._local_version()
            if self.settings.MOCK_MODE:
                self._epoch += 1
                self._state = "completed"
                self._latest_version = local_ver
                self._progress_percent = 100.0
                self._stage = "Mock mode — map assets already ready."
                self._error = None
                self._sync_terminal_sticky = True
                self._sync_terminal_observed = False
                self._last_checked_mono = time.monotonic()
                return self.status()

            if self._sync_task is not None and not self._sync_task.done():
                return self.status()

            self._epoch += 1
            self._sync_terminal_sticky = False
            self._sync_terminal_observed = False
            self._cancel_event.clear()
            self._worker_done.clear()
            self._state = "syncing"
            self._progress_percent = 2.0
            self._stage = "Fetching HoYoLAB map metadata..."
            self._error = None
            self._sync_task = asyncio.create_task(
                self._run_sync(tracker_service=tracker_service)
            )
            return self.status()

    def _sync_blocking(
        self,
        on_progress: Callable[[float, str], None],
    ) -> str:
        try:
            self._ensure_active()
            if not self._recover_interrupted_commit():
                raise RuntimeError(
                    "Pending map asset rollback could not complete because a target file is locked."
                )
            on_progress(5.0, "Fetching HoYoLAB map metadata...")
            info_payload = json.loads(self._fetch_bytes(HOYOLAB_MAP_INFO_URL).decode("utf-8"))
            self._ensure_active()
            map_ver = extract_remote_map_version(info_payload)
            detail = info_payload["data"]["info"]["detail_v2"]

            total_w, total_h = detail["total_size"]
            pad_x_nat, pad_y_nat = detail["padding"]
            orig_w, orig_h = detail["original_map_size"]
            ox, oy = detail["origin"]

            existing_meta = self._read_local_meta()
            existing_tier = str((existing_meta or {}).get("res_tier") or "").upper()
            if existing_tier == "N2":
                res_tier = "N2"
                target_canvas = int((existing_meta or {}).get("canvas_size") or 6144)
            else:
                res_tier = "N3"
                target_canvas = int((existing_meta or {}).get("canvas_size") or 4096)

            tier_scale = {"N3": 1.0 / 8.0, "N2": 1.0 / 4.0}[res_tier]
            tile_native = int(round(256.0 / tier_scale))

            margin = 1024
            side_native = max(orig_w, orig_h) + 2 * margin
            cx_native = pad_x_nat + orig_w / 2.0
            cy_native = pad_y_nat + orig_h / 2.0
            crop_x0_nat = cx_native - side_native / 2.0
            crop_y0_nat = cy_native - side_native / 2.0
            crop_x1_nat = crop_x0_nat + side_native
            crop_y1_nat = crop_y0_nat + side_native

            max_cols = int(total_w) // tile_native
            max_rows = int(total_h) // tile_native
            col_start = max(0, int(math.floor(crop_x0_nat / tile_native)))
            col_end = min(max_cols, int(math.ceil(crop_x1_nat / tile_native)))
            row_start = max(0, int(math.floor(crop_y0_nat / tile_native)))
            row_end = min(max_rows, int(math.ceil(crop_y1_nat / tile_native)))
            coords = [(c, r) for r in range(row_start, row_end) for c in range(col_start, col_end)]
            if not coords:
                raise RuntimeError("No playable map tile coordinates computed.")

            side_tier = max(64, int(round(side_native * tier_scale)))
            crop_x0_tier = int(round(crop_x0_nat * tier_scale))
            crop_y0_tier = int(round(crop_y0_nat * tier_scale))
            square = Image.new("RGB", (side_tier, side_tier), MAP_VOID_RGB)

            abort_event = threading.Event()

            def _download_tile(cr: tuple[int, int]) -> tuple[int, int, Image.Image | None]:
                c, r = cr
                url = (
                    f"https://act-webstatic.hoyoverse.com/map_manage/map/2/"
                    f"{map_ver}/{c}_{r}_{res_tier}.webp"
                )
                last_exc: Exception | None = None
                for attempt in range(1, self._tile_max_attempts + 1):
                    if self._cancel_event.is_set():
                        raise _SyncCancelledError("Map sync cancelled.")
                    if abort_event.is_set():
                        raise RuntimeError("Tile batch aborted after failure.")
                    try:
                        raw = self._fetch_bytes(url)
                        return c, r, _decode_tile_bytes(raw)
                    except httpx.HTTPStatusError as exc:
                        if exc.response is not None and exc.response.status_code == 404:
                            return c, r, None
                        last_exc = exc
                    except Exception as exc:
                        last_exc = exc

                    if (
                        attempt < self._tile_max_attempts
                        and self._tile_retry_delay_seconds > 0
                        and self._cancel_event.wait(self._tile_retry_delay_seconds)
                    ):
                        raise _SyncCancelledError("Map sync cancelled.")
                raise RuntimeError(
                    f"Tile ({c}, {r}) download failed after {self._tile_max_attempts} attempts: "
                    f"{last_exc}"
                ) from last_exc

            done = 0
            non_empty = 0
            total_coords = len(coords)
            on_progress(10.0, f"Downloading Teyvat map tiles (0/{total_coords})...")
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                futures = [pool.submit(_download_tile, cr) for cr in coords]
                try:
                    for fut in concurrent.futures.as_completed(futures):
                        self._ensure_active()
                        c, r, tile = fut.result()
                        if tile is not None:
                            dest_x = c * 256 - crop_x0_tier
                            dest_y = r * 256 - crop_y0_tier
                            square.paste(tile, (dest_x, dest_y), tile)
                            non_empty += 1
                        done += 1
                        if done == total_coords or done % 25 == 0:
                            pct = 10.0 + (done / float(total_coords)) * 65.0
                            on_progress(
                                pct,
                                f"Downloading Teyvat map tiles ({done}/{total_coords})...",
                            )
                except Exception:
                    abort_event.set()
                    for pending in futures:
                        pending.cancel()
                    raise

            self._ensure_active()
            if non_empty == 0:
                raise RuntimeError("No map tiles downloaded from HoYoLAB CDN.")

            final_img = (
                square.resize((target_canvas, target_canvas), Image.Resampling.LANCZOS)
                if side_tier != target_canvas
                else square
            )

            meta_out = {
                "map_version": map_ver,
                "res_tier": res_tier,
                "origin_native": [ox, oy],
                "crop_x0_native": crop_x0_nat,
                "crop_y0_native": crop_y0_nat,
                "side_native": side_native,
                "canvas_size": target_canvas,
            }

            on_progress(80.0, "Fetching exploration waypoints, oculi & chests...")
            self._ensure_active()
            points_payload = json.loads(
                self._fetch_bytes(HOYOLAB_POINT_LIST_URL).decode("utf-8")
            )
            self._ensure_active()
            point_list = points_payload.get("data", {}).get("point_list", [])
            if not isinstance(point_list, list):
                raise ValueError("Unexpected HoYoLAB point_list format.")
            layers_out = build_exploration_layers_dataset(point_list, meta_out)

            on_progress(90.0, "Fetching underground floor catalog...")
            self._ensure_active()
            pg_payload = json.loads(
                self._fetch_bytes(HOYOLAB_POINT_GROUP_URL).decode("utf-8")
            )
            self._ensure_active()
            floors_out = build_underground_floors_catalog(pg_payload, meta_out)

            on_progress(96.0, "Saving calibrated map files...")
            self._ensure_active()
            self._stage_and_commit_assets(final_img, layers_out, floors_out, meta_out)
            return map_ver
        finally:
            self._worker_done.set()

    def _stage_and_commit_assets(
        self,
        final_img: Image.Image,
        layers_out: dict[str, Any],
        floors_out: dict[str, Any],
        meta_out: dict[str, Any],
    ) -> None:
        self.map_dir.mkdir(parents=True, exist_ok=True)
        underground_dir = self.map_dir / "underground"
        underground_dir.mkdir(parents=True, exist_ok=True)

        if self._staging_dir.exists():
            shutil.rmtree(self._staging_dir, ignore_errors=True)
        self._staging_dir.mkdir(parents=True, exist_ok=True)

        staged_teyvat = self._staging_dir / "teyvat.png"
        staged_layers = self._staging_dir / "exploration_layers.json"
        staged_floors = self._staging_dir / "floors.json"
        staged_meta = self._staging_dir / "teyvat_meta.json"

        try:
            final_img.save(staged_teyvat, format="PNG", optimize=True)
            staged_layers.write_text(
                json.dumps(layers_out, separators=(",", ":")),
                encoding="utf-8",
            )
            staged_floors.write_text(json.dumps(floors_out, indent=2), encoding="utf-8")
            staged_meta.write_text(json.dumps(meta_out, indent=2), encoding="utf-8")

            publish_plan: list[tuple[Path, Path, str]] = [
                (staged_teyvat, self.map_dir / "teyvat.png", "teyvat.png"),
                (
                    staged_layers,
                    self.map_dir / "exploration_layers.json",
                    "exploration_layers.json",
                ),
                (
                    staged_floors,
                    underground_dir / "floors.json",
                    "underground/floors.json",
                ),
                # Commit version metadata last so readers never observe new version with old assets.
                (staged_meta, self._meta_path, "teyvat_meta.json"),
            ]

            with MAP_ASSETS_IO_LOCK:
                self._ensure_active()
                if self._journal_path.is_file() and not self._recover_interrupted_commit():
                    raise RuntimeError(
                        "Pending map asset rollback could not complete because a target "
                        "file is locked."
                    )

                if self._backup_dir.exists():
                    shutil.rmtree(self._backup_dir, ignore_errors=True)
                self._backup_dir.mkdir(parents=True, exist_ok=True)

                journal_entries: list[dict[str, Any]] = []
                for _, target, rel_target in publish_plan:
                    backup_name = Path(rel_target).name
                    backup_path = self._backup_dir / backup_name
                    existed = target.is_file()
                    if existed:
                        shutil.copy2(target, backup_path)
                    journal_entries.append(
                        {
                            "target": rel_target,
                            "backup": f"{_BACKUP_DIR_NAME}/{backup_name}",
                            "existed": existed,
                        }
                    )

                journal_tmp = self._journal_path.with_suffix(".json.tmp")
                journal_tmp.write_text(
                    json.dumps({"state": "committing", "entries": journal_entries}, indent=2),
                    encoding="utf-8",
                )
                self._replace_file(journal_tmp, self._journal_path)

                remove_journal = True
                try:
                    for idx, (staged_path, target_path, _) in enumerate(publish_plan):
                        try:
                            target_path.parent.mkdir(parents=True, exist_ok=True)
                            self._replace_file(staged_path, target_path)
                        except Exception:
                            remove_journal = self._rollback_entries(journal_entries, idx - 1)
                            raise
                finally:
                    if remove_journal:
                        self._cleanup_sync_artifacts(remove_journal=True)
                    else:
                        shutil.rmtree(self._staging_dir, ignore_errors=True)

                _clear_reader_caches()
        finally:
            if not self._journal_path.is_file():
                self._cleanup_sync_artifacts(remove_journal=True)

    async def _run_sync(
        self,
        *,
        tracker_service: MinimapTrackerService | None = None,
    ) -> None:
        def _on_progress(pct: float, stage: str) -> None:
            self._progress_percent = round(min(99.0, max(0.0, pct)), 1)
            self._stage = stage

        had_pending_journal = self._journal_path.is_file()
        try:
            map_ver = await asyncio.to_thread(self._sync_blocking, _on_progress)
            if tracker_service is not None:
                self._stage = "Reloading minimap tracker reference..."
                await tracker_service.reload_reference_maps()
            now = datetime.now(UTC)
            self._latest_version = map_ver
            self._last_checked_at = now
            self._last_checked_mono = time.monotonic()
            self._last_synced_at = now
            self._progress_percent = 100.0
            self._state = "completed"
            self._stage = "Map data updated."
            self._error = None
            self._sync_terminal_sticky = True
            self._sync_terminal_observed = False
        except _SyncCancelledError:
            if (
                had_pending_journal
                and not self._journal_path.is_file()
                and tracker_service is not None
            ):
                await tracker_service.reload_reference_maps()
            self._state = "idle"
            self._progress_percent = None
            self._stage = "Map sync cancelled."
            self._error = None
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if (
                had_pending_journal
                and not self._journal_path.is_file()
                and tracker_service is not None
            ):
                await tracker_service.reload_reference_maps()
            self._state = "error"
            self._progress_percent = None
            self._stage = "Map update failed."
            self._error = str(exc)
            self._sync_terminal_sticky = True
            self._sync_terminal_observed = False
            self._last_checked_mono = time.monotonic()
        finally:
            self._worker_done.set()

    async def aclose(self) -> None:
        async with self._lock:
            self._closed = True
            self._epoch += 1
            self._cancel_event.set()
            task = self._sync_task

        if task is not None and not task.done():
            await task
        await asyncio.to_thread(self._worker_done.wait)
        self._sync_task = None
