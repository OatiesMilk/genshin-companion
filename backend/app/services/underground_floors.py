"""Teyvat underground floor overlay catalog and spatial lookup service."""

from __future__ import annotations

import io
import json
import math
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

from app.paths import MAP_ASSETS_IO_LOCK, get_map_user_dir
from app.schemas.map import (
    SubMapKey,
    UndergroundFloorOverlay,
    UndergroundFloorsResponse,
)

DEFAULT_UNDERGROUND_DIR = get_map_user_dir() / "underground"
MAX_CDN_IMAGE_BYTES = 20 * 1024 * 1024  # 20 MB
_MAX_CDN_REDIRECT_HOPS = 5

_ALLOWED_CDN_HOSTS: frozenset[str] = frozenset(
    {
        "act-upload.hoyoverse.com",
        "act-webstatic.hoyoverse.com",
    }
)


@dataclass(frozen=True)
class CachedFloorEntry:
    floor_id: int
    group_id: int
    name: str
    short_name: str
    region: str
    world_bounds: tuple[float, float, float, float]
    lat_lng_bounds: tuple[tuple[float, float], tuple[float, float]]
    width: int
    height: int
    entrance_x: float | None
    entrance_y: float | None
    source_url: str
    local_image: str

    def to_schema(self, *, has_local_image: bool) -> UndergroundFloorOverlay:
        return UndergroundFloorOverlay(
            floor_id=self.floor_id,
            group_id=self.group_id,
            name=self.name,
            short_name=self.short_name,
            region=self.region,
            world_bounds=self.world_bounds,
            lat_lng_bounds=self.lat_lng_bounds,
            width=self.width,
            height=self.height,
            entrance_x=self.entrance_x,
            entrance_y=self.entrance_y,
            image_url=f"/api/map/underground/floors/{self.floor_id}/image",
            has_local_image=has_local_image,
        )


_CATALOG_CACHE: dict[
    str, tuple[float, tuple[CachedFloorEntry, ...], dict[int, CachedFloorEntry]]
] = {}


def is_allowed_cdn_url(url: str) -> bool:
    """Allow only HTTPS URLs hosted on official HoYoLAB / HoYoverse static CDNs."""
    if not url or not isinstance(url, str):
        return False
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        return False
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return False
    if parsed.scheme != "https" or not parsed.netloc:
        return False
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return False
    if "\\" in parsed.netloc:
        return False
    try:
        port = parsed.port
    except ValueError:
        return False
    if port not in (None, 443):
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return False
    if parsed.netloc.lower().split(":")[0].rstrip(".") != host:
        return False
    if not all(
        label and all("a" <= c <= "z" or "0" <= c <= "9" or c == "-" for c in label)
        for label in host.split(".")
    ):
        return False
    if host in _ALLOWED_CDN_HOSTS:
        return True
    return host.endswith(".hoyolab.com") or host.endswith(".hoyoverse.com")


def _parse_floor_entry(item: dict[str, Any]) -> CachedFloorEntry | None:
    try:
        floor_id = int(item["floor_id"])
        group_id = int(item.get("group_id", 0))
        name = str(item["name"]).strip()
        if not name:
            return None
        short_name = str(item.get("short_name") or "").strip()
        region = str(item.get("region") or "Teyvat").strip() or "Teyvat"
        wb = item["world_bounds"]
        lb = item["lat_lng_bounds"]
        if len(wb) != 4 or len(lb) != 2 or len(lb[0]) != 2 or len(lb[1]) != 2:
            return None
        world_bounds = (float(wb[0]), float(wb[1]), float(wb[2]), float(wb[3]))
        lat_lng_bounds = (
            (float(lb[0][0]), float(lb[0][1])),
            (float(lb[1][0]), float(lb[1][1])),
        )
        width = int(item["width"])
        height = int(item["height"])
        if width < 1 or height < 1:
            return None
        ex_raw = item.get("entrance_x")
        ey_raw = item.get("entrance_y")
        entrance_x = float(ex_raw) if ex_raw is not None else None
        entrance_y = float(ey_raw) if ey_raw is not None else None
        source_url = str(item.get("source_url") or "").strip()
        local_image = str(item.get("local_image") or f"images/{floor_id}.png").strip()
        return CachedFloorEntry(
            floor_id=floor_id,
            group_id=group_id,
            name=name,
            short_name=short_name,
            region=region,
            world_bounds=world_bounds,
            lat_lng_bounds=lat_lng_bounds,
            width=width,
            height=height,
            entrance_x=entrance_x,
            entrance_y=entrance_y,
            source_url=source_url,
            local_image=local_image,
        )
    except (KeyError, TypeError, ValueError):
        return None


