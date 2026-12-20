"""Replays of OCR boxes on a normalized card beside an earlier dashboard scan."""

from __future__ import annotations

import base64
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from app.services import ocr_scorer as ocr


def _box(x, y, width, text, height=32):
    return [[[x, y], [x + width, y], [x + width, y + height], [x, y + height]], text, 0.98]


def _sands():
    return [
        _box(265, 145, 172, "Sands of Eon"),
        _box(280, 195, 283, "Elemental Mastery"),
        _box(683, 191, 70, "187", 42),
        _box(269, 308, 66, "+20"),
        _box(277, 359, 255, "· CRIT Rate+3.1%"),
        _box(266, 397, 296, "· CRIT DMG+27.2%"),
        _box(276, 440, 160, "·HP+5.3%"),
        _box(273, 479, 141, "·ATK+27", 36),
        _box(265, 526, 368, "Disenchantment in Deep"),
        _box(265, 563, 173, "Shadow:(4)"),
        _box(277, 601, 365, "2-PieceSet: ATK +18%."),
    ]


def _dashboard():
    return [
        _box(4, 190, 90, "23/200", 21),
        _box(30, 311, 123, "Export GOOD", 22),
        _box(2, 387, 176, "Incomplete artifact OCR", 22),
        _box(4, 429, 42, "+1", 21),
        _box(1, 451, 144, "Flower of Life", 21),
        _box(2, 477, 66, "CV40.4", 24),
        _box(1, 514, 65, "RV689.9%", 20),
        _box(3, 551, 210, "Golden Troupe", 23),
    ]


@pytest.mark.parametrize("offset,scale", [(0, 1), (360, 1.4), (80, 0.8)])
def test_isolates_aligned_sands_from_previous_scan(offset, scale):
    boxes = _sands() + _dashboard() + [
        _box(784, 480, 110, "HP+299"),
        _box(805, 535, 140, "DEF+23"),
    ]
    for points, _, _ in boxes:
        for point in points:
            point[0] = (point[0] + offset) * scale
            point[1] *= scale
    lines = ocr._group_ocr_lines(boxes[::-1])
    assert lines == [
        "Sands of Eon", "Elemental Mastery 187", *[box[1] for box in _sands()[3:]]
    ]
    parsed = ocr.parse_artifact_lines(lines)
    assert (parsed.slot, parsed.level, parsed.main_stat_key, parsed.main_stat_value) == (
        "sands", 20, "eleMas", 187
    )
    assert parsed.set_name == "Disenchantment in Deep Shadow"
    assert parsed.substats == [
        ("critRate_", 3.1), ("critDMG_", 27.2), ("hp_", 5.3), ("atk", 27)
    ]
    assert ocr.score_parsed_artifact(parsed, source_mode="ocr").cv == 33.4
    assert ocr.score_parsed_artifact(parsed, source_mode="ocr").rv_percent == 659.5


def test_keeps_split_stat_names_and_values_in_the_artifact_column():
    boxes = _sands()
    boxes[7:8] = [_box(272, 481, 73, "· ATK"), _box(355, 479, 62, "+27")]
    boxes[4:5] = [_box(277, 360, 90, "CRIT"), _box(375, 358, 144, "Rate+3.1%")]
    parsed = ocr.parse_artifact_lines(ocr._group_ocr_lines(boxes + _dashboard()))
    assert parsed.substats[-1] == ("atk", 27)
    assert parsed.substats[0] == ("critRate_", 3.1)


def test_only_main_stat_can_use_a_distant_numeric_value():
    boxes = _sands()
    boxes[2] = _box(683, 238, 70, "187")
    boxes[7:8] = [_box(273, 479, 78, "·ATK"), _box(784, 479, 60, "+27")]
    lines = ocr._group_ocr_lines(boxes + _dashboard())
    assert lines[1:3] == ["Elemental Mastery", "187"]
    assert "·ATK" in lines
    assert "+27" not in lines
    parsed = ocr.parse_artifact_lines(lines)
    assert parsed.main_stat_value == 187
    assert len(parsed.substats) == 3


def test_missing_level_cannot_be_replaced_with_previous_dashboard_level():
    boxes = [box for box in _sands() if box[1] != "+20"]
    lines = ocr._group_ocr_lines(boxes + _dashboard())
    with pytest.raises(ocr.ArtifactValidationError, match="Unable to detect artifact level"):
        ocr.parse_artifact_lines(lines)


