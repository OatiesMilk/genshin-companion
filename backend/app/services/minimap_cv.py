from __future__ import annotations

import asyncio
import ctypes
import logging
import math
import sys
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import mss
import numpy as np

from app.config import HdrMode, Settings
from app.schemas.map import (
    WORLD_MAX,
    WORLD_MIN,
    PlayerPosition,
    SubMapKey,
    TrackerMode,
    TrackerStatusResponse,
    UndergroundFloorOverlay,
)
from app.services import dpi, hdr, overlay
from app.services import submaps as submaps_service
from app.services import underground_floors as underground_floors_service

if TYPE_CHECKING:
    from app.routers.ws import WebSocketHub

logger = logging.getLogger(__name__)

WORLD_SPAN = WORLD_MAX - WORLD_MIN  # 8192.0
DEFAULT_ATLAS_SIZE = 1024
DEFAULT_MINIMAP_WORLD_SPAN = 768.0
MINIMAP_CROP_SIZE = 256
MINIMAP_INNER_MASK_RADIUS = 20
MINIMAP_OUTER_MASK_RADIUS = 104

_MOCK_WAYPOINTS: tuple[tuple[float, float], ...] = (
    (920.0, 1180.0),
    (1280.0, 920.0),
    (1420.0, 480.0),
    (980.0, -140.0),
    (520.0, -960.0),
    (-260.0, -760.0),
    (-1180.0, -640.0),
    (-1480.0, 240.0),
    (-1320.0, 1280.0),
    (-420.0, 1480.0),
    (360.0, 1420.0),
)

_SUBMAP_MOCK_WAYPOINTS: dict[SubMapKey, tuple[tuple[float, float], ...]] = {
    "teyvat": _MOCK_WAYPOINTS,
    "enkanomiya": (
        (-620.0, 540.0),
        (120.0, 680.0),
        (760.0, 180.0),
        (480.0, -540.0),
        (-340.0, -720.0),
        (-920.0, -180.0),
    ),
    "chasm_underground": (
        (420.0, 820.0),
        (880.0, 240.0),
        (360.0, -460.0),
        (-480.0, -820.0),
        (-940.0, -120.0),
        (-420.0, 520.0),
    ),
    "sea_of_bygone_eras": (
        (-860.0, 320.0),
        (-220.0, 640.0),
        (560.0, 420.0),
        (820.0, -340.0),
        (120.0, -680.0),
        (-640.0, -480.0),
    ),
    "ancient_sacred_mountain": (
        (-480.0, 740.0),
        (280.0, 760.0),
        (840.0, 140.0),
        (540.0, -640.0),
        (-260.0, -780.0),
        (-820.0, -120.0),
    ),
}

_SUBMAP_SYNTHETIC_SEEDS: dict[SubMapKey, int] = {
    "teyvat": 20261208,
    "enkanomiya": 20261209,
    "chasm_underground": 20261210,
    "sea_of_bygone_eras": 20261211,
    "ancient_sacred_mountain": 20261212,
}

# Calibrated major Teyvat cities where Genshin zooms the minimap ~3.1x closer (span ~36)
# Tuple: (city_name, world_x, world_y, roi_half_px_at_6144)
_CITY_HUBS: tuple[tuple[str, float, float, int], ...] = (
    ("Mondstadt City", 2030.0, -30.0, 180),
    ("Liyue Harbor", 1615.0, -1010.0, 220),
    ("Inazuma City", 2890.0, -1930.0, 220),
    ("Sumeru City", 490.0, -1080.0, 220),
    ("Court of Fontaine", 335.0, 475.0, 240),
    ("Stadium of the Sacred Flame", -1795.0, -1180.0, 240),
    ("Nasha Town", -1645.0, 500.0, 240),
    ("Zapolyarny Palace", -240.0, 2395.0, 260),
    ("Snezhnograd", -566.0, 2508.0, 240),
    ("Port Belovodye", 595.0, 2255.0, 220),
)


class MinimapCaptureError(RuntimeError):
    """Raised when passive mss screen capture for the minimap is unavailable."""


def clamp_world_coords(x: float, y: float) -> tuple[float, float]:
    fx = float(x)
    fy = float(y)
    if not (math.isfinite(fx) and math.isfinite(fy)):
        raise ValueError("World coordinates must be finite numbers.")
    clamped_x = min(WORLD_MAX, max(WORLD_MIN, fx))
    clamped_y = min(WORLD_MAX, max(WORLD_MIN, fy))
    return clamped_x, clamped_y


def normalize_angle(angle: float) -> float:
    fa = float(angle)
    if not math.isfinite(fa):
        raise ValueError("Angle must be a finite number.")
    norm = fa % 360.0
    if norm >= 360.0 or norm < 0.0:
        norm = 0.0
    return norm


