from unittest.mock import Mock

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.routers.ws import WebSocketHub
from app.services import hdr, minimap_cv, ocr_scorer


def test_advanced_color_uses_matching_source_and_target(monkeypatch):
    class Displays:
        def GetDisplayConfigBufferSizes(self, flags, n, m):
            n._obj.value = m._obj.value = 2
            return 0

        def QueryDisplayConfig(self, flags, n, paths, m, modes, topology):
            for i in range(2):
                paths[i].source.mode = i
                paths[i].target.id = i + 70
                modes[i].kind = 1
                modes[i].left = i * 1920
                modes[i].width, modes[i].height = 1920, 1080
            return 0

        def DisplayConfigGetDeviceInfo(self, packet):
            info = packet._obj
            assert info.kind == 9 and info.size == 32
            info.flags = 3 if info.id == 71 else 1
            return 0

    monkeypatch.setattr(hdr.ct, "WinDLL", lambda _: Displays(), raising=False)
    assert hdr._query_color(2400, 300)
    assert not hdr._query_color(300, 300)
    assert not hdr._query_color(-300, 300)


def test_auto_targets_capture_center_and_caches(monkeypatch):
    hdr._detect.cache_clear()
    query = Mock(return_value=True)
    monkeypatch.setattr(hdr, "_query_color", query)
    monkeypatch.setattr(
        minimap_cv,
        "_find_genshin_client_rect",
        lambda: dict(left=-1920, top=0, width=1920, height=1080),
    )
    monkeypatch.setattr(hdr.sys, "platform", "win32")
    assert hdr.active("auto", 2) and hdr.active("auto", 2)
    query.assert_called_once_with(-960, 540)
    assert hdr.active("on", 1)
    assert not hdr.active("off", 2)
    query.side_effect = OSError()
    assert not hdr.active("auto", 3)
    monkeypatch.setattr(hdr.sys, "platform", "linux")
    assert not hdr.active("auto", 2)
    hdr._detect.cache_clear()


def test_washed_out_map_and_f9_inputs(monkeypatch):
    settings = Settings(_env_file=None, MOCK_MODE=False, HDR_MODE="on")
    ref = minimap_cv.ReferenceMap.build_synthetic_atlas(512)
    frame = np.full((1080, 1920, 3), 160, np.uint8)
    frame[:, ::14] = 213
    cv2.putText(
        frame, "CRIT Rate +3.9%", (1300, 600), cv2.FONT_HERSHEY_SIMPLEX, 1, (230, 230, 230), 2
    )
    assert hdr.compensate(frame, "off", 1) is frame
    monkeypatch.setattr(hdr, "_detect", lambda *_: False)
    assert hdr.compensate(frame, "auto", 1) is frame
    matcher = Mock(return_value=(0, 0, 0.95))
    monkeypatch.setattr(minimap_cv, "match_minimap_to_world", matcher)
    tracker = minimap_cv.MinimapTrackerService(settings, WebSocketHub(), ref)
    tracker.process_frame(frame)
    assert matcher.call_args.args[0].std() > 2 * minimap_cv.crop_minimap_from_frame(frame).std()
    monkeypatch.setattr(ocr_scorer, "capture_monitor_frame", lambda _: frame)
    service = ocr_scorer.ArtifactService(settings)
    prepared = service.prepare_scan_input_sync()
    assert prepared.frame_bgr.std() > 2 * frame.std()
    assert prepared.frame_bgr.max() < 255
    assert service.prepare_scan_input_sync().frame_bgr.dtype == np.uint8


def test_settings_persist_and_apply(tmp_path):
    env = tmp_path / ".env"
    app = create_app(Settings(_env_file=None, MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "db")))
    app.state.env_file_path = env
    with TestClient(
        app, base_url="http://127.0.0.1:8000", headers={"X-Genshin-Companion-Action": "api"}
    ) as client:
        assert client.get("/api/settings").json()["hdr_mode"] == "auto"
        for mode in ["on", "off", "auto"]:
            response = client.put("/api/settings", json={"hdr_mode": mode})
            assert response.json()["hdr_mode"] == mode
            assert mode == Settings(_env_file=env).HDR_MODE
            assert mode == app.state.tracker_service.settings.HDR_MODE
            assert mode == app.state.artifact_service.settings.HDR_MODE
        assert client.put("/api/settings", json={"hdr_mode": "yes"}).status_code == 422