def _load_catalog(
    underground_dir: Path | None = None,
) -> tuple[tuple[CachedFloorEntry, ...], dict[int, CachedFloorEntry]]:
    base_dir = underground_dir if underground_dir is not None else DEFAULT_UNDERGROUND_DIR
    floors_path = base_dir / "floors.json"
    with MAP_ASSETS_IO_LOCK:
        if not floors_path.is_file():
            return (), {}

        path_key = str(floors_path.resolve())
        try:
            mtime = floors_path.stat().st_mtime
        except OSError:
            return (), {}

        cached = _CATALOG_CACHE.get(path_key)
        if cached is not None and cached[0] == mtime:
            return cached[1], cached[2]

        try:
            raw = json.loads(floors_path.read_text(encoding="utf-8"))
        except Exception:
            return (), {}

        raw_floors = raw.get("floors", []) if isinstance(raw, dict) else []
        entries: list[CachedFloorEntry] = []
        by_id: dict[int, CachedFloorEntry] = {}
        for item in raw_floors:
            if not isinstance(item, dict):
                continue
            parsed = _parse_floor_entry(item)
            if parsed is None or parsed.floor_id in by_id:
                continue
            entries.append(parsed)
            by_id[parsed.floor_id] = parsed

        entries_tuple = tuple(entries)
        _CATALOG_CACHE[path_key] = (mtime, entries_tuple, by_id)
        return entries_tuple, by_id


def fetch_allowed_cdn_bytes(
    url: str,
    *,
    timeout: float = 15.0,
    max_bytes: int = MAX_CDN_IMAGE_BYTES,
    transport: httpx.BaseTransport | None = None,
) -> bytes:
    """Download CDN image bytes with per-hop URL allowlist validation and size caps."""
    if not is_allowed_cdn_url(url):
        raise ValueError("Blocked unsafe CDN URL.")

    current_url = url
    headers = {"User-Agent": "Mozilla/5.0"}
    with httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        transport=transport,
    ) as client:
        for _ in range(_MAX_CDN_REDIRECT_HOPS + 1):
            with client.stream("GET", current_url, headers=headers) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location", "").strip()
                    if not location:
                        raise ValueError("CDN redirect missing Location header.")
                    next_url = urllib.parse.urljoin(current_url, location)
                    if not is_allowed_cdn_url(next_url):
                        raise ValueError("Blocked unsafe CDN redirect URL.")
                    current_url = next_url
                    continue
                resp.raise_for_status()
                raw_len = resp.headers.get("content-length", "").strip()
                if raw_len.isdigit() and int(raw_len) > max_bytes:
                    raise ValueError("CDN response exceeds maximum allowed size.")
                chunks: list[bytes] = []
                downloaded = 0
                for chunk in resp.iter_bytes(65536):
                    if not chunk:
                        continue
                    downloaded += len(chunk)
                    if downloaded > max_bytes:
                        raise ValueError("CDN response exceeded maximum allowed size.")
                    chunks.append(chunk)
                return b"".join(chunks)
    raise ValueError("Too many CDN redirects.")


def _floor_image_file(entry: CachedFloorEntry, underground_dir: Path) -> Path:
    images_dir = underground_dir / "images"
    candidate = images_dir / f"{entry.floor_id}.png"
    if candidate.is_file():
        return candidate
    if entry.local_image:
        try:
            base_resolved = underground_dir.resolve()
            rel = (underground_dir / entry.local_image).resolve()
            if rel.is_relative_to(base_resolved) and rel != base_resolved:
                return rel
        except (OSError, ValueError):
            pass
    return candidate


