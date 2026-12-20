from __future__ import annotations

import base64
import binascii
import difflib
import io
import json
import re
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Any

import aiosqlite
import cv2
import mss
import numpy as np
from PIL import Image, UnidentifiedImageError

from app.config import BACKEND_DIR, DATA_DIR, Settings
from app.schemas.artifacts import (
    ArtifactHistoryResponse,
    ArtifactScanRequest,
    ArtifactScanResponse,
    ArtifactSlot,
    ArtifactSourceMode,
    ArtifactSubstat,
    CharacterBuildMatch,
    GoodExportResponse,
    RollTier,
)
from app.services import dpi, hdr
from app.services.good_export import (
    ARTIFACT_SET_KEY_MAP,
    SLOT_LABELS,
    STAT_KEY_TO_MAIN_LABEL,
    STAT_KEY_TO_SUBSTAT_LABEL,
    build_good_export,
    canonicalize_set_name,
    is_percent_stat,
    to_good_set_key,
)

MAX_IMAGE_BYTES = 12 * 1024 * 1024  # 12 MB
MAX_BASE64_CHARS = 17_000_000
MAX_IMAGE_DIMENSION = 8192

# Guard Pillow against decompression bombs while permitting up to 8192x8192
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_DIMENSION * MAX_IMAGE_DIMENSION

