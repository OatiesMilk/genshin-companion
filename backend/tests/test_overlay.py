import asyncio
import json
from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.routers.ws import WebSocketHub
from app.services import minimap_cv as cv
from app.services import overlay


def test_desktop_overlap_and_docking():
    region = dict(left=-1920, top=100, width=1920, height=1080)
    with pytest.raises(cv.OverlayOverlap):
        cv._check_minimap_clear(region, (-1900, 100, -1400, 700))
    cv._check_minimap_clear(region, (0, 0, 640, 520))
    cv._check_minimap_clear(region, None)
    assert not overlay.overlaps((1, 2, 4, 6), (4, 2, 9, 10))
    assert overlay.dock_rect((0, 0, 1920, 1040), (-800, 90, -200, 600)) == (0, 90, 600, 600)
    assert overlay.dock_rect((0, 0, 1920, 1040), None) == (1264, 504, 1904, 1024)


def test_overlay_settings_offline(tmp_path, monkeypatch):
    settings = Settings(_env_file=None, MOCK_MODE=True, DATABASE_PATH=str(tmp_path / "test.db"))
    assert overlay.OverlayController("test", settings).window is None
    with monkeypatch.context() as m:
        m.setattr(overlay.sys, "platform", "linux")
        assert (
            overlay.OverlayController("test", Settings(_env_file=None, MOCK_MODE=False)).window
            is None
        )
    app = create_app(settings)
    env = app.state.env_file_path = tmp_path / ".env"
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        path = "/api/settings"
        assert client.put(path, json={"overlay_enabled": True}).status_code == 403
        client.headers["X-Genshin-Companion-Action"] = "api"
        assert client.get(path).json()["overlay_hotkey"] == "F10"
        for key in ("F9", "F12", "bogus"):
            assert client.put(path, json={"overlay_hotkey": key}).status_code == 422
        assert client.put(path, json={"overlay_enabled": True}).status_code == 409
        assert not env.exists()
        for value, expected in [(1, 75), (88, 88), (101, 100)]:
            res = client.put(path, json={"overlay_opacity": value, "overlay_hotkey": "F8"})
            assert res.json()["overlay_opacity"] == expected
        assert Settings(_env_file=env).OVERLAY_HOTKEY == "F8"
        assert not client.get("/api/overlay/status").json()["active"]
        legacy = client.put(path, json={"artifact_hotkey": "F8"})
        assert legacy.json()["overlay_hotkey"] == "F9"
        assert client.put(path, json={"overlay_hotkey": "F8"}).status_code == 422


async def test_handle_revalidation_restore_and_rebind(tmp_path, monkeypatch):
    settings = Settings(_env_file=None, MOCK_MODE=False, OVERLAY_ENABLED=True)
    target = overlay.OverlayController("", settings)
    target.path = tmp_path / "dock.json"
    win = target.window = Mock()
    win.api.GetWindowLongW.return_value = 0
    win.api.IsZoomed.return_value = False
    win.api.IsIconic.return_value = False
    win.find.return_value = 42
    win.visible.return_value = True
    win.work_area.return_value = (0, 0, 1920, 1040)
    original = (200, 100, 1800, 1000)
    win.rect.return_value = original
    listener = Mock(side_effect=lambda key, *a, **kw: Mock(hotkey=key, is_registered=True))
    monkeypatch.setattr(overlay, "HotkeyListener", listener)
    target.sync(settings)
    win.position.assert_called_once_with(42, True, (1264, 504, 1904, 1024))
    assert target.listener.hotkey == "F10"
    first = target.listener
    win.rect.return_value = (0, 0, 640, 520)
    await target.toggle()
    win.api.ShowWindow.assert_called_once_with(42, overlay.SW_HIDE)
    assert json.loads(target.path.read_text()) == [0, 0, 640, 520]
    win.visible.return_value = False
    assert target.visible_rect() is None
    await target.toggle()
    win.api.ShowWindow.assert_called_with(42, overlay.SW_SHOWNOACTIVATE)
    target.sync(settings.model_copy(update={"OVERLAY_HOTKEY": "F7"}))
    first.stop.assert_called_once()
    assert target.listener.hotkey == "F7"
    target.close()
    win.position.assert_called_with(42, False, original)
    win.opacity.assert_called_with(42, 100, restore=True)
    target.sync(settings)
    win.find.return_value = None
    win.api.reset_mock()
    await target.toggle()
    target.close()
    win.api.ShowWindow.assert_not_called()


async def test_capture_pauses_without_lost_fix_then_resumes(monkeypatch):
    region = dict(left=0, top=0, width=1920, height=1080)
    capture = Mock(monitors=[region, region])
    capture.grab.return_value = np.zeros((1080, 1920, 4), np.uint8)
    from contextlib import nullcontext

    monkeypatch.setattr(cv.mss, "mss", lambda: nullcontext(capture))
    monkeypatch.setattr(cv, "_find_genshin_client_rect", lambda: None)
    match = Mock(return_value=cv._RawCvMatch(0, 1, 2, 0.98, "teyvat"))
    monkeypatch.setattr(cv, "_match_frame_pure", match)
    box = (0, 0, 640, 520)
    hub = AsyncMock(spec=WebSocketHub)
    tracker = cv.MinimapTrackerService(
        Settings(_env_file=None, MOCK_MODE=False),
        hub,
        cv.ReferenceMap.build_synthetic_atlas(512),
        overlay_rect=lambda: box,
    )
    await tracker.start()
    try:
        async with asyncio.timeout(3):
            while not tracker.status().paused_reason:
                await asyncio.sleep(0.02)
        assert tracker.status().paused_reason == "Paused — overlay overlaps minimap"
        assert not tracker.status().fix_lost
        match.assert_not_called()
        box = None
        async with asyncio.timeout(3):
            while not tracker.status().last_position:
                await asyncio.sleep(0.02)
        assert tracker.status().paused_reason is None
        assert tracker.status().running
    finally:
        await tracker.stop()


def test_tray_session_excludes_tabs_and_other_companions(monkeypatch):
    import tray_launcher

    monkeypatch.setattr(tray_launcher, "_DESKTOP_ID", "123abc")
    classify = tray_launcher._classify_app_window
    assert classify("Chrome_WidgetWin_1", "Genshin Companion [123abc]") == 2
    assert not classify("Chrome_WidgetWin_1", "Genshin Companion [123abc] - Microsoft Edge")
    assert not classify("Chrome_WidgetWin_1", "Genshin Companion [456]")
    assert not classify("MozillaWindowClass", "Genshin Companion [123abc]")