def build_minimap_terrain_mask(size: int = MINIMAP_CROP_SIZE) -> np.ndarray:
    """Create circular inner terrain mask excluding outer HUD border and central arrow."""
    mask = np.zeros((size, size), dtype=np.uint8)
    center = (size // 2, size // 2)
    scale = size / float(MINIMAP_CROP_SIZE)
    outer_r = max(4, int(round(MINIMAP_OUTER_MASK_RADIUS * scale)))
    inner_r = max(1, int(round(MINIMAP_INNER_MASK_RADIUS * scale)))
    cv2.circle(mask, center, outer_r, 255, thickness=-1)
    cv2.circle(mask, center, inner_r, 0, thickness=-1)
    return mask


def _ensure_bgr(frame: np.ndarray) -> np.ndarray:
    if frame.ndim == 2:
        return cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
    if frame.ndim == 3 and frame.shape[2] == 4:
        return cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
    if frame.ndim == 3 and frame.shape[2] == 3:
        return frame
    raise ValueError(f"Unsupported frame shape for minimap CV: {frame.shape}")


def _minimap_crop_box(width: int, height: int) -> tuple[int, int, int, int]:
    """Return calibrated (x0, y0, x1, y1) minimap square box for a 16:9 game frame."""
    # Genshin's 16:9 Unity HUD shifts the minimap center slightly closer to top-left at <=900p
    if height <= 920:
        cx = 0.0805 * width
        cy = 0.1095 * height
    else:
        cx = 0.0860 * width
        cy = 0.1145 * height
    half = 0.090 * height
    x0 = max(0, int(round(cx - half)))
    y0 = max(0, int(round(cy - half)))
    x1 = min(width, int(round(cx + half)))
    y1 = min(height, int(round(cy + half)))
    return x0, y0, x1, y1


def crop_minimap_from_frame(frame_bgr: np.ndarray) -> np.ndarray:
    """Extract and normalize the relative 16:9 top-left minimap circle to 256x256 BGR."""
    if frame_bgr is None or frame_bgr.size == 0:
        raise ValueError("Input frame is empty.")

    bgr = _ensure_bgr(frame_bgr)
    height, width = bgr.shape[:2]
    if height <= 0 or width <= 0:
        raise ValueError("Input frame has invalid dimensions.")

    aspect = width / float(height)
    if 0.85 <= aspect <= 1.15:
        crop = bgr
    else:
        x0, y0, x1, y1 = _minimap_crop_box(width, height)
        if x1 <= x0 or y1 <= y0:
            raise ValueError("Minimap crop region is empty.")
        crop = bgr[y0:y1, x0:x1]

    crop_h, crop_w = crop.shape[:2]
    if crop_h == MINIMAP_CROP_SIZE and crop_w == MINIMAP_CROP_SIZE:
        return crop.copy()
    interp = cv2.INTER_AREA if crop_h > MINIMAP_CROP_SIZE else cv2.INTER_LINEAR
    return cv2.resize(crop, (MINIMAP_CROP_SIZE, MINIMAP_CROP_SIZE), interpolation=interp)


def _select_central_component(mask: np.ndarray, center: float) -> np.ndarray:
    """Keep only the connected foreground component closest to patch center."""
    mask_u8 = (mask.astype(np.uint8)) * 255
    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(mask_u8, connectivity=8)
    if num_labels <= 1:
        return mask

    best_label = 0
    best_score = float("inf")
    for label in range(1, num_labels):
        area = int(stats[label, cv2.CC_STAT_AREA])
        if area < 6:
            continue
        cx, cy = float(centroids[label, 0]), float(centroids[label, 1])
        dist = math.hypot(cx - center, cy - center)
        # Strongly prefer components near the minimap center with reasonable arrow area
        if dist < best_score:
            best_score = dist
            best_label = label

    if best_label == 0:
        return mask
    return labels == best_label


def estimate_player_angle(minimap_bgr: np.ndarray) -> float:
    """Estimate player heading angle [0, 360) clockwise from North from central arrow."""
    if minimap_bgr is None or minimap_bgr.size == 0:
        return 0.0

    bgr = _ensure_bgr(minimap_bgr)
    if bgr.shape[:2] != (MINIMAP_CROP_SIZE, MINIMAP_CROP_SIZE):
        bgr = cv2.resize(bgr, (MINIMAP_CROP_SIZE, MINIMAP_CROP_SIZE), interpolation=cv2.INTER_AREA)

    half_patch = 24
    c = MINIMAP_CROP_SIZE // 2
    patch = bgr[c - half_patch : c + half_patch, c - half_patch : c + half_patch]
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    s_chan = hsv[:, :, 1]
    v_chan = hsv[:, :, 2]

    yy, xx = np.mgrid[0 : 2 * half_patch, 0 : 2 * half_patch]
    center = half_patch - 0.5
    dx = xx.astype(np.float64) - center
    dy = yy.astype(np.float64) - center
    radius = np.hypot(dx, dy)
    annulus = (radius >= 2.0) & (radius <= 20.0)

    # Try pure-white low-saturation thresholds first so bright snow does not leak into the arrow
    arrow_mask = np.zeros_like(annulus, dtype=bool)
    for v_thresh, s_max in ((242, 55), (230, 255), (210, 255), (190, 255)):
        cand = annulus & (v_chan >= v_thresh) & (s_chan <= s_max)
        count = int(np.count_nonzero(cand))
        if 12 <= count <= 450:
            arrow_mask = cand
            break

    if int(np.count_nonzero(arrow_mask)) < 12:
        annulus_vals = v_chan[annulus]
        if annulus_vals.size == 0:
            return 0.0
        adaptive_thresh = max(155, int(np.percentile(annulus_vals, 90)))
        arrow_mask = annulus & (v_chan >= adaptive_thresh)

    arrow_mask = _select_central_component(arrow_mask, center)
    ys, xs = np.nonzero(arrow_mask)
    if xs.size < 6:
        return 0.0

    pts = np.column_stack((xs.astype(np.float64), ys.astype(np.float64)))
    centroid = pts.mean(axis=0)
    centered = pts - centroid

    cov = np.cov(centered, rowvar=False)
    eigvals, eigvecs = np.linalg.eigh(cov)
    principal_idx = int(np.argmax(eigvals))
    vx, vy = eigvecs[:, principal_idx]

    # Project onto principal axis & perpendicular axis to disambiguate sharp tip vs wide tail
    proj = centered[:, 0] * vx + centered[:, 1] * vy
    perp = -centered[:, 0] * vy + centered[:, 1] * vx

    pos_reach = float(np.percentile(proj, 98))
    neg_reach = float(-np.percentile(proj, 2))

    max_p = float(np.max(proj))
    min_p = float(np.min(proj))
    pos_tip = perp[proj >= max_p * 0.45] if max_p > 1e-3 else perp
    neg_tip = perp[proj <= min_p * 0.45] if min_p < -1e-3 else perp
    pos_spread = float(np.std(pos_tip)) if pos_tip.size > 1 else 0.0
    neg_spread = float(np.std(neg_tip)) if neg_tip.size > 1 else 0.0

    # Tip should have smaller lateral spread and larger extreme reach from centroid
    score_pos = (pos_reach - neg_reach) + (neg_spread - pos_spread) * 1.5
    if score_pos < 0:
        vx, vy = -vx, -vy

    # Image coords: +x is East (90 deg), -y is North (0 deg)
    angle_deg = math.degrees(math.atan2(vx, -vy))
    return normalize_angle(angle_deg)


@dataclass
class ReferenceMap:
    """Bounded Teyvat or sub-map reference atlas for fast offline & live minimap matching."""

    atlas_bgr: np.ndarray
    atlas_gray: np.ndarray
    coarse_bgr: np.ndarray
    coarse_gray: np.ndarray
    coarse_scale: float
    minimap_world_span: float = DEFAULT_MINIMAP_WORLD_SPAN
    city_rois: tuple[tuple[str, int, int, np.ndarray], ...] = ()
    map_key: SubMapKey = "teyvat"

    @property
    def width(self) -> int:
        return int(self.atlas_bgr.shape[1])

    @property
    def height(self) -> int:
        return int(self.atlas_bgr.shape[0])

    @classmethod
    def from_bgr(
        cls,
        atlas_bgr: np.ndarray,
        *,
        max_dim: int = DEFAULT_ATLAS_SIZE,
        minimap_world_span: float = DEFAULT_MINIMAP_WORLD_SPAN,
        coarse_scale: float = 0.25,
        map_key: SubMapKey = "teyvat",
    ) -> ReferenceMap:
        bgr = _ensure_bgr(atlas_bgr)
        h, w = bgr.shape[:2]
        if max(h, w) > max_dim:
            scale = max_dim / float(max(h, w))
            bgr = cv2.resize(
                bgr,
                (max(128, int(round(w * scale))), max(128, int(round(h * scale)))),
                interpolation=cv2.INTER_AREA,
            )
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        coarse_w = max(64, int(round(bgr.shape[1] * coarse_scale)))
        coarse_h = max(64, int(round(bgr.shape[0] * coarse_scale)))
        coarse_bgr = cv2.resize(bgr, (coarse_w, coarse_h), interpolation=cv2.INTER_AREA)
        coarse_gray = cv2.resize(gray, (coarse_w, coarse_h), interpolation=cv2.INTER_AREA)

        # Pre-blur major city ROIs once on high-res Teyvat maps for fast global city-zoom locks
        city_rois_list: list[tuple[str, int, int, np.ndarray]] = []
        if map_key == "teyvat" and bgr.shape[1] >= 2048:
            ah, aw = bgr.shape[:2]
            res_scale = aw / 6144.0
            for city_name, wx, wy, r_6k in _CITY_HUBS:
                cx_px = (wx - WORLD_MIN) / WORLD_SPAN * aw
                cy_px = (WORLD_MAX - wy) / WORLD_SPAN * ah
                r_px = max(64, int(round(r_6k * res_scale)))
                x0 = max(0, int(round(cx_px - r_px)))
                y0 = max(0, int(round(cy_px - r_px)))
                x1 = min(aw, int(round(cx_px + r_px)))
                y1 = min(ah, int(round(cy_px + r_px)))
                if x1 - x0 >= 64 and y1 - y0 >= 64:
                    roi_blur = cv2.GaussianBlur(bgr[y0:y1, x0:x1], (3, 3), 0)
                    city_rois_list.append((city_name, x0, y0, roi_blur))

        return cls(
            atlas_bgr=bgr,
            atlas_gray=gray,
            coarse_bgr=coarse_bgr,
            coarse_gray=coarse_gray,
            coarse_scale=coarse_scale,
            minimap_world_span=minimap_world_span,
            city_rois=tuple(city_rois_list),
            map_key=map_key,
        )

    @classmethod
    def build_synthetic_atlas(
        cls,
        size: int = DEFAULT_ATLAS_SIZE,
        *,
        minimap_world_span: float = DEFAULT_MINIMAP_WORLD_SPAN,
        seed: int = 20261208,
        map_key: SubMapKey = "teyvat",
    ) -> ReferenceMap:
        """Build a deterministic rich synthetic atlas with unique local features."""
        bounded_size = min(DEFAULT_ATLAS_SIZE, max(256, int(size)))
        yy, xx = np.mgrid[0:bounded_size, 0:bounded_size].astype(np.float32)
        nx = xx / float(bounded_size)
        ny = yy / float(bounded_size)

        # Multi-frequency non-repeating topographic base
        ridge_a = np.sin(nx * 19.3 + np.cos(ny * 11.7) * 1.4)
        ridge_b = np.cos(ny * 23.1 - np.sin(nx * 14.9) * 1.3)
        ridge_c = np.sin((nx * 37.0 + ny * 29.0) * 0.85)
        diag_grad = (nx - 0.5) * 0.7 + (ny - 0.5) * 0.5

        blue = np.clip(62.0 + 28.0 * ridge_a + 18.0 * ridge_c - 30.0 * nx, 12, 235)
        green = np.clip(78.0 + 34.0 * ridge_b + 22.0 * ridge_a + 24.0 * diag_grad, 15, 240)
        red = np.clip(58.0 + 30.0 * ridge_c - 20.0 * ridge_b + 32.0 * ny, 12, 235)
        atlas = np.stack([blue, green, red], axis=-1).astype(np.uint8)

        # Overlay seeded distinct landmarks, roads, rivers, and region contours
        rng = np.random.default_rng(seed)
        for idx in range(220):
            cx = int(rng.integers(20, bounded_size - 20))
            cy = int(rng.integers(20, bounded_size - 20))
            rad = int(rng.integers(10, 42))
            color = tuple(int(c) for c in rng.integers(30, 225, size=3))
            if idx % 3 == 0:
                cv2.circle(atlas, (cx, cy), rad, color, thickness=-1)
                cv2.circle(atlas, (cx, cy), max(3, rad // 2), (210, 195, 130), thickness=2)
            elif idx % 3 == 1:
                pts = np.array(
                    [
                        [cx - rad, cy],
                        [cx, cy - rad // 2],
                        [cx + rad, cy + rad // 3],
                        [cx - rad // 3, cy + rad],
                    ],
                    dtype=np.int32,
                )
                cv2.fillPoly(atlas, [pts], color)
            else:
                x2 = int(np.clip(cx + rng.integers(-90, 90), 8, bounded_size - 8))
                y2 = int(np.clip(cy + rng.integers(-90, 90), 8, bounded_size - 8))
                cv2.line(atlas, (cx, cy), (x2, y2), color, thickness=int(rng.integers(2, 6)))

        # Fine non-periodic noise so flat pockets cannot match
        noise = rng.normal(0.0, 9.0, size=(bounded_size, bounded_size, 3)).astype(np.float32)
        atlas = np.clip(atlas.astype(np.float32) + noise, 0, 255).astype(np.uint8)
        atlas = cv2.GaussianBlur(atlas, (3, 3), sigmaX=0.6)
        return cls.from_bgr(
            atlas,
            max_dim=bounded_size,
            minimap_world_span=minimap_world_span,
            map_key=map_key,
        )

    @staticmethod
    def resolve_reference_path(settings: Settings) -> Path | None:
        ref_path = settings.MAP_REFERENCE_PATH.strip()
        if not ref_path:
            return None
        candidate = Path(ref_path)
        if not candidate.is_file():
            return None
        return candidate

    @classmethod
    def from_settings(cls, settings: Settings) -> ReferenceMap | None:
        ref_path = settings.MAP_REFERENCE_PATH.strip()
        if ref_path:
            candidate = Path(ref_path)
            if candidate.is_file():
                loaded = cv2.imread(str(candidate), cv2.IMREAD_COLOR)
                if loaded is not None and loaded.size > 0:
                    # High-res real Teyvat map (>=2048px): keep up to 6K detail & 2K coarse search
                    max_side = max(loaded.shape[:2])
                    if max_side >= 2048:
                        target_dim = min(6144, max_side)
                        coarse_scale = min(0.5, 2048.0 / float(target_dim))
                        return cls.from_bgr(
                            loaded,
                            max_dim=target_dim,
                            minimap_world_span=112.0,
                            coarse_scale=coarse_scale,
                            map_key="teyvat",
                        )
                    return cls.from_bgr(loaded, map_key="teyvat")
            if not settings.MOCK_MODE:
                return None
        if not settings.MOCK_MODE:
            # Never silently fall back to the procedural synthetic atlas in live mode
            return None
        return cls.build_synthetic_atlas(DEFAULT_ATLAS_SIZE, map_key="teyvat")

    @classmethod
    def from_submap(
        cls,
        settings: Settings,
        map_key: str,
        *,
        submaps_dir: Path | None = None,
    ) -> ReferenceMap | None:
        canonical = submaps_service.validate_submap_key(map_key)
        if canonical == "teyvat":
            return cls.from_settings(settings)

        base_dir = submaps_dir if submaps_dir is not None else submaps_service.DEFAULT_SUBMAPS_DIR
        ref_path = submaps_service.resolve_submap_reference_path(canonical, submaps_dir=base_dir)
        meta = submaps_service.load_submap_meta(canonical, submaps_dir=base_dir)
        spec = submaps_service.SUBMAP_REGISTRY[canonical]
        world_span = (
            float(meta["minimap_world_span"])
            if meta is not None and "minimap_world_span" in meta
            else spec.minimap_world_span
        )

        if ref_path.is_file():
            loaded = cv2.imread(str(ref_path), cv2.IMREAD_COLOR)
            if loaded is not None and loaded.size > 0:
                return cls.from_bgr(
                    loaded,
                    max_dim=4096,
                    minimap_world_span=world_span,
                    coarse_scale=0.25,
                    map_key=canonical,
                )

        if settings.MOCK_MODE:
            return cls.build_synthetic_atlas(
                DEFAULT_ATLAS_SIZE,
                minimap_world_span=world_span,
                seed=_SUBMAP_SYNTHETIC_SEEDS[canonical],
                map_key=canonical,
            )
        return None

    def world_to_atlas_px(self, x: float, y: float) -> tuple[float, float]:
        cx, cy = clamp_world_coords(x, y)
        px = ((cx - WORLD_MIN) / WORLD_SPAN) * self.width
        py = ((WORLD_MAX - cy) / WORLD_SPAN) * self.height
        return px, py

    def atlas_px_to_world(self, px: float, py: float) -> tuple[float, float]:
        wx = WORLD_MIN + (float(px) / self.width) * WORLD_SPAN
        wy = WORLD_MAX - (float(py) / self.height) * WORLD_SPAN
        return clamp_world_coords(wx, wy)

    def render_synthetic_minimap_patch(
        self,
        x: float,
        y: float,
        angle: float,
        *,
        size: int = MINIMAP_CROP_SIZE,
        world_span: float | None = None,
    ) -> np.ndarray:
        """Render a synthetic square minimap patch centered at world (x, y) with heading."""
        span = world_span or self.minimap_world_span
        px, py = self.world_to_atlas_px(x, y)
        half_px = max(8.0, ((span / WORLD_SPAN) * self.width) / 2.0)

        # Extract subpixel patch centered at (px, py)
        src_size = max(16, int(round(half_px * 2.0)))
        patch = cv2.getRectSubPix(self.atlas_bgr, (src_size, src_size), (px, py))
        minimap = cv2.resize(patch, (size, size), interpolation=cv2.INTER_LINEAR)

        # Draw outer dark slate HUD border ring outside radius 116/256*size
        center = size // 2
        outer_r = int(round(116.0 * (size / float(MINIMAP_CROP_SIZE))))
        ring_mask = np.zeros((size, size), dtype=np.uint8)
        cv2.circle(ring_mask, (center, center), outer_r, 255, thickness=-1)
        minimap[ring_mask == 0] = (24, 18, 12)
        cv2.circle(minimap, (center, center), outer_r, (94, 175, 212), thickness=2)

        # Draw crisp directional player arrow inside central 20px radius
        rad = math.radians(normalize_angle(angle))
        # Compass angle clockwise from North: forward = (sin(rad), -cos(rad))
        fx, fy = math.sin(rad), -math.cos(rad)
        rx, ry = math.cos(rad), math.sin(rad)
        scale = size / float(MINIMAP_CROP_SIZE)
        tip = (int(round(center + fx * 15 * scale)), int(round(center + fy * 15 * scale)))
        left = (
            int(round(center - fx * 10 * scale - rx * 9 * scale)),
            int(round(center - fy * 10 * scale - ry * 9 * scale)),
        )
        notch = (int(round(center - fx * 4 * scale)), int(round(center - fy * 4 * scale)))
        right = (
            int(round(center - fx * 10 * scale + rx * 9 * scale)),
            int(round(center - fy * 10 * scale + ry * 9 * scale)),
        )
        arrow_poly = np.array([tip, left, notch, right], dtype=np.int32)
        cv2.fillPoly(minimap, [arrow_poly], (255, 245, 220))
        cv2.polylines(minimap, [arrow_poly], isClosed=True, color=(240, 199, 94), thickness=1)
        return minimap

    def render_synthetic_frame(
        self,
        x: float,
        y: float,
        angle: float,
        *,
        resolution: tuple[int, int] = (1920, 1080),
        world_span: float | None = None,
    ) -> np.ndarray:
        """Render a synthetic 16:9 game frame with minimap at relative 16:9 coordinates."""
        width, height = resolution
        frame = np.full((height, width, 3), (26, 22, 18), dtype=np.uint8)
        x0, y0, x1, y1 = _minimap_crop_box(width, height)
        patch_w = max(32, x1 - x0)
        patch_h = max(32, y1 - y0)
        patch_size = min(patch_w, patch_h)
        minimap = self.render_synthetic_minimap_patch(
            x, y, angle, size=patch_size, world_span=world_span
        )
        frame[y0 : y0 + patch_size, x0 : x0 + patch_size] = minimap
        return frame


def _run_masked_template_match(
    search_gray: np.ndarray,
    template_gray: np.ndarray,
    template_mask: np.ndarray,
    *,
    use_color_similarity: bool = False,
) -> tuple[float, int, int]:
    """Run masked template matching safely without NaN/Inf artifacts."""
    sh, sw = search_gray.shape[:2]
    th, tw = template_gray.shape[:2]
    if sh < th or sw < tw or th < 8 or tw < 8:
        return 0.0, 0, 0

    ccoeff = cv2.matchTemplate(
        search_gray,
        template_gray,
        cv2.TM_CCOEFF_NORMED,
        mask=template_mask,
    )
    if not np.all(np.isfinite(ccoeff)):
        ccoeff = np.nan_to_num(ccoeff, nan=0.0, posinf=0.0, neginf=0.0)

    if use_color_similarity:
        sqdiff = cv2.matchTemplate(
            search_gray,
            template_gray,
            cv2.TM_SQDIFF_NORMED,
            mask=template_mask,
        )
        if not np.all(np.isfinite(sqdiff)):
            sqdiff = np.nan_to_num(sqdiff, nan=1.0, posinf=1.0, neginf=1.0)
        # Multiplicative gating keeps bright-snow terrain from inflating weak correlations
        res = np.clip(ccoeff, 0.0, 1.0) * (0.65 + 0.35 * np.clip(1.0 - sqdiff, 0.0, 1.0))
    else:
        res = ccoeff

    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    score = float(max(0.0, min(1.0, max_val)))
    return score, int(max_loc[0]), int(max_loc[1])


def _orb_verify_patch(
    minimap_gray: np.ndarray,
    atlas_patch_gray: np.ndarray,
) -> float:
    """Lightweight ORB keypoint ratio check for borderline template matches."""
    if atlas_patch_gray.size == 0:
        return 0.0
    resized_patch = cv2.resize(
        atlas_patch_gray,
        (minimap_gray.shape[1], minimap_gray.shape[0]),
        interpolation=cv2.INTER_LINEAR,
    )
    orb = cv2.ORB_create(nfeatures=96)
    kp1, des1 = orb.detectAndCompute(minimap_gray, None)
    kp2, des2 = orb.detectAndCompute(resized_patch, None)
    if des1 is None or des2 is None or len(kp1) < 4 or len(kp2) < 4:
        return 0.0
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
    matches = matcher.match(des1, des2)
    if not matches:
        return 0.0
    good = [m for m in matches if m.distance <= 48]
    return min(1.0, len(good) / 16.0)


def _build_camera_cone_mask(minimap_bgr: np.ndarray) -> np.ndarray:
    """Detect and mask only the translucent radial cyan camera-FOV cone near minimap center.

    Restricts masking strictly to the inner radial band (10%..36% of diameter) and the
    dominant angular wedge (+/-42 deg) so outer-ring lakes and oceans stay unmasked.
    """
    h, w = minimap_bgr.shape[:2]
    cy, cx = h / 2.0, w / 2.0
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx = xx - cx
    dy = yy - cy
    rr = np.hypot(dx, dy)

    inner_r = 0.10 * h
    outer_r = 0.36 * h
    in_band = (rr >= inner_r) & (rr <= outer_r)

    hsv = cv2.cvtColor(minimap_bgr, cv2.COLOR_BGR2HSV)
    cyan_cone = (
        in_band
        & (hsv[:, :, 0] >= 88)
        & (hsv[:, :, 0] <= 114)
        & (hsv[:, :, 1] >= 65)
        & (hsv[:, :, 2] >= 155)
    )
    if int(np.count_nonzero(cyan_cone)) < 24:
        return np.zeros((h, w), dtype=np.uint8)

    angles = np.arctan2(dy[cyan_cone], dx[cyan_cone])
    sin_m = float(np.mean(np.sin(angles)))
    cos_m = float(np.mean(np.cos(angles)))
    if math.hypot(sin_m, cos_m) < 0.50:
        return np.zeros((h, w), dtype=np.uint8)
    mean_angle = float(math.atan2(sin_m, cos_m))
    all_angles = np.arctan2(dy, dx)
    ang_diff = np.abs(np.arctan2(np.sin(all_angles - mean_angle), np.cos(all_angles - mean_angle)))

    wedge = in_band & (ang_diff <= math.radians(42.0))
    outside = in_band & ~wedge
    in_density = int(np.count_nonzero(wedge & cyan_cone)) / max(1, int(np.count_nonzero(wedge)))
    out_density = int(np.count_nonzero(outside & cyan_cone)) / max(
        1, int(np.count_nonzero(outside))
    )
    if in_density < max(0.15, out_density * 2.0):
        return np.zeros((h, w), dtype=np.uint8)
    mask = (wedge & cyan_cone).astype(np.uint8) * 255
    return cv2.dilate(mask, np.ones((5, 5), np.uint8), iterations=1)


def _build_ui_icon_free_mask(minimap_bgr: np.ndarray, base_ring_mask: np.ndarray) -> np.ndarray:
    """Exclude dark shop icons, filled white-ringed boss/leyline icons, and camera-FOV cone."""
    hsv = cv2.cvtColor(minimap_bgr, cv2.COLOR_BGR2HSV)
    ui_dark = (hsv[:, :, 2] < 65).astype(np.uint8) * 255
    white_ring = ((hsv[:, :, 1] < 45) & (hsv[:, :, 2] > 215)).astype(np.uint8) * 255
    white_ring_d = cv2.dilate(white_ring, np.ones((3, 3), np.uint8), iterations=1)
    contours, _ = cv2.findContours(white_ring_d, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled_icons = np.zeros_like(white_ring_d)
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if 80.0 <= area <= 1800.0:
            _x, _y, bw, bh = cv2.boundingRect(cnt)
            aspect = bw / max(1.0, float(bh))
            extent = area / max(1.0, float(bw * bh))
            if 0.45 <= aspect <= 2.2 and extent >= 0.35:
                cv2.drawContours(filled_icons, [cnt], -1, 255, thickness=-1)

    ui_pixels = cv2.dilate(
        cv2.bitwise_or(ui_dark, filled_icons), np.ones((5, 5), np.uint8), iterations=1
    )
    cone_pixels = _build_camera_cone_mask(minimap_bgr)
    excluded = cv2.bitwise_or(ui_pixels, cone_pixels)

    # Also detect the full-radius translucent camera-FOV wedge on flat low-contrast surfaces
    h, w = minimap_bgr.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    dx = xx.astype(np.float32) - (w - 1) / 2.0
    dy = yy.astype(np.float32) - (h - 1) / 2.0
    rad = np.hypot(dx, dy)
    ang = np.arctan2(dy, dx)
    valid_ring = (rad >= 20.0) & (rad <= 95.0) & (excluded == 0)
    v_chan = hsv[:, :, 2].astype(np.float32)
    sector_vals: list[tuple[float, float]] = []
    if int(np.count_nonzero(valid_ring)) > 100 and float(np.std(v_chan[valid_ring])) < 26.0:
        for deg in range(0, 360, 10):
            a0 = math.radians(deg - 180)
            diff = np.abs(np.arctan2(np.sin(ang - a0), np.cos(ang - a0)))
            sec = valid_ring & (diff <= math.radians(42.0))
            if int(np.count_nonzero(sec)) > 50:
                sector_vals.append((float(v_chan[sec].mean()), a0))
    if sector_vals:
        best_v, best_a = max(sector_vals, key=lambda t: t[0])
        med_v = float(np.median([t[0] for t in sector_vals]))
        if best_v - med_v >= 8.0:
            diff_best = np.abs(np.arctan2(np.sin(ang - best_a), np.cos(ang - best_a)))
            cone_full = ((rad >= 16.0) & (rad <= 108.0) & (diff_best <= math.radians(45.0))).astype(
                np.uint8
            ) * 255
            excluded = cv2.bitwise_or(excluded, cone_full)

    combined = cv2.bitwise_and(base_ring_mask, 255 - excluded)
    # Keep base ring mask if icon/cone masking removed too much area
    if int(np.count_nonzero(combined)) < int(np.count_nonzero(base_ring_mask) * 0.25):
        return base_ring_mask
    return combined


def match_minimap_to_world(
    minimap_bgr: np.ndarray,
    reference_map: ReferenceMap,
    *,
    prev_world_pos: tuple[float, float] | None = None,
    scales: tuple[float, ...] = (0.9, 1.0, 1.1),
) -> tuple[float, float, float]:
    """Match a 256x256 minimap crop against ReferenceMap, returning (x, y, confidence)."""
    if minimap_bgr is None or minimap_bgr.size == 0:
        return 0.0, 0.0, 0.0

    bgr = _ensure_bgr(minimap_bgr)
    if bgr.shape[:2] != (MINIMAP_CROP_SIZE, MINIMAP_CROP_SIZE):
        bgr = cv2.resize(bgr, (MINIMAP_CROP_SIZE, MINIMAP_CROP_SIZE), interpolation=cv2.INTER_AREA)

    minimap_gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    mask_256 = build_minimap_terrain_mask(MINIMAP_CROP_SIZE)

    _, stddev = cv2.meanStdDev(minimap_gray, mask=mask_256)
    if float(stddev[0][0]) < 6.0:
        return 0.0, 0.0, 0.0

    base_tpl = max(
        16,
        int(round((reference_map.minimap_world_span / WORLD_SPAN) * reference_map.width)),
    )

    # Light 3x3 blur on high-res real maps suppresses sharp minimap UI icons (shops/quests)
    use_blur = reference_map.width >= 2048
    bgr_match = cv2.GaussianBlur(bgr, (3, 3), 0) if use_blur else bgr
    icon_free_mask_256 = _build_ui_icon_free_mask(bgr, mask_256) if use_blur else mask_256

    def _refine_in_roi(
        center_px: float,
        center_py: float,
        roi_half: int,
        *,
        search_scales: tuple[float, ...] = scales,
        use_icon_mask: bool = False,
    ) -> tuple[float, float, float]:
        x0 = max(0, int(round(center_px - roi_half)))
        y0 = max(0, int(round(center_py - roi_half)))
        x1 = min(reference_map.width, int(round(center_px + roi_half)))
        y1 = min(reference_map.height, int(round(center_py + roi_half)))
        roi_bgr = reference_map.atlas_bgr[y0:y1, x0:x1]
        if use_blur and roi_bgr.size > 0:
            roi_bgr = cv2.GaussianBlur(roi_bgr, (3, 3), 0)

        active_mask = icon_free_mask_256 if use_icon_mask else mask_256
        best_score = 0.0
        best_cx = center_px
        best_cy = center_py
        best_tpl_size = base_tpl

        for scale in search_scales:
            tpl_size = max(16, int(round(base_tpl * scale)))
            if roi_bgr.shape[0] < tpl_size or roi_bgr.shape[1] < tpl_size:
                continue
            tpl_bgr = cv2.resize(bgr_match, (tpl_size, tpl_size), interpolation=cv2.INTER_AREA)
            tpl_mask = cv2.resize(
                active_mask, (tpl_size, tpl_size), interpolation=cv2.INTER_NEAREST
            )
            score, loc_x, loc_y = _run_masked_template_match(
                roi_bgr,
                tpl_bgr,
                tpl_mask,
                use_color_similarity=use_blur,
            )
            if score > best_score:
                best_score = score
                best_cx = x0 + loc_x + tpl_size / 2.0
                best_cy = y0 + loc_y + tpl_size / 2.0
                best_tpl_size = tpl_size

        # Reject matches on flat/blank atlas patches
        px0 = max(0, int(round(best_cx - best_tpl_size / 2.0)))
        py0 = max(0, int(round(best_cy - best_tpl_size / 2.0)))
        px1 = min(reference_map.width, px0 + best_tpl_size)
        py1 = min(reference_map.height, py0 + best_tpl_size)
        matched_patch = reference_map.atlas_gray[py0:py1, px0:px1]
        if matched_patch.size == 0 or float(np.std(matched_patch)) < 6.0:
            return 0.0, 0.0, 0.0

        # Only apply ORB secondary check on synthetic/low-res atlases (56px real patches lack kp)
        if not use_blur and 0.40 <= best_score < 0.72:
            orb_score = _orb_verify_patch(minimap_gray, matched_patch)
            best_score = min(1.0, max(0.0, best_score * 0.92 + orb_score * 0.08))

        wx, wy = reference_map.atlas_px_to_world(best_cx, best_cy)
        return wx, wy, best_score

    is_teyvat = reference_map.map_key == "teyvat"
    local_fallback: tuple[float, float, float] | None = None

    # 1. Fast local ROI refinement around previous tracked coordinate
    if prev_world_pos is not None:
        prev_px, prev_py = reference_map.world_to_atlas_px(*prev_world_pos)
        res_ratio = reference_map.width / 4096.0
        if is_teyvat:
            local_half = max(96, int(round(104 * res_ratio))) if use_blur else 112
            local_scales = scales
        else:
            local_half = max(112, int(round(base_tpl * 0.90)))
            local_scales = (0.70, 0.85, 1.0, 1.15, 1.30)

        wx, wy, score = _refine_in_roi(
            prev_px,
            prev_py,
            roi_half=local_half,
            search_scales=local_scales,
            use_icon_mask=use_blur,
        )
        local_dist = math.hypot(wx - prev_world_pos[0], wy - prev_world_pos[1])
        if score >= 0.72 and (not (is_teyvat and use_blur) or local_dist <= 75.0 or score >= 0.88):
            return wx, wy, score
        local_fallback = (wx, wy, score)

        # 1b. City-zoom fallback: Genshin zooms the minimap ~3.1x inside major city hubs
        near_city_hub = any(
            x0 <= prev_px <= x0 + roi_blur.shape[1] and y0 <= prev_py <= y0 + roi_blur.shape[0]
            for _name, x0, y0, roi_blur in reference_map.city_rois
        )
        if is_teyvat and use_blur and near_city_hub:
            city_half = max(48, int(round(64 * res_ratio)))
            cwx, cwy, cscore = _refine_in_roi(
                prev_px,
                prev_py,
                roi_half=city_half,
                search_scales=(0.29, 0.32, 0.36, 0.42),
                use_icon_mask=True,
            )
            city_dist = math.hypot(cwx - prev_world_pos[0], cwy - prev_world_pos[1])
            if cscore >= 0.65 and cscore >= score and (city_dist <= 60.0 or cscore >= 0.88):
                return cwx, cwy, cscore
            if cscore > local_fallback[2]:
                local_fallback = (cwx, cwy, cscore)
        if use_blur and score >= 0.58 and (not is_teyvat or local_dist <= 75.0):
            return wx, wy, score

    # 2. Coarse pass across downsampled BGR atlas -> refine top peaks at full resolution
    coarse_base = max(12, int(round(base_tpl * reference_map.coarse_scale)))
    coarse_tpl = cv2.resize(
        bgr_match if use_blur else bgr, (coarse_base, coarse_base), interpolation=cv2.INTER_AREA
    )
    coarse_mask = cv2.resize(
        icon_free_mask_256 if use_blur else mask_256,
        (coarse_base, coarse_base),
        interpolation=cv2.INTER_NEAREST,
    )

    ch, cw = reference_map.coarse_bgr.shape[:2]
    if ch < coarse_base or cw < coarse_base:
        return 0.0, 0.0, 0.0

    coarse_cc = cv2.matchTemplate(
        reference_map.coarse_bgr,
        coarse_tpl,
        cv2.TM_CCOEFF_NORMED,
        mask=coarse_mask,
    )
    if not np.all(np.isfinite(coarse_cc)):
        coarse_cc = np.nan_to_num(coarse_cc, nan=-1.0, posinf=-1.0, neginf=-1.0)

    if use_blur:
        coarse_sq = cv2.matchTemplate(
            reference_map.coarse_bgr,
            coarse_tpl,
            cv2.TM_SQDIFF_NORMED,
            mask=coarse_mask,
        )
        if not np.all(np.isfinite(coarse_sq)):
            coarse_sq = np.nan_to_num(coarse_sq, nan=1.0, posinf=1.0, neginf=1.0)
        coarse_res = np.clip(coarse_cc, 0.0, 1.0) * (
            0.65 + 0.35 * np.clip(1.0 - coarse_sq, 0.0, 1.0)
        )
    else:
        coarse_res = coarse_cc

    candidates: list[tuple[float, float]] = []
    res_work = coarse_res.copy()
    max_candidates = 6 if not is_teyvat else (8 if use_blur else 6)
    for _ in range(max_candidates):
        _, peak_val, _, peak_loc = cv2.minMaxLoc(res_work)
        if peak_val <= 0.1:
            break
        full_cx = (peak_loc[0] + coarse_base / 2.0) / reference_map.coarse_scale
        full_cy = (peak_loc[1] + coarse_base / 2.0) / reference_map.coarse_scale
        candidates.append((full_cx, full_cy))
        # Suppress neighborhood around this peak to find next candidate
        sup_r = max(8, coarse_base // 2)
        sx0 = max(0, peak_loc[0] - sup_r)
        sy0 = max(0, peak_loc[1] - sup_r)
        sx1 = min(res_work.shape[1], peak_loc[0] + sup_r + 1)
        sy1 = min(res_work.shape[0], peak_loc[1] + sup_r + 1)
        res_work[sy0:sy1, sx0:sx1] = -1.0

    cand_roi_half = max(112, int(round(base_tpl * 0.85))) if not is_teyvat else 96
    cand_scales = (0.65, 0.80, 1.0, 1.25) if not is_teyvat else scales

    best_result = (0.0, 0.0, 0.0)
    for cand_cx, cand_cy in candidates:
        res_cand = _refine_in_roi(
            cand_cx,
            cand_cy,
            roi_half=cand_roi_half,
            search_scales=cand_scales,
            use_icon_mask=use_blur,
        )
        if res_cand[2] > best_result[2]:
            best_result = res_cand
            if best_result[2] >= 0.92:
                break

    # 3. Global City-Hub fallback: if Teyvat open-world match is uncertain (<0.80), scan the 8
    # pre-blurred major Teyvat cities at city-zoom scale (~3.1x closer, span 32/36/40).
    if is_teyvat and use_blur and best_result[2] < 0.80 and reference_map.city_rois:
        city_scales = (0.29, 0.32, 0.36)
        city_templates = []
        for scale in city_scales:
            tpl_size = max(16, int(round(base_tpl * scale)))
            tpl_bgr = cv2.resize(bgr_match, (tpl_size, tpl_size), interpolation=cv2.INTER_AREA)
            tpl_mask = cv2.resize(
                icon_free_mask_256, (tpl_size, tpl_size), interpolation=cv2.INTER_NEAREST
            )
            city_templates.append((tpl_size, tpl_bgr, tpl_mask))

        best_city = (0.0, 0.0, 0.0)
        for _city_name, x0, y0, roi_blur in reference_map.city_rois:
            for tpl_size, tpl_bgr, tpl_mask in city_templates:
                score, loc_x, loc_y = _run_masked_template_match(
                    roi_blur,
                    tpl_bgr,
                    tpl_mask,
                    use_color_similarity=True,
                )
                if score > best_city[2]:
                    cx = x0 + loc_x + tpl_size / 2.0
                    cy = y0 + loc_y + tpl_size / 2.0
                    wx, wy = reference_map.atlas_px_to_world(cx, cy)
                    best_city = (wx, wy, score)
            if best_city[2] >= 0.88:
                break

        if best_city[2] > best_result[2]:
            best_result = best_city

    if local_fallback is not None and local_fallback[2] > best_result[2]:
        return local_fallback

    return best_result


def detect_underground_minimap_style(minimap_bgr: np.ndarray) -> tuple[bool, float]:
    """Detect whether a 256x256 minimap patch displays Genshin's dark slate underground style."""
    if minimap_bgr is None or minimap_bgr.size == 0:
        return False, 0.0

    bgr = _ensure_bgr(minimap_bgr)
    if bgr.shape[:2] != (MINIMAP_CROP_SIZE, MINIMAP_CROP_SIZE):
        bgr = cv2.resize(bgr, (MINIMAP_CROP_SIZE, MINIMAP_CROP_SIZE), interpolation=cv2.INTER_AREA)

    mask_256 = build_minimap_terrain_mask(MINIMAP_CROP_SIZE)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    _, stddev = cv2.meanStdDev(gray, mask=mask_256)
    gray_std = float(stddev[0][0])
    if gray_std < 12.0:
        return False, 0.0

    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    masked_hsv = hsv[mask_256 > 0]
    if masked_hsv.size == 0:
        return False, 0.0

    s_vals = masked_hsv[:, 1]
    v_vals = masked_hsv[:, 2]
    slate_mask = (v_vals >= 20) & (v_vals <= 115) & (s_vals <= 75)
    slate_ratio = float(np.mean(slate_mask))
    mean_v = float(np.mean(v_vals))
    mean_s = float(np.mean(s_vals))
    is_cave_style = (slate_ratio >= 0.58) and (22.0 <= mean_v <= 105.0) and (mean_s <= 72.0)
    return is_cave_style, slate_ratio


_UNDERGROUND_FLOOR_CACHE_MAX = 64
_UNDERGROUND_FLOOR_CACHE: OrderedDict[
    tuple[str, int, int, float, float],
    tuple[np.ndarray, int, int, int, int],
] = OrderedDict()


def _load_prepared_underground_floor(
    img_path: Path,
    minimap_world_span: float,
    world_bounds: tuple[float, float, float, float],
) -> tuple[np.ndarray, int, int, int, int] | None:
    """Load, alpha-composite, downscale (base_tpl <= 64px), pad, and blur a floor PNG."""
    min_x, min_y, max_x, max_y = world_bounds
    span_x = max_x - min_x
    if span_x <= 0.0 or max_y <= min_y:
        return None

    try:
        st = img_path.stat()
    except OSError:
        return None

    cache_key = (
        str(img_path.resolve()),
        int(st.st_mtime_ns),
        int(st.st_size),
        round(float(minimap_world_span), 2),
        round(float(span_x), 2),
    )
    cached = _UNDERGROUND_FLOOR_CACHE.get(cache_key)
    if cached is not None:
        _UNDERGROUND_FLOOR_CACHE.move_to_end(cache_key)
        return cached

    raw = cv2.imread(str(img_path), cv2.IMREAD_UNCHANGED)
    if raw is None or raw.size == 0:
        return None

    if raw.ndim == 3 and raw.shape[2] == 4:
        alpha = raw[:, :, 3]
        composited = raw[:, :, :3].copy()
        composited[alpha <= 128] = (38, 35, 32)
    else:
        composited = _ensure_bgr(raw)

    img_h, img_w = composited.shape[:2]
    if img_w <= 0 or img_h <= 0:
        return None

    world_per_px = span_x / float(img_w)
    if world_per_px <= 0.0:
        return None

    base_tpl_native = minimap_world_span / world_per_px
    if base_tpl_native > 64.0:
        downscale = 64.0 / base_tpl_native
        sw = max(32, int(round(img_w * downscale)))
        sh = max(32, int(round(img_h * downscale)))
        scaled = cv2.resize(composited, (sw, sh), interpolation=cv2.INTER_AREA)
    else:
        sw, sh = img_w, img_h
        scaled = composited

    base_tpl = max(16, int(round(minimap_world_span / (span_x / float(sw)))))
    max_tpl = max(16, int(round(base_tpl * 1.15)))
    pad = max((max_tpl + 1) // 2, 24)

    padded_floor = cv2.copyMakeBorder(
        scaled,
        pad,
        pad,
        pad,
        pad,
        cv2.BORDER_CONSTANT,
        value=(38, 35, 32),
    )
    padded_blur = cv2.GaussianBlur(padded_floor, (3, 3), 0)
    padded_blur.setflags(write=False)

    entry = (padded_blur, sw, sh, base_tpl, pad)
    _UNDERGROUND_FLOOR_CACHE[cache_key] = entry
    while len(_UNDERGROUND_FLOOR_CACHE) > _UNDERGROUND_FLOOR_CACHE_MAX:
        _UNDERGROUND_FLOOR_CACHE.popitem(last=False)
    return entry


def match_minimap_against_underground_floors(
    minimap_bgr: np.ndarray,
    candidate_floors: Sequence[UndergroundFloorOverlay],
    images_dir: Path,
    *,
    minimap_world_span: float = 112.0,
    min_confidence: float = 0.55,
    max_candidates: int = 6,
) -> tuple[int, str, float, float, float] | None:
    """Match a minimap patch against nearby cached Teyvat underground floor PNG overlays."""
    if minimap_bgr is None or minimap_bgr.size == 0 or not candidate_floors:
        return None

    bgr = _ensure_bgr(minimap_bgr)
    if bgr.shape[:2] != (MINIMAP_CROP_SIZE, MINIMAP_CROP_SIZE):
        bgr = cv2.resize(bgr, (MINIMAP_CROP_SIZE, MINIMAP_CROP_SIZE), interpolation=cv2.INTER_AREA)

    mask_256 = build_minimap_terrain_mask(MINIMAP_CROP_SIZE)
    icon_free_mask_256 = _build_ui_icon_free_mask(bgr, mask_256)
    bgr_match = cv2.GaussianBlur(bgr, (3, 3), 0)

    best_match: tuple[int, str, float, float, float] | None = None
    best_score = 0.0

    for floor in candidate_floors[: max(1, int(max_candidates))]:
        img_path = images_dir / f"{floor.floor_id}.png"
        if not img_path.is_file():
            continue
        prepared = _load_prepared_underground_floor(
            img_path, minimap_world_span, floor.world_bounds
        )
        if prepared is None:
            continue
        padded_blur, img_w, img_h, base_tpl, pad = prepared
        min_x, min_y, max_x, max_y = floor.world_bounds

        for scale in (0.85, 1.0, 1.15):
            tpl_size = max(16, int(round(base_tpl * scale)))
            if padded_blur.shape[0] < tpl_size or padded_blur.shape[1] < tpl_size:
                continue
            tpl_bgr = cv2.resize(bgr_match, (tpl_size, tpl_size), interpolation=cv2.INTER_AREA)
            tpl_mask = cv2.resize(
                icon_free_mask_256,
                (tpl_size, tpl_size),
                interpolation=cv2.INTER_NEAREST,
            )
            score, loc_x, loc_y = _run_masked_template_match(
                padded_blur,
                tpl_bgr,
                tpl_mask,
                use_color_similarity=True,
            )
            if score > best_score:
                cx_px = loc_x + tpl_size / 2.0 - pad
                cy_px = loc_y + tpl_size / 2.0 - pad
                raw_wx = min_x + (cx_px / float(img_w)) * (max_x - min_x)
                raw_wy = max_y - (cy_px / float(img_h)) * (max_y - min_y)
                clamped_wx = min(max_x, max(min_x, raw_wx))
                clamped_wy = min(max_y, max(min_y, raw_wy))
                wx, wy = clamp_world_coords(clamped_wx, clamped_wy)
                best_score = score
                best_match = (floor.floor_id, floor.name, wx, wy, score)

        if best_score >= 0.82:
            break

    if best_match is not None and best_score >= min_confidence:
        return best_match
    return None


class PositionSmoother:
    """Confidence-gated EMA smoother with circular angle interpolation and teleport snap."""

    def __init__(
        self,
        *,
        alpha: float = 0.35,
        confidence_threshold: float = 0.55,
        teleport_distance: float = 600.0,
        teleport_confidence: float = 0.75,
    ) -> None:
        self.alpha = float(alpha)
        self.confidence_threshold = float(confidence_threshold)
        self.teleport_distance = float(teleport_distance)
        self.teleport_confidence = float(teleport_confidence)
        self._state: PlayerPosition | None = None

    @property
    def current(self) -> PlayerPosition | None:
        return self._state

    def reset(self) -> None:
        self._state = None

    def update(
        self,
        x: float,
        y: float,
        angle: float,
        confidence: float,
        *,
        region: str = "teyvat",
        is_underground: bool = False,
        active_floor_id: int | None = None,
        active_floor_name: str | None = None,
    ) -> PlayerPosition | None:
        if not (
            math.isfinite(x)
            and math.isfinite(y)
            and math.isfinite(angle)
            and math.isfinite(confidence)
        ):
            return None

        conf = float(max(0.0, min(1.0, confidence)))
        if conf <= 0.0 or conf < self.confidence_threshold:
            return None

        cx, cy = clamp_world_coords(x, y)
        norm_angle = normalize_angle(angle)

        if self._state is None:
            pos = PlayerPosition(
                x=round(cx, 2),
                y=round(cy, 2),
                angle=normalize_angle(round(norm_angle, 2)),
                confidence=round(conf, 4),
                region=region,
                is_underground=is_underground,
                active_floor_id=active_floor_id,
                active_floor_name=active_floor_name,
            )
            self._state = pos
            return pos

        prev = self._state
        dist = math.hypot(cx - prev.x, cy - prev.y)
        if dist > self.teleport_distance and conf >= self.teleport_confidence:
            sx, sy, sangle = cx, cy, norm_angle
        else:
            sx = prev.x + self.alpha * (cx - prev.x)
            sy = prev.y + self.alpha * (cy - prev.y)
            delta = ((norm_angle - prev.angle + 540.0) % 360.0) - 180.0
            sangle = normalize_angle(prev.angle + self.alpha * delta)

        sx, sy = clamp_world_coords(sx, sy)
        pos = PlayerPosition(
            x=round(sx, 2),
            y=round(sy, 2),
            angle=normalize_angle(round(sangle, 2)),
            confidence=round(conf, 4),
            region=region,
            is_underground=is_underground,
            active_floor_id=active_floor_id,
            active_floor_name=active_floor_name,
        )
        self._state = pos
        return pos


def _find_genshin_client_rect() -> dict[str, int] | None:
    """Passively read Genshin Impact window client area via Win32 (no process/memory access)."""
    if sys.platform != "win32":
        return None
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, "Genshin Impact")
        if not hwnd or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return None

        class _RECT(ctypes.Structure):
            _fields_ = [
                ("left", ctypes.c_long),
                ("top", ctypes.c_long),
                ("right", ctypes.c_long),
                ("bottom", ctypes.c_long),
            ]

        class _POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        rect = _RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
            return None
        w = int(rect.right - rect.left)
        h = int(rect.bottom - rect.top)
        if w < 640 or h < 360:
            return None
        pt = _POINT(0, 0)
        if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
            return None
        return {"left": int(pt.x), "top": int(pt.y), "width": w, "height": h}
    except Exception:
        return None


class OverlayOverlap(Exception):
    """The current capture would contain the dashboard instead of minimap terrain."""


def _check_minimap_clear(region: dict[str, int], rect: overlay.Rect | None) -> None:
    if rect is None:
        return
    x, y = region["left"], region["top"]
    lft, top, right, bottom = _minimap_crop_box(region["width"], region["height"])
    if overlay.overlaps(rect, (x + lft, y + top, x + right, y + bottom)):
        raise OverlayOverlap


def capture_minimap_monitor_frame(
    monitor_index: int, overlay_rect: Callable[[], overlay.Rect | None] | None = None
) -> np.ndarray:
    """Capture Genshin client area (or Monitor 1 fallback) passively via mss."""
    try:
        dpi.ensure_thread()
        with mss.mss() as sct:
            monitors = sct.monitors
            if not monitors:
                raise MinimapCaptureError("No display monitors detected by mss.")
            region = _find_genshin_client_rect()
            if region is None:
                fallback_idx = 1 if len(monitors) > 1 else 0
                idx = monitor_index if 1 <= monitor_index < len(monitors) else fallback_idx
                mon = monitors[idx]
                if int(mon.get("width", 0)) <= 0 or int(mon.get("height", 0)) <= 0:
                    raise MinimapCaptureError("Selected display monitor has zero dimensions.")
                region = mon
            if overlay_rect:
                _check_minimap_clear(region, overlay_rect())
            shot = sct.grab(region)
            if overlay_rect:
                _check_minimap_clear(region, overlay_rect())
            bgra = np.array(shot, dtype=np.uint8)
    except (MinimapCaptureError, OverlayOverlap):
        raise
    except Exception as exc:
        raise MinimapCaptureError(f"Passive minimap capture failed: {exc}") from exc

    if bgra.size == 0:
        raise MinimapCaptureError("Captured empty minimap screen frame.")
    return cv2.cvtColor(bgra, cv2.COLOR_BGRA2BGR)


LOST_FIX_REJECTED_FRAMES = 3
SURFACE_UNDERGROUND_FALLBACK_CONF = 0.65
NEARBY_UNDERGROUND_MAX_CANDIDATES = 14


@dataclass(frozen=True)
class _RawCvMatch:
    """Stateless CV match result computed on worker thread without mutating service state."""

    x: float
    y: float
    angle: float
    confidence: float
    region: str
    is_underground: bool = False
    active_floor_id: int | None = None
    active_floor_name: str | None = None


def _map_arrow(frame: np.ndarray) -> tuple[float, float] | None:
    """Require a compact cyan player arrow near center. Reject panned views and ambiguity."""
    h, w = frame.shape[:2]
    r = round(h * 0.075)
    left, top = w // 2 - r, h // 2 - r
    hsv = cv2.cvtColor(frame[top : top + 2 * r, left : left + 2 * r], cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (82, 75, 190), (108, 255, 255))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in contours:
        x, y, width, height = cv2.boundingRect(contour)
        size = max(width, height)
        if not 0.012 * h <= size <= 0.055 * h or min(width, height) < size * 0.48:
            continue
        if not 0.23 <= cv2.contourArea(contour) / (width * height) <= 0.72:
            continue
        hull = cv2.convexHull(contour)
        if len(cv2.approxPolyDP(hull, 0.07 * cv2.arcLength(hull, True), True)) != 3:
            continue
        candidates.append((left + x + width / 2, top + y + height / 2))
    return candidates[0] if len(candidates) == 1 else None


def _register_map(
    view: np.ndarray, atlas: np.ndarray, marker: tuple[float, float]
) -> tuple[float, float, float] | None:
    """Estimate a north-up similarity transform and verify independent terrain patches."""
    h, w = view.shape
    ah, aw = atlas.shape
    scale = min(1.0, 3072 / max(aw, ah))
    reduced = cv2.resize(atlas, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    sift = cv2.SIFT_create(contrastThreshold=0.018)
    kp, desc = sift.detectAndCompute(view, None)
    if desc is None or len(desc) < 12:
        return None
    landmarks, features = sift.detectAndCompute(reduced, None)
    if features is None or len(features) < 12:
        return None
    matcher = cv2.FlannBasedMatcher(dict(algorithm=1, trees=4), dict(checks=64))
    pairs = [a for a, b in matcher.knnMatch(desc, features, k=2) if a.distance < 0.74 * b.distance]
    if len(pairs) < 12:
        return None
    src = np.float32([kp[m.queryIdx].pt for m in pairs])
    dst = np.float32([landmarks[m.trainIdx].pt for m in pairs])
    transform, inliers = cv2.estimateAffinePartial2D(src, dst, ransacReprojThreshold=2.5)
    if transform is None or not np.isfinite(transform).all():
        return None
    points = src[inliers.ravel() == 1]
    if (
        len(points) < max(12, len(src) * 0.45)
        or cv2.contourArea(cv2.convexHull(points)) < 0.08 * w * h
    ):
        return None
    transform /= scale
    zoom = transform[0, 0]
    if not 0.08 <= zoom <= 12 or abs(transform[0, 1]) > zoom * 0.025:
        return None
    x, y = transform @ (*marker, 1)
    if not (0 <= x < aw and 0 <= y < ah):
        return None
    aligned = cv2.warpAffine(
        atlas, transform, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
    )
    scores = []
    for source, target in zip(
        np.array_split(cv2.GaussianBlur(view, (5, 5), 0), 3),
        np.array_split(cv2.GaussianBlur(aligned, (5, 5), 0), 3),
        strict=True,
    ):
        for a, b in zip(np.array_split(source, 3, 1), np.array_split(target, 3, 1), strict=True):
            if min(a.std(), b.std()) >= 7:
                scores.append(float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0]))
    if len(scores) < 5 or not 0.78 <= (confidence := float(np.median(scores))) <= 1:
        return None
    return x / aw, y / ah, confidence


def match_full_map(
    frame: np.ndarray,
    ref: ReferenceMap,
    floor: UndergroundFloorOverlay | None = None,
    underground_dir: Path | None = None,
    locked: bool = False,
) -> _RawCvMatch | None:
    h, w = frame.shape[:2]
    if h < 360 or not 1.7 <= w / h <= 1.85:
        return None
    frame = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
    arrow = _map_arrow(frame)
    if arrow is None:
        return None
    left, top = round(0.22 * 1280), round(0.15 * 720)
    view = cv2.cvtColor(frame[top:-top, left:-left], cv2.COLOR_BGR2GRAY)
    marker = (arrow[0] - left, arrow[1] - top)
    if floor and underground_dir:
        gray = cv2.imread(
            str(underground_dir / "images" / f"{floor.floor_id}.png"), cv2.IMREAD_GRAYSCALE
        )
        if gray is not None and (match := _register_map(view, gray, marker)):
            u, v, confidence = match
            x0, y0, x1, y1 = floor.world_bounds
            return _RawCvMatch(
                x0 + u * (x1 - x0),
                y1 - v * (y1 - y0),
                0,
                confidence,
                ref.map_key,
                True,
                floor.floor_id,
                floor.name,
            )
    if locked:
        return None
    if match := _register_map(view, ref.atlas_gray, marker):
        u, v, confidence = match
        x, y = ref.atlas_px_to_world(u * ref.width, v * ref.height)
        return _RawCvMatch(x, y, 0, confidence, ref.map_key)
    return None


UNDERGROUND_COLD_BATCH_SIZE = 24


def _match_frame_pure(
    frame_bgr: np.ndarray,
    *,
    reference_map: ReferenceMap | None,
    active_map_key: SubMapKey,
    region_label: str,
    hdr_mode: HdrMode = "off",
    monitor_index: int = 1,
    locked_floor_id: int | None = None,
    prev_coords: tuple[float, float] | None,
    prev_floor_id: int | None = None,
    underground_dir: Path,
    confidence_threshold: float,
    underground_scan_offset: int = 0,
) -> _RawCvMatch | None:
    """Pure CV crop + surface/underground matching without mutating tracker or smoother state."""
    if reference_map is None:
        raise MinimapCaptureError(
            "Live minimap tracking requires a valid MAP_REFERENCE_PATH Teyvat map image."
        )

    minimap = hdr.compensate(crop_minimap_from_frame(frame_bgr), hdr_mode, monitor_index)
    minimap_gray = cv2.cvtColor(minimap, cv2.COLOR_BGR2GRAY)
    mask_256 = build_minimap_terrain_mask(MINIMAP_CROP_SIZE)
    _, stddev = cv2.meanStdDev(minimap_gray, mask=mask_256)
    gray_std = float(stddev[0][0])

    if active_map_key == "teyvat" and locked_floor_id is not None:
        floor = underground_floors_service.get_floor_by_id(
            locked_floor_id, underground_dir=underground_dir
        )
        if floor is None or gray_std < 4:
            return None
        result = match_minimap_against_underground_floors(
            minimap,
            [floor],
            underground_dir / "images",
            minimap_world_span=reference_map.minimap_world_span,
            min_confidence=max(0.64, confidence_threshold),
            max_candidates=1,
        )
        if result is None:
            return None
        fid, name, x, y, score = result
        return _RawCvMatch(
            x, y, estimate_player_angle(minimap), score, region_label, True, fid, name
        )

    # Fast path when already locked onto an underground floor: stay locked without a surface pass
    if (
        active_map_key == "teyvat"
        and prev_floor_id is not None
        and prev_coords is not None
        and gray_std >= 12.0
    ):
        active_candidates: list[UndergroundFloorOverlay] = []
        seen_active: set[int] = set()
        prev_fl = underground_floors_service.get_floor_by_id(
            prev_floor_id, underground_dir=underground_dir
        )
        if prev_fl is not None:
            seen_active.add(prev_fl.floor_id)
            active_candidates.append(prev_fl)
        for fl in underground_floors_service.find_nearby_floors(
            prev_coords[0],
            prev_coords[1],
            radius=120.0,
            underground_dir=underground_dir,
        ):
            if fl.floor_id not in seen_active:
                seen_active.add(fl.floor_id)
                active_candidates.append(fl)
        if active_candidates:
            active_match = match_minimap_against_underground_floors(
                minimap,
                active_candidates,
                underground_dir / "images",
                minimap_world_span=reference_map.minimap_world_span,
                min_confidence=max(0.72, confidence_threshold),
                max_candidates=4,
            )
            if active_match is not None:
                floor_id, floor_name, fwx, fwy, fconf = active_match
                angle = estimate_player_angle(minimap)
                return _RawCvMatch(
                    x=fwx,
                    y=fwy,
                    angle=angle,
                    confidence=fconf,
                    region=region_label,
                    is_underground=True,
                    active_floor_id=floor_id,
                    active_floor_name=floor_name,
                )

    surface_wx, surface_wy, surface_conf = match_minimap_to_world(
        minimap,
        reference_map,
        prev_world_pos=prev_coords,
    )

    if active_map_key == "teyvat" and surface_conf < SURFACE_UNDERGROUND_FALLBACK_CONF:
        cave_style, _ = detect_underground_minimap_style(minimap)
        if cave_style or gray_std >= 12.0:
            candidates: list[UndergroundFloorOverlay] = []
            max_floor_candidates = NEARBY_UNDERGROUND_MAX_CANDIDATES
            if prev_coords is not None:
                candidates = list(
                    underground_floors_service.find_nearby_floors(
                        prev_coords[0],
                        prev_coords[1],
                        radius=240.0,
                        underground_dir=underground_dir,
                    )
                )
            else:
                # Cold start / post-resync / post-fix-lost: bounded search across
                # nearby surface-hint floors first, then cached floors on disk.
                seen_ids: set[int] = set()
                if surface_conf > 0.15:
                    for fl in underground_floors_service.find_nearby_floors(
                        surface_wx,
                        surface_wy,
                        radius=400.0,
                        underground_dir=underground_dir,
                    ):
                        if fl.floor_id not in seen_ids:
                            seen_ids.add(fl.floor_id)
                            candidates.append(fl)
                images_dir = underground_dir / "images"
                floors_resp = underground_floors_service.list_floors(
                    underground_dir=underground_dir
                )
                for fl in floors_resp.floors:
                    if (
                        fl.floor_id not in seen_ids
                        and (images_dir / f"{fl.floor_id}.png").is_file()
                    ):
                        seen_ids.add(fl.floor_id)
                        candidates.append(fl)
                if candidates and underground_scan_offset > 0:
                    start_idx = underground_scan_offset % len(candidates)
                    candidates = candidates[start_idx:] + candidates[:start_idx]
                max_floor_candidates = UNDERGROUND_COLD_BATCH_SIZE

            if candidates:
                ug_min_conf = (
                    max(0.55, confidence_threshold)
                    if cave_style
                    else max(0.64, confidence_threshold, surface_conf + 0.08)
                )
                floor_match = match_minimap_against_underground_floors(
                    minimap,
                    candidates,
                    underground_dir / "images",
                    minimap_world_span=reference_map.minimap_world_span,
                    min_confidence=ug_min_conf,
                    max_candidates=max_floor_candidates,
                )
                if floor_match is not None:
                    floor_id, floor_name, fwx, fwy, fconf = floor_match
                    angle = estimate_player_angle(minimap)
                    return _RawCvMatch(
                        x=fwx,
                        y=fwy,
                        angle=angle,
                        confidence=fconf,
                        region=region_label,
                        is_underground=True,
                        active_floor_id=floor_id,
                        active_floor_name=floor_name,
                    )

            if cave_style:
                if surface_conf > 0.0 and surface_conf >= confidence_threshold:
                    angle = estimate_player_angle(minimap)
                    return _RawCvMatch(
                        x=surface_wx,
                        y=surface_wy,
                        angle=angle,
                        confidence=surface_conf,
                        region=region_label,
                        is_underground=True,
                        active_floor_id=None,
                        active_floor_name=None,
                    )
                return None

    if surface_conf <= 0.0 or surface_conf < confidence_threshold:
        return None
    angle = estimate_player_angle(minimap)
    return _RawCvMatch(
        x=surface_wx,
        y=surface_wy,
        angle=angle,
        confidence=surface_conf,
        region=region_label,
        is_underground=False,
        active_floor_id=None,
        active_floor_name=None,
    )


def _match_snapshot(
    *,
    frame: np.ndarray,
    locked_floor_id: int | None = None,
    hold_fix: _RawCvMatch | None = None,
    hdr_mode: HdrMode = "off",
    monitor_index: int,
    reference_map: ReferenceMap | None,
    active_map_key: SubMapKey,
    prev_coords: tuple[float, float] | None,
    prev_floor_id: int | None = None,
    underground_dir: Path,
    confidence_threshold: float,
    underground_scan_offset: int = 0,
) -> _RawCvMatch | None:
    if hold_fix:
        view = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
        if _map_arrow(hdr.compensate(view, hdr_mode, monitor_index)):
            return hold_fix
    return _match_frame_pure(
        frame,
        reference_map=reference_map,
        active_map_key=active_map_key,
        region_label=active_map_key,
        hdr_mode=hdr_mode,
        monitor_index=monitor_index,
        prev_coords=prev_coords,
        prev_floor_id=prev_floor_id,
        locked_floor_id=locked_floor_id,
        underground_dir=underground_dir,
        confidence_threshold=confidence_threshold,
        underground_scan_offset=underground_scan_offset,
    )


class MinimapTrackerService:
    """Manages passive minimap CV tracking, smoothing, mock patrol, and WS broadcasts."""

    def __init__(
        self,
        settings: Settings,
        ws_hub: WebSocketHub,
        reference_map: ReferenceMap | None = None,
        *,
        submaps_dir: Path | None = None,
        underground_dir: Path | None = None,
        overlay_rect: Callable[[], overlay.Rect | None] | None = None,
        ensure_teyvat_ready: Callable[[], bool] | None = None,
    ) -> None:
        self.settings = settings
        self.ws_hub = ws_hub
        self._ensure_teyvat_ready = ensure_teyvat_ready
        self._overlay_rect = overlay_rect
        self._paused = False
        self._submaps_dir = (
            submaps_dir if submaps_dir is not None else submaps_service.DEFAULT_SUBMAPS_DIR
        )
        self._underground_dir = (
            underground_dir
            if underground_dir is not None
            else underground_floors_service.DEFAULT_UNDERGROUND_DIR
        )

        self._active_map_key: SubMapKey = (
            reference_map.map_key if reference_map is not None else "teyvat"
        )
        self._reference_maps: dict[SubMapKey, ReferenceMap] = {}
        if reference_map is not None:
            self.reference_map: ReferenceMap | None = reference_map
            self._reference_maps[self._active_map_key] = reference_map
        else:
            loaded = ReferenceMap.from_settings(settings) if self._teyvat_ready() else None
            self.reference_map = loaded
            if loaded is not None:
                self._reference_maps["teyvat"] = loaded

        self.smoother = PositionSmoother(
            alpha=settings.MAP_SMOOTHING_ALPHA,
            confidence_threshold=settings.MAP_CONFIDENCE_THRESHOLD,
        )
        self._lock = asyncio.Lock()
        self._state_epoch: int = 0
        self._locked_floor_id: int | None = None
        self._sync_lock = asyncio.Lock()
        self._capture_lock = asyncio.Lock()
        self._capture_sequence = 0
        self._accepted_sequence = 0
        self._full_map_fix: _RawCvMatch | None = None
        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._region: str = self._active_map_key
        self._is_underground: bool = False
        self._active_floor_id: int | None = None
        self._active_floor_name: str | None = None
        self._last_position: PlayerPosition | None = None
        self._fix_lost = False
        self._consecutive_rejected = 0
        self._underground_scan_offset = 0
        self._last_error: str | None = None
        self._started_at: datetime | None = None
        self._mock_phase = 0.0

    @property
    def mode(self) -> TrackerMode:
        return "mock" if self.settings.MOCK_MODE else "live"

    def update_capture_settings(self, settings: Settings) -> None:
        if (self.settings.MONITOR_INDEX, self.settings.HDR_MODE) != (
            settings.MONITOR_INDEX,
            settings.HDR_MODE,
        ):
            self._state_epoch += 1
            self._full_map_fix = None
            self.settings = self.settings.model_copy(
                update={"MONITOR_INDEX": settings.MONITOR_INDEX, "HDR_MODE": settings.HDR_MODE}
            )

    def _teyvat_ready(self) -> bool:
        return self._ensure_teyvat_ready is None or self._ensure_teyvat_ready()

    def _get_or_load_reference_map(self, map_key: SubMapKey) -> ReferenceMap | None:
        cached = self._reference_maps.get(map_key)
        if cached is not None:
            return cached
        if map_key == "teyvat" and not self._teyvat_ready():
            return None
        loaded = ReferenceMap.from_submap(
            self.settings,
            map_key,
            submaps_dir=self._submaps_dir,
        )
        if loaded is not None:
            self._reference_maps[map_key] = loaded
        return loaded

    def status(self) -> TrackerStatusResponse:
        return TrackerStatusResponse(
            running=self._running,
            paused_reason="Paused — overlay overlaps minimap" if self._paused else None,
            locked_floor_id=self._locked_floor_id,
            mode=self.mode,
            hz=float(self.settings.MAP_TRACKER_HZ),
            confidence_threshold=float(self.settings.MAP_CONFIDENCE_THRESHOLD),
            monitor_index=int(self.settings.MONITOR_INDEX),
            active_map_key=self._active_map_key,
            is_underground=self._is_underground,
            active_floor_id=self._active_floor_id,
            active_floor_name=self._active_floor_name,
            last_position=self._last_position,
            fix_lost=self._fix_lost,
            last_error=self._last_error,
            started_at=self._started_at,
        )

    def _current_prev_coords(self) -> tuple[float, float] | None:
        if self._last_position is not None and not self._last_position.stale:
            return (self._last_position.x, self._last_position.y)
        if self.smoother.current is not None and not self._fix_lost:
            return (self.smoother.current.x, self.smoother.current.y)
        return None

    def _current_prev_floor_id(self) -> int | None:
        if self._last_position is not None and not self._last_position.stale:
            return self._last_position.active_floor_id
        if self.smoother.current is not None and not self._fix_lost:
            return self.smoother.current.active_floor_id
        return None

    def _apply_raw_match_locked(self, raw_match: _RawCvMatch | None) -> PlayerPosition | None:
        if raw_match is None:
            self._underground_scan_offset += UNDERGROUND_COLD_BATCH_SIZE
            return None
        self._underground_scan_offset = 0
        return self.smoother.update(
            raw_match.x,
            raw_match.y,
            raw_match.angle,
            raw_match.confidence,
            region=raw_match.region,
            is_underground=raw_match.is_underground,
            active_floor_id=raw_match.active_floor_id,
            active_floor_name=raw_match.active_floor_name,
        )

    def process_frame(
        self,
        frame_bgr: np.ndarray,
        *,
        region: str | None = None,
    ) -> PlayerPosition | None:
        """Synchronously crop, match, estimate heading, and smooth a single frame."""
        raw_match = _match_frame_pure(
            frame_bgr,
            reference_map=self.reference_map,
            active_map_key=self._active_map_key,
            region_label=region or self._active_map_key,
            hdr_mode=self.settings.HDR_MODE,
            monitor_index=self.settings.MONITOR_INDEX,
            prev_coords=self._current_prev_coords(),
            prev_floor_id=self._current_prev_floor_id(),
            locked_floor_id=self._locked_floor_id,
            underground_dir=self._underground_dir,
            confidence_threshold=self.smoother.confidence_threshold,
            underground_scan_offset=self._underground_scan_offset,
        )
        return self._apply_raw_match_locked(raw_match)

    def _next_mock_position(self) -> PlayerPosition | None:
        if self._locked_floor_id is not None:
            floor = self._cached_floor(self._locked_floor_id)
            if floor is None:
                return None
            x0, y0, x1, y1 = floor.world_bounds
            return self._apply_raw_match_locked(
                _RawCvMatch(
                    (x0 + x1) / 2, (y0 + y1) / 2, 0, 1, "teyvat", True, floor.floor_id, floor.name
                )
            )
        waypoints = _SUBMAP_MOCK_WAYPOINTS.get(self._active_map_key, _MOCK_WAYPOINTS)
        n = len(waypoints)
        total_segments = float(n)
        pos_f = self._mock_phase % total_segments
        idx0 = int(pos_f) % n
        idx1 = (idx0 + 1) % n
        t = pos_f - math.floor(pos_f)

        x0, y0 = waypoints[idx0]
        x1, y1 = waypoints[idx1]
        raw_x = x0 + (x1 - x0) * t
        raw_y = y0 + (y1 - y0) * t
        raw_angle = normalize_angle(math.degrees(math.atan2(x1 - x0, y1 - y0)))
        conf = 0.92 + 0.04 * math.sin(self._mock_phase * 1.7)
        self._mock_phase = (self._mock_phase + 0.06) % total_segments

        return self.smoother.update(
            raw_x,
            raw_y,
            raw_angle,
            conf,
            region=self._active_map_key,
            is_underground=False,
            active_floor_id=None,
            active_floor_name=None,
        )

    def _capture_and_process_live_sync(self) -> PlayerPosition | None:
        frame = capture_minimap_monitor_frame(self.settings.MONITOR_INDEX, self._overlay_rect)
        return self.process_frame(frame, region=self._active_map_key)

    async def _handle_tick_result(self, pos: PlayerPosition | None) -> None:
        async with self._lock:
            await self._handle_tick_result_locked(pos)

    async def _handle_tick_result_locked(self, pos: PlayerPosition | None) -> None:
        if not self._running:
            return
        if pos is not None:
            was_lost = self._fix_lost
            underground_changed = (
                self._is_underground != pos.is_underground
                or self._active_floor_id != pos.active_floor_id
                or self._active_floor_name != pos.active_floor_name
            )
            self._consecutive_rejected = 0
            self._fix_lost = False
            self._is_underground = pos.is_underground
            self._active_floor_id = pos.active_floor_id
            self._active_floor_name = pos.active_floor_name
            fresh_pos = pos.model_copy(update={"stale": False})
            self._last_position = fresh_pos
            await self.ws_hub.broadcast_player_position(fresh_pos)
            if was_lost or underground_changed:
                await self.ws_hub.broadcast_tracker_status(self.status())
            return

        self._consecutive_rejected += 1
        if self._consecutive_rejected >= LOST_FIX_REJECTED_FRAMES and not self._fix_lost:
            self._fix_lost = True
            self._is_underground = False
            self._active_floor_id = None
            self._active_floor_name = None
            if self._last_position is not None:
                stale_pos = self._last_position.model_copy(
                    update={
                        "stale": True,
                        "confidence": 0.0,
                        "is_underground": False,
                        "active_floor_id": None,
                        "active_floor_name": None,
                    }
                )
                self._last_position = stale_pos
                await self.ws_hub.broadcast_player_position(stale_pos)
            await self.ws_hub.broadcast_tracker_status(self.status())

    def _missing_ref_error_message(self, map_key: SubMapKey) -> str:
        if map_key == "teyvat":
            ref_path = self.settings.MAP_REFERENCE_PATH.strip()
            return (
                f"Configured MAP_REFERENCE_PATH is missing or unreadable: {ref_path}"
                if ref_path
                else "Live minimap tracking requires a valid MAP_REFERENCE_PATH Teyvat map image."
            )
        return (
            f"Sub-map '{map_key}' reference image is missing or unreadable. "
            "Run backend/scripts/fetch_submaps.py first."
        )

    def _cached_floor(self, floor_id: int | None) -> UndergroundFloorOverlay | None:
        if floor_id is None:
            return None
        floor = underground_floors_service.get_floor_by_id(
            floor_id, underground_dir=self._underground_dir
        )
        return floor if floor and floor.has_local_image else None

    async def set_floor_lock(self, floor_id: int | None) -> TrackerStatusResponse:
        async with self._lock:
            if floor_id is not None:
                if self._active_map_key != "teyvat":
                    raise ValueError("Floor locking is available only in Teyvat.")
                if self._cached_floor(floor_id) is None:
                    raise ValueError("Unknown floor or missing local floor image.")
            self._state_epoch += 1
            self._locked_floor_id = floor_id
            self._reset_tracking_state()
            snapshot = self.status()
            await self.ws_hub.broadcast_tracker_status(snapshot)
            return snapshot

    async def _capture(
        self, monitor: int, overlay_rect: Callable[[], overlay.Rect | None] | None = None
    ) -> tuple[int, np.ndarray]:
        # Serialize just the grabs so worker scheduling cannot invert capture order.
        async with self._capture_lock:
            self._capture_sequence += 1
            grab = capture_minimap_monitor_frame
            frame = await (
                asyncio.to_thread(grab, monitor, overlay_rect)
                if overlay_rect else asyncio.to_thread(grab, monitor)
            )
            return self._capture_sequence, frame

    async def quick_sync(self) -> TrackerStatusResponse:
        if self._sync_lock.locked():
            raise ValueError("Map sync is already in progress.")
        async with self._sync_lock:
            async with self._lock:
                ref = self.reference_map
                if not self._running or self.settings.MOCK_MODE or ref is None:
                    raise ValueError("Start live tracking before syncing the full map.")
                epoch = self._state_epoch
                locked = self._locked_floor_id
                floor = self._cached_floor(locked if locked is not None else self._active_floor_id)
                if locked is not None and floor is None:
                    raise ValueError("The locked floor is no longer available.")
                monitor = self.settings.MONITOR_INDEX
                mode = self.settings.HDR_MODE

            sequence, frame = await self._capture(monitor)
            frame = await asyncio.to_thread(hdr.compensate, frame, mode, monitor)
            try:
                match = await asyncio.to_thread(
                    match_full_map, frame, ref, floor, self._underground_dir, locked is not None
                )
            except cv2.error as exc:
                raise MinimapCaptureError("Unable to read full map.") from exc
            async with self._lock:
                if epoch != self._state_epoch or not self._running:
                    raise ValueError("Tracker changed during sync. Try again.")
                if sequence < self._accepted_sequence:
                    raise ValueError("Stale sync. A newer live position was already accepted.")
                if match is None or not (
                    max(0.78, self.smoother.confidence_threshold) <= match.confidence <= 1
                    and math.isfinite(match.angle)
                    and WORLD_MIN <= match.x <= WORLD_MAX
                    and WORLD_MIN <= match.y <= WORLD_MAX
                    and (locked is None or match.active_floor_id == locked)
                ):
                    raise ValueError("Open M, center your player arrow and try again.")
                self._accepted_sequence = sequence
                self.smoother.reset()
                self._full_map_fix = match
                await self._handle_tick_result_locked(self._apply_raw_match_locked(match))
                return self.status()

    def _reset_tracking_state(self) -> None:
        self._full_map_fix = None
        if self._active_map_key != "teyvat":
            self._locked_floor_id = None
        self.smoother.reset()
        self._last_position = None
        self._fix_lost = False
        self._consecutive_rejected = 0
        self._is_underground = False
        self._active_floor_id = None
        self._active_floor_name = None
        self._last_error = None

    async def start(self, region: str = "teyvat") -> TrackerStatusResponse:
        canonical = submaps_service.validate_submap_key(region)
        async with self._lock:
            if self._running:
                if self._active_map_key == canonical:
                    return self.status()
                target_ref = self._get_or_load_reference_map(canonical)
                if not self.settings.MOCK_MODE and target_ref is None:
                    raise MinimapCaptureError(self._missing_ref_error_message(canonical))
                self._state_epoch += 1
                self._active_map_key = canonical
                self._region = canonical
                self.reference_map = target_ref
                self._mock_phase = 0.0
                self._reset_tracking_state()
                snapshot = self.status()
                await self.ws_hub.broadcast_tracker_status(snapshot)
                return snapshot

            self._state_epoch += 1
            self._full_map_fix = None
            self._last_error = None
            self._fix_lost = False
            self._consecutive_rejected = 0
            self._is_underground = False
            self._active_floor_id = None
            self._active_floor_name = None
            self._last_position = None
            self.smoother.reset()

            target_ref = self._get_or_load_reference_map(canonical)
            if not self.settings.MOCK_MODE:
                if target_ref is None:
                    msg = self._missing_ref_error_message(canonical)
                    self._running = False
                    self._last_error = msg
                    self._started_at = None
                    raise MinimapCaptureError(msg)

                try:
                    await asyncio.to_thread(
                        capture_minimap_monitor_frame,
                        self.settings.MONITOR_INDEX,
                    )
                except MinimapCaptureError as exc:
                    self._running = False
                    self._last_error = str(exc)
                    self._started_at = None
                    raise

            self._active_map_key = canonical
            if canonical != "teyvat":
                self._locked_floor_id = None
            self._region = canonical
            self.reference_map = target_ref
            self._mock_phase = 0.0
            self._running = True
            self._started_at = datetime.now(UTC)
            self._task = asyncio.create_task(self._run_loop())
            snapshot = self.status()
            await self.ws_hub.broadcast_tracker_status(snapshot)
            return snapshot

    async def switch_map(self, map_key: str) -> TrackerStatusResponse:
        """Switch the active ReferenceMap & reset smoother/underground state cleanly."""
        canonical = submaps_service.validate_submap_key(map_key)
        async with self._lock:
            target_ref = self._get_or_load_reference_map(canonical)
            if not self.settings.MOCK_MODE and target_ref is None and self._running:
                raise MinimapCaptureError(self._missing_ref_error_message(canonical))

            self._state_epoch += 1
            self._active_map_key = canonical
            self._region = canonical
            self.reference_map = target_ref
            self._mock_phase = 0.0
            self._underground_scan_offset = 0
            self._reset_tracking_state()
            snapshot = self.status()
            await self.ws_hub.broadcast_tracker_status(snapshot)
            return snapshot

    async def stop(self) -> TrackerStatusResponse:
        async with self._lock:
            self._state_epoch += 1
            self._locked_floor_id = None
            self._paused = False
            task = self._task
            self._running = False
            self._task = None
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            snapshot = self.status()
            await self.ws_hub.broadcast_tracker_status(snapshot)
            return snapshot

    async def resync(self) -> TrackerStatusResponse:
        """Reset smoother & last position so the next tick runs a fresh global + city lock."""
        async with self._lock:
            self._state_epoch += 1
            self._underground_scan_offset = 0
            self._reset_tracking_state()
            snapshot = self.status()
            await self.ws_hub.broadcast_tracker_status(snapshot)
            return snapshot

    async def reload_reference_maps(self) -> None:
        """Drop cached reference atlases/underground floors and reload the active map."""
        active_key = self._active_map_key
        if active_key == "teyvat" and not await asyncio.to_thread(self._teyvat_ready):
            reloaded = None
        else:
            reloaded = await asyncio.to_thread(
                ReferenceMap.from_submap,
                self.settings,
                active_key,
                submaps_dir=self._submaps_dir,
            )
        async with self._lock:
            self._reference_maps.clear()
            _UNDERGROUND_FLOOR_CACHE.clear()
            if self._active_map_key != active_key:
                reloaded = self._get_or_load_reference_map(self._active_map_key)
            elif reloaded is not None:
                self._reference_maps[active_key] = reloaded
            self.reference_map = reloaded
            self._full_map_fix = None
            if self._locked_floor_id is not None and not self._cached_floor(self._locked_floor_id):
                self._locked_floor_id = None
                self._reset_tracking_state()
                await self.ws_hub.broadcast_tracker_status(self.status())
            self._state_epoch += 1
            self._underground_scan_offset = 0

    async def _run_loop(self) -> None:
        interval = 1.0 / max(1.0, float(self.settings.MAP_TRACKER_HZ))
        try:
            while self._running:
                tick_start = time.perf_counter()
                if self.settings.MOCK_MODE:
                    async with self._lock:
                        if not self._running:
                            break
                        pos = self._next_mock_position()
                        await self._handle_tick_result_locked(pos)
                else:
                    async with self._lock:
                        if not self._running:
                            break
                        snap_epoch = self._state_epoch
                        snap_locked = self._locked_floor_id
                        snap_map_key = self._active_map_key
                        snap_ref = self.reference_map
                        snap_prev_coords = self._current_prev_coords()
                        snap_prev_floor_id = self._current_prev_floor_id()
                        snap_underground_dir = self._underground_dir
                        snap_conf_threshold = self.smoother.confidence_threshold
                        snap_monitor_index = self.settings.MONITOR_INDEX
                        snap_scan_offset = self._underground_scan_offset
                        snap_hold = self._full_map_fix
                        snap_hdr = self.settings.HDR_MODE

                    paused = False
                    sequence = None
                    try:
                        sequence, frame = await self._capture(
                            snap_monitor_index, self._overlay_rect
                        )
                        raw_match = await asyncio.to_thread(
                            _match_snapshot,
                            frame=frame,
                            monitor_index=snap_monitor_index,
                            hdr_mode=snap_hdr,
                            reference_map=snap_ref,
                            active_map_key=snap_map_key,
                            prev_coords=snap_prev_coords,
                            prev_floor_id=snap_prev_floor_id,
                            locked_floor_id=snap_locked,
                            hold_fix=snap_hold,
                            underground_dir=snap_underground_dir,
                            confidence_threshold=snap_conf_threshold,
                            underground_scan_offset=snap_scan_offset,
                        )
                    except OverlayOverlap:
                        paused = True
                        raw_match = None
                    except MinimapCaptureError as exc:
                        logger.warning("Minimap tracker stopped due to capture error: %s", exc)
                        async with self._lock:
                            if not self._running or self._state_epoch != snap_epoch:
                                continue
                            self._state_epoch += 1
                            self._locked_floor_id = None
                            self._paused = False
                            self._running = False
                            self._last_error = str(exc)
                            self._task = None
                            snapshot = self.status()
                            await self.ws_hub.broadcast_tracker_status(snapshot)
                        break
                    except Exception as exc:
                        logger.warning(
                            "Unexpected minimap CV error: %s: %s",
                            type(exc).__name__,
                            exc,
                        )
                        raw_match = None

                    async with self._lock:
                        if not self._running or self._state_epoch != snap_epoch:
                            continue
                        if sequence is not None and sequence < self._accepted_sequence:
                            continue
                        if paused != self._paused:
                            self._paused = paused
                            await self.ws_hub.broadcast_tracker_status(self.status())
                        if not paused:
                            held = raw_match is not None and raw_match is snap_hold
                            if held and snap_hold is not self._full_map_fix:
                                continue
                            pos = self._apply_raw_match_locked(raw_match)
                            if not held and (pos is not None or self._full_map_fix is snap_hold):
                                self._full_map_fix = None
                            if pos is not None and not held and sequence is not None:
                                self._accepted_sequence = sequence
                            await self._handle_tick_result_locked(pos)

                elapsed = time.perf_counter() - tick_start
                sleep_for = max(0.005, interval - elapsed)
                await asyncio.sleep(sleep_for)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "Minimap tracker loop terminated unexpectedly: %s: %s",
                type(exc).__name__,
                exc,
            )
            async with self._lock:
                self._state_epoch += 1
                self._running = False
                self._locked_floor_id = None
                self._paused = False
                self._last_error = f"Minimap tracker stopped unexpectedly: {exc}"
                self._task = None
                snapshot = self.status()
                await self.ws_hub.broadcast_tracker_status(snapshot)