def _has_local_image(entry: CachedFloorEntry, underground_dir: Path) -> bool:
    img_path = _floor_image_file(entry, underground_dir)
    try:
        return img_path.is_file() and img_path.stat().st_size > 0
    except OSError:
        return False


def list_floors(
    map_key: SubMapKey = "teyvat",
    *,
    underground_dir: Path | None = None,
) -> UndergroundFloorsResponse:
    base_dir = underground_dir if underground_dir is not None else DEFAULT_UNDERGROUND_DIR
    if map_key != "teyvat":
        return UndergroundFloorsResponse(
            map_key=map_key,
            total_count=0,
            cached_image_count=0,
            floors=[],
        )

    entries, _ = _load_catalog(base_dir)
    floors: list[UndergroundFloorOverlay] = []
    cached_count = 0
    for entry in entries:
        has_img = _has_local_image(entry, base_dir)
        if has_img:
            cached_count += 1
        floors.append(entry.to_schema(has_local_image=has_img))

    return UndergroundFloorsResponse(
        map_key="teyvat",
        total_count=len(floors),
        cached_image_count=cached_count,
        floors=floors,
    )


def get_floor_by_id(
    floor_id: int,
    *,
    underground_dir: Path | None = None,
) -> UndergroundFloorOverlay | None:
    base_dir = underground_dir if underground_dir is not None else DEFAULT_UNDERGROUND_DIR
    _, by_id = _load_catalog(base_dir)
    entry = by_id.get(floor_id)
    if entry is None:
        return None
    return entry.to_schema(has_local_image=_has_local_image(entry, base_dir))


def find_nearby_floors(
    wx: float,
    wy: float,
    radius: float = 180.0,
    *,
    underground_dir: Path | None = None,
) -> list[UndergroundFloorOverlay]:
    """Return floors whose expanded world_bounds contain (wx, wy), sorted by proximity."""
    base_dir = underground_dir if underground_dir is not None else DEFAULT_UNDERGROUND_DIR
    entries, _ = _load_catalog(base_dir)
    matches: list[tuple[float, float, UndergroundFloorOverlay]] = []
    for entry in entries:
        min_x, min_y, max_x, max_y = entry.world_bounds
        if (
            (min_x - radius) <= wx <= (max_x + radius)
            and (min_y - radius) <= wy <= (max_y + radius)
        ):
            dx = max(min_x - wx, 0.0, wx - max_x)
            dy = max(min_y - wy, 0.0, wy - max_y)
            box_dist = math.hypot(dx, dy)
            cx = (min_x + max_x) * 0.5
            cy = (min_y + max_y) * 0.5
            center_dist = math.hypot(wx - cx, wy - cy)
            schema = entry.to_schema(has_local_image=_has_local_image(entry, base_dir))
            matches.append((box_dist, center_dist, schema))

    matches.sort(key=lambda item: (item[0], item[1], item[2].floor_id))
    return [item[2] for item in matches]


def get_floor_image_path(
    floor_id: int,
    *,
    allow_network: bool = False,
    underground_dir: Path | None = None,
) -> Path | None:
    """Return cached local PNG path for a floor, optionally lazy-fetching from HoYoverse CDN."""
    base_dir = underground_dir if underground_dir is not None else DEFAULT_UNDERGROUND_DIR
    _, by_id = _load_catalog(base_dir)
    entry = by_id.get(floor_id)
    if entry is None:
        # Even without catalog entry, refuse arbitrary floor_ids unless cataloged
        return None

    img_path = _floor_image_file(entry, base_dir)
    if img_path.is_file() and img_path.stat().st_size > 0:
        return img_path

    if not allow_network or not is_allowed_cdn_url(entry.source_url):
        return None

    try:
        raw = fetch_allowed_cdn_bytes(
            entry.source_url,
            timeout=15.0,
            max_bytes=MAX_CDN_IMAGE_BYTES,
        )
        if not raw:
            return None
        with Image.open(io.BytesIO(raw)) as loaded:
            rgba = loaded.convert("RGBA")
        target_path = base_dir / "images" / f"{floor_id}.png"
        target_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target_path.with_suffix(".png.tmp")
        rgba.save(tmp_path, format="PNG")
        tmp_path.replace(target_path)
        return target_path
    except Exception:
        return None