@pytest.mark.parametrize("level,value,cv", [(20, "187", 33.4), (0, "28", 14.0)])
@pytest.mark.parametrize("value_y", [191, 238])
def test_fuzzy_main_label_preserves_distant_value_before_unbulleted_stats(
    level, value, cv, value_y
):
    boxes = _sands()
    boxes[1][1] = "Elementa1 Mastery"
    boxes[2] = _box(683, value_y, 70, value, 42)
    boxes[3][1] = f"+{level}"
    boxes[4][1] = "CRIT Rate+3.1%"
    if level == 0:
        boxes[5][1] = "CRIT DMG+7.8%"
        boxes[7][1] = "ATK+16"
    parsed = ocr.parse_artifact_lines(ocr._group_ocr_lines(boxes), detected_rarity=5)
    scored = ocr.score_parsed_artifact(parsed, source_mode="ocr")
    assert (scored.main_stat_key, scored.main_stat_value) == ("eleMas", int(value))
    assert len(scored.substats) == 4
    assert scored.cv == cv


@pytest.mark.parametrize("header", [[], ["CRIT Rate 31.1%"]])
def test_missing_or_incompatible_main_stat_cannot_promote_a_substat(header):
    lines = [
        "Sands of Eon", *header, "+0", "ATK+16", "HP+5.3%", "CRIT Rate+3.1%",
        "CRIT DMG+7.8%", "Golden Troupe",
    ]
    with pytest.raises(ocr.ArtifactValidationError, match="main stat"):
        ocr.parse_artifact_lines(lines, detected_rarity=5)


def test_inferred_sands_with_only_level_landmark():
    boxes = _sands()[1:-1]
    boxes[0][1] = "Energy Recharge"
    boxes[1][1] = "51.8%"
    parsed = ocr.parse_artifact_lines(ocr._group_ocr_lines(boxes))
    assert parsed.slot == "sands"
    assert parsed.main_stat_key == "enerRech_"
    assert parsed.substats[-1] == ("atk", 27)


@pytest.mark.parametrize("missing", ["slot", "level"])
def test_degraded_landmarks_never_borrow_stat_or_level(client, monkeypatch, missing):
    boxes = _sands()[:-1]
    boxes.pop(7)
    if missing == "slot":
        boxes.pop(0)
        boxes[0][1] = "Energy Recharge"
        boxes[1][1] = "51.8%"
        boxes.append(_box(781, 479, 120, "DEF+23"))
    else:
        boxes[3] = _box(3, 310, 44, "+1")

    assert client.post("/api/artifacts/scan").status_code == 200
    endpoints = ["/api/artifacts/history", "/api/artifacts/export/good"]
    before = [client.get(url).json() for url in endpoints]
    notify = AsyncMock()
    monkeypatch.setattr(client.app.state.ws_hub, "broadcast_artifact_scanned", notify)
    recognize = Mock(return_value=(boxes, None))
    monkeypatch.setattr(ocr, "_get_ocr_engine", lambda: recognize)
    fixture = Path(__file__).parent / "fixtures" / "artifact_1080p_flower_20.png"
    response = client.post(
        "/api/artifacts/scan",
        json={"image_base64": base64.b64encode(fixture.read_bytes()).decode()},
    )
    assert response.status_code == 422
    assert recognize.call_count == 2
    assert before == [client.get(url).json() for url in endpoints]
    notify.assert_not_awaited()


@pytest.mark.parametrize("recover", [True, False])
def test_scan_api_retries_missing_stat_without_borrowing_dashboard_data(
    client, monkeypatch, recover
):
    incomplete = [box for box in _sands() if box[1] != "·ATK+27"]
    noise = [_box(3, 479, 134, "DEF+23"), _box(2, 308, 63, "+1")]
    passes = iter([incomplete, _sands() if recover else incomplete])

    def recognize(_card):
        return next(passes) + noise, None

    monkeypatch.setattr(ocr, "_get_ocr_engine", lambda: recognize)
    fixture = Path(__file__).parent / "fixtures" / "artifact_1080p_flower_20.png"
    response = client.post(
        "/api/artifacts/scan",
        json={"image_base64": base64.b64encode(fixture.read_bytes()).decode()},
    )
    history = client.get("/api/artifacts/history").json()
    if recover:
        assert response.status_code == 200
        assert response.json()["level"] == 20
        assert response.json()["substats"][-1]["key"] == "atk"
        assert history["total"] == 1
    else:
        assert response.status_code == 422
        assert "requires at least 4 substats (found 3)" in response.json()["detail"]
        assert history["total"] == 0