MAX_5STAR_ROLL: dict[str, float] = {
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

AVG_5STAR_ROLL: dict[str, float] = {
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

ALL_SUBSTAT_KEYS: tuple[str, ...] = (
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
)

MAX_CV_PER_ROLL = 7.78
AVG_CV_PER_ROLL = 6.61

_SLOT_PHRASES: dict[str, ArtifactSlot] = {
    "flower of life": "flower",
    "plume of death": "plume",
    "sands of eon": "sands",
    "goblet of eonothem": "goblet",
    "circlet of logos": "circlet",
}

_ELEMENTAL_DMG_STATS: tuple[tuple[str, str], ...] = (
    ("pyro dmg bonus", "pyro_dmg_"),
    ("hydro dmg bonus", "hydro_dmg_"),
    ("electro dmg bonus", "electro_dmg_"),
    ("cryo dmg bonus", "cryo_dmg_"),
    ("dendro dmg bonus", "dendro_dmg_"),
    ("anemo dmg bonus", "anemo_dmg_"),
    ("geo dmg bonus", "geo_dmg_"),
    ("physical dmg bonus", "physical_dmg_"),
    ("healing bonus", "heal_"),
)

_SHARED_MAIN_STATS = {"hp_", "atk_", "def_", "eleMas"}
_MAIN_STATS_BY_SLOT = {
    "flower": {"hp"},
    "plume": {"atk"},
    "sands": _SHARED_MAIN_STATS | {"enerRech_"},
    "goblet": _SHARED_MAIN_STATS | {k for k in STAT_KEY_TO_MAIN_LABEL if k.endswith("_dmg_")},
    "circlet": _SHARED_MAIN_STATS | {"critRate_", "critDMG_", "heal_"},
}

_SET_SECTION_RE = re.compile(r"(?i)^(?:2|4)\s*[- ]?\s*(?:piece|pc)(?:\b|(?=set\b))")
_LEVEL_ONLY_RE = re.compile(r"(?i)^(?:lv\.?|level)?\s*\+\s*([0-9]{1,2})\s*$")
_DATA_URL_PREFIX_RE = re.compile(r"^data:image/[a-zA-Z0-9.+-]+;base64,", re.IGNORECASE)


class ArtifactValidationError(ValueError):
    """Raised on invalid image payloads, unknown fixtures, or unreadable OCR."""


class ArtifactCaptureError(RuntimeError):
    """Raised when passive screen capture is unavailable on the host."""


@dataclass(frozen=True)
class ParsedArtifactData:
    set_name: str
    slot: ArtifactSlot
    rarity: int
    level: int
    main_stat_key: str
    main_stat_value: float
    substats: list[tuple[str, float]]
    raw_ocr_text: str


@dataclass(frozen=True)
class PreparedScanInput:
    source_mode: ArtifactSourceMode
    frame_bgr: np.ndarray | None = None
    parsed: ParsedArtifactData | None = None


_ocr_lock = threading.Lock()
_ocr_engine: Any = None
_ocr_warmed: bool = False


_REC_WIDTH_BUCKETS: tuple[int, ...] = (256, 512, 896)


def _attach_bucketed_rec_resize(engine: Any) -> None:
    """Snap text_rec input widths to fixed buckets so ONNX mem_pattern hits cache on scan #1."""
    text_rec = getattr(engine, "text_rec", None)
    orig_resize = getattr(text_rec, "resize_norm_img", None)
    if text_rec is None or orig_resize is None:
        return

    def _bucketed_resize(img: np.ndarray, max_wh_ratio: float) -> np.ndarray:
        raw_w = int(48 * max_wh_ratio)
        bucket_w = _REC_WIDTH_BUCKETS[-1]
        for candidate in _REC_WIDTH_BUCKETS:
            if raw_w <= candidate:
                bucket_w = candidate
                break
        return orig_resize(img, bucket_w / 48.0)

    text_rec.resize_norm_img = _bucketed_resize


def _get_ocr_engine() -> Any:
    global _ocr_engine
    if _ocr_engine is not None:
        return _ocr_engine
    with _ocr_lock:
        if _ocr_engine is None:
            from rapidocr_onnxruntime import RapidOCR

            engine = RapidOCR(
                use_cls=False,
                intra_op_num_threads=4,
                inter_op_num_threads=1,
                rec_batch_num=1,
            )
            _attach_bucketed_rec_resize(engine)
            _ocr_engine = engine
    return _ocr_engine


def warm_ocr_engine() -> None:
    """Pre-initialize RapidOCR and warm det + all fixed rec buckets before readiness."""
    global _ocr_warmed
    if _ocr_warmed:
        return
    engine = _get_ocr_engine()
    with _ocr_lock:
        if _ocr_warmed:
            return
        # Warm det on normalized (1024, 794) card geometry and warm all 3 fixed rec buckets
        det_canvas = np.full((1024, 794, 3), (34, 28, 24), dtype=np.uint8)
        engine(det_canvas)
        engine(det_canvas)

        text_rec = getattr(engine, "text_rec", None)
        if text_rec is not None:
            rec_samples = [
                np.full((48, max(32, bw - 32), 3), 200, dtype=np.uint8)
                for bw in _REC_WIDTH_BUCKETS
            ]
            text_rec(rec_samples)
            text_rec(rec_samples)
        _ocr_warmed = True


def _normalize_number_str(raw_val: str) -> tuple[float, bool, bool] | None:
    """Two-step comma normalization: strip thousands separators before decimal commas."""
    compact = re.sub(r"\s+", "", raw_val)
    if not compact:
        return None
    has_percent = "%" in compact
    no_pct = compact.replace("%", "").lstrip("+")
    if not no_pct:
        return None
    # Step 1: strip thousands commas (,XXX)
    step1 = re.sub(r",(?=\d{3}(?:\D|$))", "", no_pct)
    # Step 2: convert remaining 1-2 digit locale/OCR decimal commas to dot
    step2 = re.sub(r",(?=\d{1,2}(?:\D|$))", ".", step1)
    # Remove any stray commas left over
    step2 = step2.replace(",", "")
    if not re.fullmatch(r"\d+(?:\.\d+)?", step2):
        return None
    has_decimal = "." in step2
    return float(step2), has_percent, has_decimal


def _disambiguate_base_stat(
    base: str,
    *,
    is_main_stat: bool,
    slot: ArtifactSlot | None,
    has_percent: bool,
    has_decimal: bool,
) -> str:
    if is_main_stat:
        if slot == "flower" and base == "hp":
            return "hp"
        if slot == "plume" and base == "atk":
            return "atk"
        if slot in ("sands", "goblet", "circlet"):
            return f"{base}_"
        return f"{base}_" if (has_percent or has_decimal) else base
    # Substat rule: % sign or decimal point -> percentage stat; integer without % -> flat stat
    return f"{base}_" if (has_percent or has_decimal) else base


def _match_stat_name(
    text_part: str,
    *,
    is_main_stat: bool,
    slot: ArtifactSlot | None,
    has_percent: bool,
    has_decimal: bool,
) -> str | None:
    cleaned = re.sub(r"^(?:[\s·•\-*]+|[oO]\s+)", "", text_part).strip().lower()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return None

    # 1. Exact substring match across all Elemental/Physical DMG & Healing Bonus phrases
    for phrase, key in _ELEMENTAL_DMG_STATS:
        if phrase in cleaned:
            return key

    # 2. Best fuzzy match only if no exact substring matched
    best_elem_key: str | None = None
    best_elem_ratio = 0.0
    for phrase, key in _ELEMENTAL_DMG_STATS:
        ratio = difflib.SequenceMatcher(None, cleaned, phrase).ratio()
        if ratio > best_elem_ratio:
            best_elem_ratio = ratio
            best_elem_key = key
    if best_elem_ratio >= 0.8 and best_elem_key is not None:
        return best_elem_key

    if "crit rate" in cleaned or "critrate" in cleaned or "crit_rate" in cleaned:
        return "critRate_"
    if "crit dmg" in cleaned or "critdmg" in cleaned or "crit damage" in cleaned:
        return "critDMG_"
    if "energy recharge" in cleaned or "enerrech" in cleaned:
        return "enerRech_"
    if "elemental mastery" in cleaned or "elemas" in cleaned:
        return "eleMas"

    # Fuzzy check for common OCR typos on multi-word stats
    multi_candidates = {
        "crit rate": "critRate_",
        "crit dmg": "critDMG_",
        "energy recharge": "enerRech_",
        "elemental mastery": "eleMas",
        "healing bonus": "heal_",
    }
    best_key: str | None = None
    best_ratio = 0.0
    for phrase, key in multi_candidates.items():
        ratio = difflib.SequenceMatcher(None, cleaned, phrase).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best_key = key
    if best_ratio >= 0.78 and best_key is not None:
        return best_key

    # Exact/compact base stats
    stripped_alpha = re.sub(r"[^a-z]", "", cleaned)
    if stripped_alpha in ("hp", "maxhp"):
        return _disambiguate_base_stat(
            "hp",
            is_main_stat=is_main_stat,
            slot=slot,
            has_percent=has_percent,
            has_decimal=has_decimal,
        )
    if stripped_alpha == "atk":
        return _disambiguate_base_stat(
            "atk",
            is_main_stat=is_main_stat,
            slot=slot,
            has_percent=has_percent,
            has_decimal=has_decimal,
        )
    if stripped_alpha == "def":
        return _disambiguate_base_stat(
            "def",
            is_main_stat=is_main_stat,
            slot=slot,
            has_percent=has_percent,
            has_decimal=has_decimal,
        )
    return None


def _detect_slot(lines: list[str]) -> ArtifactSlot | None:
    for line in lines:
        low = re.sub(r"\s+", " ", line.strip().lower())
        for phrase, slot in _SLOT_PHRASES.items():
            if phrase in low:
                return slot
        # Fuzzy match for minor OCR typos (e.g. 0 vs O, 1 vs l)
        normalized = low.replace("0", "o").replace("1", "l")
        for phrase, slot in _SLOT_PHRASES.items():
            if phrase in normalized:
                return slot
            if difflib.SequenceMatcher(None, normalized, phrase).ratio() >= 0.74:
                return slot
    return None


def _detect_set_name(lines: list[str], set_section_idx: int | None) -> str:
    known_names = list(ARTIFACT_SET_KEY_MAP.keys())
    known_lower = {name.lower(): name for name in known_names}

    # Prioritize lines around/before "2-Piece Set:" and after substats
    search_pool = lines[: set_section_idx + 1] if set_section_idx is not None else lines

    blocks: list[list[str]] = []
    current_block: list[str] = []
    for raw_line in search_pool:
        stripped = raw_line.strip()
        cleaned = re.sub(r"[^A-Za-z0-9'’\- ]", " ", raw_line).strip()
        cleaned = re.sub(r"\s+", " ", cleaned)
        if not cleaned:
            continue
        if _SET_SECTION_RE.match(stripped) or _SET_SECTION_RE.match(cleaned):
            if current_block:
                blocks.append(current_block)
                current_block = []
            continue
        current_block.append(cleaned)
    if current_block:
        blocks.append(current_block)

    single_candidates = [line for block in blocks for line in block if len(line) >= 4]
    pair_candidates = [
        joined
        for block in blocks
        for i in range(len(block) - 1)
        if len(joined := f"{block[i]} {block[i + 1]}") >= 4
    ]

    # 1. All single-line exact/alias matches first (preserves single-line fixture precedence)
    for candidate in single_candidates:
        exact = canonicalize_set_name(candidate)
        if exact is not None:
            return exact

    # 2. All adjacent 2-line joined exact/alias matches within contiguous blocks second
    for candidate in pair_candidates:
        exact = canonicalize_set_name(candidate)
        if exact is not None:
            return exact

    # 3. Fuzzy match across single-line and adjacent 2-line candidates third
    best_name: str | None = None
    best_score = 0.0
    for candidate in (*single_candidates, *pair_candidates):
        low = candidate.lower()
        for k_low, k_orig in known_lower.items():
            ratio = difflib.SequenceMatcher(None, low, k_low).ratio()
            if ratio > best_score:
                best_score = ratio
                best_name = k_orig

    if best_score >= 0.72 and best_name is not None:
        return best_name

    return "Unknown Set"


def _extract_stat_and_value_from_line(
    line: str,
    *,
    is_main_stat: bool,
    slot: ArtifactSlot | None,
) -> tuple[str, float] | None:
    # Match trailing value token such as "+10.5%", "51.8%", "+1,046", "4,780", "46 . 6 %"
    match = re.search(
        r"([+]?\s*\d[\d\s,.]*\s*%?)\s*$",
        line.strip(),
    )
    if not match:
        return None
    raw_val = match.group(1)
    name_part = line[: match.start()].strip()
    if not name_part:
        return None

    parsed_num = _normalize_number_str(raw_val)
    if parsed_num is None:
        return None
    value, has_percent, has_decimal = parsed_num

    stat_key = _match_stat_name(
        name_part,
        is_main_stat=is_main_stat,
        slot=slot,
        has_percent=has_percent,
        has_decimal=has_decimal,
    )
    if stat_key is None:
        return None
    return stat_key, value


def parse_artifact_lines(
    lines: list[str],
    raw_ocr_text: str = "",
    *,
    detected_rarity: int | None = None,
) -> ParsedArtifactData:
    cleaned_lines = [re.sub(r"\s+", " ", ln).strip() for ln in lines if ln and ln.strip()]
    if not cleaned_lines:
        raise ArtifactValidationError("OCR did not detect any readable text on the image.")

    set_section_idx: int | None = None
    for idx, line in enumerate(cleaned_lines):
        if _SET_SECTION_RE.match(line):
            set_section_idx = idx
            break

    header_and_stats_lines = (
        cleaned_lines[:set_section_idx] if set_section_idx is not None else cleaned_lines
    )

    slot = _detect_slot(header_and_stats_lines)

    # Detect explicit star glyphs if OCR picked up a pure star line (no mixed CJK noise)
    rarity_from_stars: int | None = None
    for line in header_and_stats_lines[:8]:
        stripped_line = line.strip()
        if re.fullmatch(r"[★☆*\s]+", stripped_line):
            star_count = sum(stripped_line.count(ch) for ch in ("★", "☆", "*"))
            if 1 <= star_count <= 5:
                rarity_from_stars = star_count
                break

    # Detect main stat (single-line or split across two lines: stat name on i, value on i+1)
    main_stat_key: str | None = None
    main_stat_value: float | None = None
    main_stat_end_idx = -1

    for idx, line in enumerate(header_and_stats_lines):
        if _LEVEL_ONLY_RE.match(line):
            # An OCR bullet can disappear, making a substat look like a main stat.
            break
        # Skip bullet-prefixed substat lines when looking for main stat
        if re.match(r"^[·•\-]", line):
            continue
        single = _extract_stat_and_value_from_line(line, is_main_stat=True, slot=slot)
        if single is not None:
            main_stat_key, main_stat_value = single
            main_stat_end_idx = idx
            break
        # Check two-line main stat (name on idx, numeric value on idx+1)
        if idx + 1 < len(header_and_stats_lines):
            next_line = header_and_stats_lines[idx + 1]
            if not _LEVEL_ONLY_RE.match(next_line):
                parsed_next = _normalize_number_str(next_line)
                if parsed_next is not None:
                    val, has_pct, has_dec = parsed_next
                    candidate_key = _match_stat_name(
                        line,
                        is_main_stat=True,
                        slot=slot,
                        has_percent=has_pct,
                        has_decimal=has_dec,
                    )
                    if candidate_key is not None:
                        main_stat_key = candidate_key
                        main_stat_value = val
                        main_stat_end_idx = idx + 1
                        break

    if main_stat_key is None or main_stat_value is None:
        raise ArtifactValidationError(
            "Unable to parse artifact main stat from image. "
            "Ensure an English artifact card is visible."
        )

    # Infer slot only if missing and unambiguously implied by main stat, else default/error
    if slot is None:
        if main_stat_key == "hp" and main_stat_value > 1000:
            slot = "flower"
        elif main_stat_key == "atk" and main_stat_value >= 40:
            slot = "plume"
        elif main_stat_key == "enerRech_":
            slot = "sands"
        elif main_stat_key.endswith("_dmg_"):
            slot = "goblet"
        elif main_stat_key in ("critRate_", "critDMG_", "heal_"):
            slot = "circlet"
        else:
            raise ArtifactValidationError(
                "Unable to detect artifact slot (Flower/Plume/Sands/Goblet/Circlet)."
            )

    # Re-apply main stat flower/plume disambiguation now that slot is guaranteed
    if slot == "flower" and main_stat_key == "hp_":
        main_stat_key = "hp"
    elif slot == "plume" and main_stat_key == "atk_":
        main_stat_key = "atk"
    if main_stat_key not in _MAIN_STATS_BY_SLOT[slot]:
        raise ArtifactValidationError("Artifact main stat does not match the detected slot.")

    # Parse level (+0..+20) from standalone level line or line after main stat
    level = 0
    level_idx = -1
    for idx in range(main_stat_end_idx + 1, len(header_and_stats_lines)):
        line = header_and_stats_lines[idx]
        lvl_match = _LEVEL_ONLY_RE.match(line)
        if lvl_match:
            level = max(0, min(20, int(lvl_match.group(1))))
            level_idx = idx
            break
    if level_idx == -1:
        # Fallback: look for standalone "+20" token inside a header line without stat names
        for idx in range(max(0, main_stat_end_idx), len(header_and_stats_lines)):
            line = header_and_stats_lines[idx]
            if re.search(r"(?i)(?:hp|atk|def|crit|energy|elemental|dmg|healing)", line):
                continue
            lvl_match = re.search(r"\+\s*([0-9]{1,2})\b", line)
            if lvl_match:
                level = max(0, min(20, int(lvl_match.group(1))))
                level_idx = idx
                break

    if level_idx == -1:
        raise ArtifactValidationError(
            "Unable to detect artifact level (+0..+20) from image."
        )

    # Parse up to 4 substats starting after main stat (and after level line if later)
    substat_start_idx = max(
        main_stat_end_idx + 1,
        level_idx + 1 if level_idx > main_stat_end_idx else 0,
    )
    substats: list[tuple[str, float]] = []
    seen_sub_keys: set[str] = set()
    last_sub_idx = substat_start_idx - 1

    for idx in range(substat_start_idx, len(header_and_stats_lines)):
        line = header_and_stats_lines[idx]
        if _SET_SECTION_RE.match(line):
            break
        if _LEVEL_ONLY_RE.match(line):
            continue
        parsed_sub = _extract_stat_and_value_from_line(line, is_main_stat=False, slot=slot)
        if parsed_sub is not None:
            sub_key, sub_val = parsed_sub
            if sub_key in MAX_5STAR_ROLL and sub_key not in seen_sub_keys:
                substats.append((sub_key, sub_val))
                seen_sub_keys.add(sub_key)
                last_sub_idx = idx
                if len(substats) >= 4:
                    break

    # Determine rarity: level >= 17 implies 5*, else prefer HSV gold-star count over OCR glyphs.
    # Never silently promote an unreadable rarity to 5 stars.
    if level >= 17:
        rarity = 5
    elif detected_rarity is not None:
        rarity = detected_rarity
    elif rarity_from_stars is not None:
        rarity = rarity_from_stars
    else:
        raise ArtifactValidationError(
            "Unable to determine artifact rarity (1-5 stars) from image."
        )

    # Detect set name from lines after substats (or full header if needed)
    set_search_lines = (
        cleaned_lines[last_sub_idx + 1 :] if last_sub_idx >= substat_start_idx else cleaned_lines
    )
    adjusted_set_idx = (
        set_section_idx - (last_sub_idx + 1)
        if set_section_idx is not None and last_sub_idx >= substat_start_idx
        else set_section_idx
    )
    set_name = _detect_set_name(set_search_lines, adjusted_set_idx)
    if set_name == "Unknown Set":
        set_name = _detect_set_name(cleaned_lines, set_section_idx)

    return ParsedArtifactData(
        set_name=set_name,
        slot=slot,
        rarity=rarity,
        level=level,
        main_stat_key=main_stat_key,
        main_stat_value=main_stat_value,
        substats=substats,
        raw_ocr_text=raw_ocr_text or "\n".join(cleaned_lines),
    )


@dataclass(frozen=True)
class _TextBox:
    left: float
    right: float
    y: float
    height: float
    text: str


def _artifact_column(boxes: list[_TextBox]) -> _TextBox | None:
    """Locate the card by matching vertically ordered, left-aligned landmarks."""
    levels = [
        box for box in boxes
        if (match := _LEVEL_ONLY_RE.fullmatch(box.text)) and int(match[1]) <= 20
    ]
    bonuses = [box for box in boxes if _SET_SECTION_RE.match(box.text)]
    slots = [box for box in boxes if _detect_slot([box.text])]

    def above(first: _TextBox, second: _TextBox) -> bool:
        return first.y < second.y and abs(first.left - second.left) <= max(
            first.height, second.height
        )

    # A previous scan can show both a slot and a level. Prefer the column
    # with a set bonus beneath it, then the rightmost game panel.
    candidates: list[tuple[bool, bool, _TextBox]] = []
    for anchor in levels + slots:
        has_bonus = any(above(anchor, bonus) for bonus in bonuses)
        has_slot = anchor in levels and any(above(slot, anchor) for slot in slots)
        if has_bonus or has_slot:
            candidates.append((has_bonus, has_slot, anchor))
    if candidates:
        return max(candidates, key=lambda c: (c[0], c[1], c[2].left))[2]

    # A cropped card may retain only the level. Require a main stat in that
    # column so an isolated dashboard badge cannot supply a missing level.
    aligned = [
        level for level in levels
        if any(
            above(box, level) and (
                _extract_stat_and_value_from_line(box.text, is_main_stat=True, slot=None)
                or _is_main_stat_label(box.text)
            )
            for box in boxes
        )
    ]
    if len(aligned) == 1:
        return aligned[0]
    return slots[0] if len(slots) == 1 else None


def _is_main_stat_label(label: str) -> bool:
    if re.search(r"\d\s*%?$", label):
        return False
    return _match_stat_name(
        label, is_main_stat=True, slot=None, has_percent=False, has_decimal=False
    ) is not None


def _is_separate_stat_value(label: str, value: str) -> bool:
    return _normalize_number_str(value) is not None and _is_main_stat_label(label)


def _group_ocr_lines(ocr_results: list[Any]) -> list[str]:
    boxes: list[_TextBox] = []
    for item in ocr_results or ():
        if not item or len(item) < 2:
            continue
        coords, text = item[0], str(item[1]).strip()
        if not text or not len(coords):
            continue
        ys = [float(pt[1]) for pt in coords]
        xs = [float(pt[0]) for pt in coords]
        boxes.append(_TextBox(min(xs), max(xs), sum(ys) / len(ys), max(ys) - min(ys), text))

    anchor = _artifact_column(boxes)
    if anchor is None:
        return []
    # Measure indentation in text heights so this also works on cropped uploads.
    margin = 1.5 * anchor.height
    boxes = [box for box in boxes if box.left >= anchor.left - margin]

    rows: list[list[_TextBox]] = []
    for box in sorted(boxes, key=lambda b: (b.y, b.left)):
        if rows:
            previous = rows[-1]
            row_y = sum(b.y for b in previous) / len(previous)
            row_h = max(b.height for b in previous)
            if abs(box.y - row_y) <= max(10.0, max(row_h, box.height) * 0.45):
                previous.append(box)
                continue
        rows.append([box])

    lines: list[str] = []
    before_level = True
    for row in rows:
        row.sort(key=lambda b: b.left)
        if row[0].left > anchor.left + margin:
            if (
                before_level and len(row) == 1 and lines
                and _is_separate_stat_value(lines[-1], row[0].text)
            ):
                lines.append(row[0].text)
            continue
        line = row[0].text
        if _LEVEL_ONLY_RE.fullmatch(line):
            before_level = False
        for prev, box in pairwise(row):
            # Main stat values can be right-aligned across a wide empty gap.
            wide_gap = box.left - prev.right > 1.5 * max(prev.height, box.height)
            if wide_gap and not (
                before_level and _is_separate_stat_value(line, box.text)
            ):
                break
            line += " " + box.text
        lines.append(line)
    return lines


def crop_and_preprocess_card(frame_bgr: np.ndarray) -> np.ndarray:
    height, width = frame_bgr.shape[:2]
    if height <= 0 or width <= 0:
        raise ArtifactValidationError("Decoded image has empty dimensions.")

    if width / height >= 1.45:
        x0 = int(round(width * 0.63))
        y0 = int(round(height * 0.08))
        x1 = int(round(width * 0.97))
        y1 = int(round(height * 0.86))
        card = frame_bgr[y0:y1, x0:x1]
    else:
        card = frame_bgr

    card_h, card_w = card.shape[:2]
    if card_h <= 0 or card_w <= 0:
        raise ArtifactValidationError("Artifact crop region is empty.")

    # Normalize all cards to 1024px height so 1080p/1440p/4K match the warmed ONNX geometry
    target_h = 1024
    if card_h != target_h:
        scale = float(target_h) / float(card_h)
        target_w = max(1, int(round(card_w * scale)))
        interp = cv2.INTER_AREA if card_h > target_h else cv2.INTER_CUBIC
        card = cv2.resize(card, (target_w, target_h), interpolation=interp)
    return card


def _detect_rarity_from_card(card_bgr: np.ndarray) -> int | None:
    """Count gold 5-pointed star polygons in the star-row band of the cropped card."""
    card_h, card_w = card_bgr.shape[:2]
    if card_h <= 0 or card_w <= 0:
        return None

    y_start = int(card_h * 0.14)
    y_end = int(card_h * 0.42)
    header_band = card_bgr[y_start:y_end, :]
    hsv = cv2.cvtColor(header_band, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([17, 120, 180]), np.array([36, 255, 255]))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    min_dim = max(8, int(card_w * 0.015))
    max_dim = max(40, int(card_w * 0.12))
    min_area = min_dim * min_dim * 0.25

    candidates: list[tuple[float, float, float, float]] = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < min_area:
            continue
        x, y, w, h = cv2.boundingRect(cnt)
        if not (min_dim <= w <= max_dim and min_dim <= h <= max_dim):
            continue
        aspect = w / float(h)
        if not (0.70 <= aspect <= 1.40):
            continue
        hull = cv2.convexHull(cnt)
        hull_area = cv2.contourArea(hull)
        if hull_area <= 0:
            continue
        solidity = area / hull_area
        # 5-pointed stars are strongly concave (~0.45-0.65); reject solid squares/circles (>=0.80)
        if not (0.35 <= solidity <= 0.78):
            continue
        candidates.append((x + w / 2.0, y + h / 2.0, float(w), float(h)))

    if not candidates:
        return None

    candidates.sort(key=lambda c: (c[1], c[0]))
    rows: list[list[tuple[float, float, float, float]]] = []
    for cand in candidates:
        placed = False
        for row in rows:
            row_y = sum(item[1] for item in row) / len(row)
            row_h = max(item[3] for item in row)
            if abs(cand[1] - row_y) <= max(10.0, row_h * 0.8):
                row.append(cand)
                placed = True
                break
        if not placed:
            rows.append([cand])

    qualifying_counts: list[int] = []
    for row in rows:
        row.sort(key=lambda c: c[0])
        if not (1 <= len(row) <= 5):
            continue
        if len(row) >= 2:
            avg_w = sum(c[2] for c in row) / len(row)
            gaps = [row[i + 1][0] - row[i][0] for i in range(len(row) - 1)]
            if any(gap < avg_w * 0.65 or gap > avg_w * 2.8 for gap in gaps):
                continue
        qualifying_counts.append(len(row))

    if len(qualifying_counts) == 1:
        return qualifying_counts[0]
    return None


def _enhance_contrast_bgr(card_bgr: np.ndarray) -> np.ndarray:
    lab = cv2.cvtColor(card_bgr, cv2.COLOR_BGR2LAB)
    l_chan, a_chan, b_chan = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    cl = clahe.apply(l_chan)
    merged = cv2.merge((cl, a_chan, b_chan))
    return cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)


def _max_level_for_rarity(rarity: int) -> int:
    if rarity >= 5:
        return 20
    if rarity == 4:
        return 16
    if rarity == 3:
        return 12
    return 4


def _min_required_substats(rarity: int, level: int) -> int:
    if rarity >= 5:
        return 4 if level >= 4 else 3
    if rarity == 4:
        if level >= 8:
            return 4
        if level >= 4:
            return 3
        return 2
    if rarity == 3:
        if level >= 12:
            return 4
        if level >= 8:
            return 3
        if level >= 4:
            return 2
        return 1
    if rarity == 2:
        return 1 if level >= 4 else 0
    return 0


def _validate_parsed_artifact(parsed: ParsedArtifactData) -> list[str]:
    """Return validation errors when required artifact fields are missing or inconsistent."""
    errors: list[str] = []
    if (
        not parsed.set_name
        or parsed.set_name == "Unknown Set"
        or to_good_set_key(parsed.set_name) == "UnknownSet"
    ):
        errors.append("unresolved artifact set name")

    max_lvl = _max_level_for_rarity(parsed.rarity)
    if parsed.level > max_lvl:
        errors.append(
            f"+{parsed.level} exceeds max level +{max_lvl} for {parsed.rarity}-star artifact"
        )

    min_subs = _min_required_substats(parsed.rarity, parsed.level)
    if len(parsed.substats) < min_subs:
        errors.append(
            f"+{parsed.level} {parsed.rarity}-star artifact requires at least {min_subs} "
            f"substats (found {len(parsed.substats)})"
        )
    return errors


def run_ocr_on_frame(frame_bgr: np.ndarray) -> ParsedArtifactData:
    card = crop_and_preprocess_card(frame_bgr)
    detected_rarity = _detect_rarity_from_card(card)
    engine = _get_ocr_engine()

    result, _ = engine(card)
    lines = _group_ocr_lines(result or [])
    raw_text = "\n".join(lines)
    primary_errors: list[str] = []
    try:
        parsed = parse_artifact_lines(
            lines,
            raw_ocr_text=raw_text,
            detected_rarity=detected_rarity,
        )
        primary_errors = _validate_parsed_artifact(parsed)
        if not primary_errors:
            return parsed
    except ArtifactValidationError as exc:
        parsed = None
        primary_errors = [str(exc)]

    # Fallback contrast-enhanced pass when primary pass failed or produced partial OCR
    enhanced = _enhance_contrast_bgr(card)
    enhanced_result, _ = engine(enhanced)
    enhanced_lines = _group_ocr_lines(enhanced_result or [])
    enhanced_raw = "\n".join(enhanced_lines)

    try:
        enhanced_parsed = parse_artifact_lines(
            enhanced_lines,
            raw_ocr_text=enhanced_raw,
            detected_rarity=detected_rarity,
        )
        enhanced_errors = _validate_parsed_artifact(enhanced_parsed)
        if not enhanced_errors:
            return enhanced_parsed
        raise ArtifactValidationError(
            "Incomplete artifact OCR: " + "; ".join(enhanced_errors)
        )
    except ArtifactValidationError:
        if primary_errors:
            raise ArtifactValidationError(
                "Incomplete artifact OCR: " + "; ".join(primary_errors)
            ) from None
        raise


def decode_base64_image(image_base64: str) -> np.ndarray:
    stripped = _DATA_URL_PREFIX_RE.sub("", image_base64.strip())
    if not stripped:
        raise ArtifactValidationError("image_base64 payload is empty.")
    if len(stripped) > MAX_BASE64_CHARS:
        raise ArtifactValidationError("image_base64 payload exceeds 12 MB size limit.")

    try:
        raw_bytes = base64.b64decode(stripped, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ArtifactValidationError(f"Invalid base64 image encoding: {exc}") from exc

    if len(raw_bytes) > MAX_IMAGE_BYTES:
        raise ArtifactValidationError("Decoded image exceeds 12 MB size limit.")

    return decode_image_bytes(raw_bytes)


def decode_image_bytes(raw_bytes: bytes) -> np.ndarray:
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        raise ArtifactValidationError("Image file exceeds 12 MB size limit.")
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            width, height = img.size
            if width <= 0 or height <= 0:
                raise ArtifactValidationError("Image has invalid dimensions.")
            if width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
                raise ArtifactValidationError(
                    f"Image dimensions ({width}x{height}) exceed 8192x8192 limit."
                )
            rgb = img.convert("RGB")
            arr_rgb = np.array(rgb, dtype=np.uint8)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise ArtifactValidationError(f"Unable to decode image: {exc}") from exc

    return cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2BGR)


def capture_monitor_frame(monitor_index: int) -> np.ndarray:
    from app.services.minimap_cv import _find_genshin_client_rect

    try:
        dpi.ensure_thread()
        with mss.mss() as sct:
            client_rect = _find_genshin_client_rect()
            if client_rect is not None:
                shot = sct.grab(client_rect)
            else:
                monitors = sct.monitors
                if not monitors:
                    raise ArtifactCaptureError("No display monitors detected by mss.")
                fallback_idx = 1 if len(monitors) > 1 else 0
                idx = monitor_index if 1 <= monitor_index < len(monitors) else fallback_idx
                shot = sct.grab(monitors[idx])
            bgra = np.array(shot, dtype=np.uint8)
    except ArtifactCaptureError:
        raise
    except Exception as exc:
        raise ArtifactCaptureError(f"Passive screen capture failed: {exc}") from exc

    if bgra.size == 0:
        raise ArtifactCaptureError("Captured empty screen frame.")
    return cv2.cvtColor(bgra, cv2.COLOR_BGRA2BGR)


@lru_cache(maxsize=4)
def load_character_builds(data_dir: Path = DATA_DIR) -> list[dict[str, Any]]:
    path = data_dir / "artifact_builds.json"
    if not path.exists():
        raise FileNotFoundError(f"Required static dataset file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or len(data) < 24:
        raise ValueError(f"Expected >= 24 character builds in {path}")
    return data


def _build_substat_model(key: str, value: float) -> ArtifactSubstat:
    max_roll = MAX_5STAR_ROLL[key]
    avg_roll = AVG_5STAR_ROLL[key]
    sub_rv = round((value / max_roll) * 100.0, 1)
    estimated_rolls = max(1, min(6, round(value / avg_roll)))
    avg_roll_rv = sub_rv / estimated_rolls
    if avg_roll_rv >= 95.0:
        tier: RollTier = "max"
    elif avg_roll_rv >= 85.0:
        tier = "high"
    elif avg_roll_rv >= 75.0:
        tier = "mid"
    else:
        tier = "low"

    return ArtifactSubstat(
        key=key,
        label=STAT_KEY_TO_SUBSTAT_LABEL.get(key, key),
        value=round(value, 1) if is_percent_stat(key) else round(value),
        is_percent=is_percent_stat(key),
        rv_percent=sub_rv,
        estimated_rolls=estimated_rolls,
        roll_tier=tier,
    )


def _compute_projections(
    *,
    rarity: int,
    level: int,
    main_stat_key: str,
    substats: list[ArtifactSubstat],
    cv: float,
    rv_percent: float,
) -> tuple[float, float, float, float, float]:
    max_level = 20 if rarity >= 5 else (16 if rarity == 4 else (12 if rarity == 3 else 4))
    remaining_triggers = sum(1 for t in (4, 8, 12, 16, 20) if level < t <= max_level)

    projected_min_rv = round(rv_percent + remaining_triggers * 70.0, 1)
    projected_max_rv = round(rv_percent + remaining_triggers * 100.0, 1)
    projected_min_cv = round(cv, 1)

    if remaining_triggers == 0:
        return (
            projected_min_cv,
            projected_min_cv,
            projected_min_cv,
            projected_min_rv,
            projected_max_rv,
        )

    if len(substats) == 4:
        crit_lines = sum(1 for s in substats if s.key in ("critRate_", "critDMG_"))
        projected_max_cv = round(
            cv + (remaining_triggers * MAX_CV_PER_ROLL if crit_lines > 0 else 0.0),
            1,
        )
        projected_avg_cv = round(
            cv + remaining_triggers * (crit_lines / 4.0) * AVG_CV_PER_ROLL,
            1,
        )
    else:
        existing_keys = {s.key for s in substats}
        remaining_pool = [
            k for k in ALL_SUBSTAT_KEYS if k != main_stat_key and k not in existing_keys
        ]
        crit_in_existing = sum(1 for s in substats if s.key in ("critRate_", "critDMG_"))
        crit_in_pool = sum(1 for k in ("critRate_", "critDMG_") if k in remaining_pool)
        upgrade_rolls = remaining_triggers - 1
        if (crit_in_existing > 0 and crit_in_pool > 0) or (
            crit_in_existing == 0 and crit_in_pool > 0
        ):
            max_crit_rolls = remaining_triggers
        elif crit_in_existing > 0:
            max_crit_rolls = upgrade_rolls
        else:
            max_crit_rolls = 0
        projected_max_cv = round(cv + max_crit_rolls * MAX_CV_PER_ROLL, 1)

        p_unlock_crit = (crit_in_pool / len(remaining_pool)) if remaining_pool else 0.0
        expected_crit_lines = crit_in_existing + p_unlock_crit
        projected_avg_cv = round(
            cv
            + p_unlock_crit * AVG_CV_PER_ROLL
            + upgrade_rolls * (expected_crit_lines / 4.0) * AVG_CV_PER_ROLL,
            1,
        )

    return (
        projected_min_cv,
        projected_max_cv,
        projected_avg_cv,
        projected_min_rv,
        projected_max_rv,
    )


def match_top_characters(
    *,
    set_name: str,
    slot: ArtifactSlot,
    level: int,
    main_stat_key: str,
    main_stat_label: str,
    substats: list[ArtifactSubstat],
    builds: list[dict[str, Any]] | None = None,
) -> list[CharacterBuildMatch]:
    build_list = builds if builds is not None else load_character_builds()
    matches: list[CharacterBuildMatch] = []

    for entry in build_list:
        reasons: list[str] = []
        pref_sets = entry.get("preferred_sets", [])
        acc_sets = entry.get("acceptable_sets", [])

        if set_name in pref_sets:
            set_score = 30.0
            reasons.append("4pc Set Match")
        elif set_name in acc_sets:
            set_score = 18.0
            reasons.append("2pc/Alt Set Fit")
        elif slot in ("goblet", "circlet"):
            set_score = 10.0
            reasons.append("Off-Piece Flex")
        else:
            set_score = 5.0

        if slot in ("flower", "plume"):
            main_score = 25.0
        else:
            slot_prefs = entry.get("preferred_main_stats", {}).get(slot, [])
            if slot_prefs and main_stat_key == slot_prefs[0]:
                main_score = 30.0
                reasons.append(f"Preferred {slot.capitalize()} ({main_stat_label})")
            elif main_stat_key in slot_prefs[1:]:
                main_score = 24.0
                reasons.append(f"Viable {slot.capitalize()} ({main_stat_label})")
            else:
                main_score = 0.0

        weights: dict[str, float] = entry.get("substat_weights", {})
        weighted_rv = sum(
            s.rv_percent * float(weights.get(s.key, 0.0)) for s in substats
        )
        sub_score = min(40.0, (weighted_rv / (220.0 + level * 15.0)) * 40.0)

        # Highlight top synergistic substats
        useful_subs = [
            s for s in substats if float(weights.get(s.key, 0.0)) >= 0.75
        ]
        if useful_subs:
            top_names = " & ".join(
                dict.fromkeys(
                    "Crit" if s.key in ("critRate_", "critDMG_") else s.label
                    for s in useful_subs[:2]
                )
            )
            if sub_score >= 24.0:
                reasons.append(f"High {top_names}")
            else:
                reasons.append(f"Useful {top_names}")

        total = set_score + main_score + sub_score
        if slot in ("sands", "goblet", "circlet") and main_score == 0.0:
            total = min(total, 42.0)

        if not reasons:
            reasons.append("Off-Set / Substat Match")

        matches.append(
            CharacterBuildMatch(
                name=entry["name"],
                element=entry["element"],
                score=round(min(100.0, max(0.0, total)), 1),
                reasons=reasons[:3],
            )
        )

    matches.sort(key=lambda m: (-m.score, m.name))
    return matches[:3]


def score_parsed_artifact(
    parsed: ParsedArtifactData,
    *,
    source_mode: ArtifactSourceMode,
    artifact_id: int = 0,
    scanned_at: datetime | None = None,
) -> ArtifactScanResponse:
    validation_errors = _validate_parsed_artifact(parsed)
    if validation_errors:
        raise ArtifactValidationError(
            "Incomplete artifact data: " + "; ".join(validation_errors)
        )
    substat_models = [_build_substat_model(k, v) for k, v in parsed.substats]
    cr = sum(s.value for s in substat_models if s.key == "critRate_")
    cd = sum(s.value for s in substat_models if s.key == "critDMG_")
    cv = round(2.0 * cr + cd, 1)
    rv_percent = round(sum(s.rv_percent for s in substat_models), 1)

    (
        proj_min_cv,
        proj_max_cv,
        proj_avg_cv,
        proj_min_rv,
        proj_max_rv,
    ) = _compute_projections(
        rarity=parsed.rarity,
        level=parsed.level,
        main_stat_key=parsed.main_stat_key,
        substats=substat_models,
        cv=cv,
        rv_percent=rv_percent,
    )

    main_stat_label = STAT_KEY_TO_MAIN_LABEL.get(parsed.main_stat_key, parsed.main_stat_key)
    main_is_pct = is_percent_stat(parsed.main_stat_key)
    top_chars = match_top_characters(
        set_name=parsed.set_name,
        slot=parsed.slot,
        level=parsed.level,
        main_stat_key=parsed.main_stat_key,
        main_stat_label=main_stat_label,
        substats=substat_models,
    )

    return ArtifactScanResponse(
        id=artifact_id,
        set=parsed.set_name,
        set_key=to_good_set_key(parsed.set_name),
        slot=parsed.slot,
        slot_label=SLOT_LABELS[parsed.slot],
        rarity=parsed.rarity,
        level=parsed.level,
        main_stat=main_stat_label,
        main_stat_key=parsed.main_stat_key,
        main_stat_value=(
            round(parsed.main_stat_value, 1)
            if main_is_pct
            else round(parsed.main_stat_value)
        ),
        main_stat_is_percent=main_is_pct,
        substats=substat_models,
        cv=cv,
        rv_percent=rv_percent,
        projected_min_cv=proj_min_cv,
        projected_max_cv=proj_max_cv,
        projected_avg_cv=proj_avg_cv,
        projected_min_rv=proj_min_rv,
        projected_max_rv=proj_max_rv,
        top_characters=top_chars,
        source_mode=source_mode,
        scanned_at=scanned_at or datetime.now(UTC),
    )


MOCK_PRESETS: dict[str, ParsedArtifactData] = {
    "emblem_sands": ParsedArtifactData(
        set_name="Emblem of Severed Fate",
        slot="sands",
        rarity=5,
        level=20,
        main_stat_key="enerRech_",
        main_stat_value=51.8,
        substats=[
            ("critRate_", 10.5),
            ("critDMG_", 21.0),
            ("atk_", 9.9),
            ("eleMas", 23.0),
        ],
        raw_ocr_text="[mock:emblem_sands]",
    ),
    "crimson_goblet": ParsedArtifactData(
        set_name="Crimson Witch of Flames",
        slot="goblet",
        rarity=5,
        level=20,
        main_stat_key="pyro_dmg_",
        main_stat_value=46.6,
        substats=[
            ("critRate_", 7.0),
            ("critDMG_", 28.0),
            ("eleMas", 42.0),
            ("hp_", 5.3),
        ],
        raw_ocr_text="[mock:crimson_goblet]",
    ),
    "marechaussee_circlet": ParsedArtifactData(
        set_name="Marechaussee Hunter",
        slot="circlet",
        rarity=5,
        level=20,
        main_stat_key="critDMG_",
        main_stat_value=62.2,
        substats=[
            ("critRate_", 13.6),
            ("hp_", 11.1),
            ("enerRech_", 11.7),
            ("hp", 299.0),
        ],
        raw_ocr_text="[mock:marechaussee_circlet]",
    ),
    "golden_flower": ParsedArtifactData(
        set_name="Golden Troupe",
        slot="flower",
        rarity=5,
        level=0,
        main_stat_key="hp",
        main_stat_value=717.0,
        substats=[
            ("critRate_", 3.9),
            ("critDMG_", 7.8),
            ("hp_", 5.8),
        ],
        raw_ocr_text="[mock:golden_flower]",
    ),
}

_MOCK_PRESET_ORDER = tuple(MOCK_PRESETS.keys())


class ArtifactService:
    """Coordinates passive screen capture, OCR parsing, scoring, and SQLite persistence."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._mock_cursor = 0

    def update_settings(self, settings: Settings) -> None:
        self.settings = settings

    def _next_mock_preset(self) -> ParsedArtifactData:
        key = _MOCK_PRESET_ORDER[self._mock_cursor % len(_MOCK_PRESET_ORDER)]
        self._mock_cursor += 1
        return MOCK_PRESETS[key]

    def _resolve_fixture_file(self, fixture_name: str) -> Path | None:
        fixtures_dir = BACKEND_DIR / "tests" / "fixtures"
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            candidate = fixtures_dir / f"{fixture_name}{ext}"
            if candidate.is_file():
                return candidate
        return None

    def prepare_scan_input_sync(
        self, payload: ArtifactScanRequest | None = None
    ) -> PreparedScanInput:
        """Capture monitor frame or decode/load fixture immediately at trigger time."""
        req = payload or ArtifactScanRequest()

        if req.image_base64 and req.image_base64.strip():
            frame_bgr = decode_base64_image(req.image_base64)
            source_mode: ArtifactSourceMode = "fixture" if self.settings.MOCK_MODE else "ocr"
            return PreparedScanInput(source_mode=source_mode, frame_bgr=frame_bgr)
        if self.settings.MOCK_MODE and req.fixture_name is not None:
            if req.fixture_name in MOCK_PRESETS:
                return PreparedScanInput(
                    source_mode="mock",
                    parsed=MOCK_PRESETS[req.fixture_name],
                )
            fixture_path = self._resolve_fixture_file(req.fixture_name)
            if fixture_path is None:
                raise ArtifactValidationError(f"Unknown fixture_name: '{req.fixture_name}'.")
            frame_bgr = decode_image_bytes(fixture_path.read_bytes())
            return PreparedScanInput(source_mode="fixture", frame_bgr=frame_bgr)
        if self.settings.MOCK_MODE and self.settings.ARTIFACTS_MOCK_FIXTURE.strip():
            fixture_path = Path(self.settings.ARTIFACTS_MOCK_FIXTURE.strip())
            if not fixture_path.is_file():
                raise ArtifactValidationError(
                    f"Configured ARTIFACTS_MOCK_FIXTURE not found: {fixture_path}"
                )
            frame_bgr = decode_image_bytes(fixture_path.read_bytes())
            return PreparedScanInput(source_mode="fixture", frame_bgr=frame_bgr)
        if self.settings.MOCK_MODE:
            return PreparedScanInput(source_mode="mock", parsed=self._next_mock_preset())

        settings = self.settings
        frame_bgr = capture_monitor_frame(settings.MONITOR_INDEX)
        frame_bgr = hdr.compensate(frame_bgr, settings.HDR_MODE, settings.MONITOR_INDEX)
        return PreparedScanInput(source_mode="ocr", frame_bgr=frame_bgr)

    def score_prepared_scan_sync(
        self, prepared: PreparedScanInput
    ) -> tuple[ArtifactScanResponse, str]:
        """Run OCR (when needed) and scoring on an already-captured frame/preset."""
        if prepared.parsed is not None:
            parsed = prepared.parsed
        elif prepared.frame_bgr is not None:
            parsed = run_ocr_on_frame(prepared.frame_bgr)
        else:
            raise ArtifactValidationError("No artifact frame or preset provided.")

        scored = score_parsed_artifact(parsed, source_mode=prepared.source_mode)
        return scored, parsed.raw_ocr_text

    def scan_sync(
        self, payload: ArtifactScanRequest | None = None
    ) -> tuple[ArtifactScanResponse, str]:
        """Run blocking capture/decode/OCR/scoring synchronously (call via asyncio.to_thread)."""
        prepared = self.prepare_scan_input_sync(payload)
        return self.score_prepared_scan_sync(prepared)


def _row_to_artifact(row: aiosqlite.Row) -> ArtifactScanResponse:
    substats_raw = json.loads(row["substats_json"])
    top_chars_raw = json.loads(row["top_characters_json"])
    return ArtifactScanResponse(
        id=row["id"],
        set=row["set_name"],
        set_key=row["set_key"],
        slot=row["slot"],
        slot_label=row["slot_label"],
        rarity=row["rarity"],
        level=row["level"],
        main_stat=row["main_stat_label"],
        main_stat_key=row["main_stat_key"],
        main_stat_value=row["main_stat_value"],
        main_stat_is_percent=bool(row["main_stat_is_percent"]),
        substats=[ArtifactSubstat.model_validate(item) for item in substats_raw],
        cv=row["cv"],
        rv_percent=row["rv_percent"],
        projected_min_cv=row["projected_min_cv"],
        projected_max_cv=row["projected_max_cv"],
        projected_avg_cv=row["projected_avg_cv"],
        projected_min_rv=row["projected_min_rv"],
        projected_max_rv=row["projected_max_rv"],
        top_characters=[CharacterBuildMatch.model_validate(item) for item in top_chars_raw],
        source_mode=row["source_mode"],
        scanned_at=datetime.fromisoformat(row["scanned_at"]),
    )


async def save_scanned_artifact(
    conn: aiosqlite.Connection,
    artifact: ArtifactScanResponse,
    raw_ocr_text: str = "",
) -> ArtifactScanResponse:
    scanned_iso = artifact.scanned_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
    substats_json = json.dumps([s.model_dump(mode="json") for s in artifact.substats])
    top_chars_json = json.dumps([c.model_dump(mode="json") for c in artifact.top_characters])

    # Capture the saved row before a concurrent Clear can remove it.
    rows = await conn.execute_fetchall(
        """
        INSERT INTO scanned_artifacts (
            set_name, set_key, slot, slot_label, rarity, level,
            main_stat_key, main_stat_label, main_stat_value, main_stat_is_percent,
            substats_json, cv, rv_percent,
            projected_min_cv, projected_max_cv, projected_avg_cv,
            projected_min_rv, projected_max_rv,
            top_characters_json, source_mode, raw_ocr_text, scanned_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        RETURNING *
        """,
        (
            artifact.set,
            artifact.set_key,
            artifact.slot,
            artifact.slot_label,
            artifact.rarity,
            artifact.level,
            artifact.main_stat_key,
            artifact.main_stat,
            artifact.main_stat_value,
            1 if artifact.main_stat_is_percent else 0,
            substats_json,
            artifact.cv,
            artifact.rv_percent,
            artifact.projected_min_cv,
            artifact.projected_max_cv,
            artifact.projected_avg_cv,
            artifact.projected_min_rv,
            artifact.projected_max_rv,
            top_chars_json,
            artifact.source_mode,
            raw_ocr_text,
            scanned_iso,
        ),
    )
    await conn.commit()
    return _row_to_artifact(rows[0])


async def list_scanned_artifacts(
    conn: aiosqlite.Connection,
    *,
    limit: int = 50,
    offset: int = 0,
) -> ArtifactHistoryResponse:
    async with conn.execute("SELECT COUNT(*) FROM scanned_artifacts") as count_cur:
        count_row = await count_cur.fetchone()
        total = int(count_row[0]) if count_row is not None else 0

    async with conn.execute(
        """
        SELECT * FROM scanned_artifacts
        ORDER BY scanned_at DESC, id DESC
        LIMIT ? OFFSET ?
        """,
        (limit, offset),
    ) as cursor:
        rows = await cursor.fetchall()

    return ArtifactHistoryResponse(
        items=[_row_to_artifact(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


async def delete_scanned_artifact(
    conn: aiosqlite.Connection,
    artifact_id: int,
) -> bool:
    async with conn.execute(
        "DELETE FROM scanned_artifacts WHERE id = ?",
        (artifact_id,),
    ) as cursor:
        deleted = cursor.rowcount > 0
    await conn.commit()
    return deleted


async def clear_scanned_artifacts(conn: aiosqlite.Connection) -> int:
    """Return the highest ID deleted by this statement, or zero for an empty history."""
    rows = await conn.execute_fetchall("DELETE FROM scanned_artifacts RETURNING id")
    await conn.commit()
    return max((int(row[0]) for row in rows), default=0)


async def export_scanned_artifacts_good(conn: aiosqlite.Connection) -> GoodExportResponse:
    async with conn.execute(
        "SELECT * FROM scanned_artifacts ORDER BY scanned_at DESC, id DESC"
    ) as cursor:
        rows = await cursor.fetchall()
    artifacts = [_row_to_artifact(row) for row in rows]
    return build_good_export(artifacts)
