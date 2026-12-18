import asyncio
import importlib.util
import json
import threading
from contextlib import nullcontext
from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.routers.ws import WebSocketHub
from app.services import dpi, ocr_scorer, overlay
from app.services import minimap_cv as cv
from app.services.hotkey import HotkeyListener


@pytest.fixture
def registrations(monkeypatch):
    busy = set()
    active = {}

    def start(listener):
        key = listener.hotkey
        if key in busy or key in active:
            return False
        active[key] = listener
        listener._registered = True
        return True

    def stop(listener):
        if listener.is_registered:
            assert active.pop(listener.hotkey) is listener
            listener._registered = False

    monkeypatch.setattr(HotkeyListener, "start", start)
    monkeypatch.setattr(HotkeyListener, "stop", stop)
    return busy, active


def test_transactional_hotkeys(tmp_path, registrations):
    busy, active = registrations
    settings = Settings(_env_file=None, MOCK_MODE=False, DATABASE_PATH=str(tmp_path / "test.db"))
    app = create_app(settings, enable_hotkey=True)
    env = app.state.env_file_path = tmp_path / ".env"
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        client.headers["X-Genshin-Companion-Action"] = "api"
        target = app.state.overlay
        target.path = tmp_path / "dock.json"
        win = target.window = Mock()
        win.find.return_value = 42
        win.api.GetWindowLongW.return_value = 0
        win.api.IsZoomed.return_value = win.api.IsIconic.return_value = False
        win.rect.return_value = win.work_area.return_value = (0, 0, 1920, 1080)

        def save(**fields):
            return client.put("/api/settings", json=fields)

        assert save(overlay_enabled=True).status_code == 200
        old = app.state.settings
        contents = env.read_bytes()
        previous = active.copy()
        scan = active["F9"]._on_hotkey
        busy.add("F8")
        for fields in [dict(artifact_hotkey="F8"), dict(artifact_hotkey="F7", overlay_hotkey="F8")]:
            response = save(**fields, overlay_opacity=81)
            assert response.status_code == 409 and "F8" in response.json()["detail"]
            assert env.read_bytes() == contents and app.state.settings is old
            assert active == previous
            assert app.state.hotkey_listener is active["F9"]
            assert target.listener is active["F10"] and target.active
            assert active["F9"]._on_hotkey == scan
            assert active["F10"]._on_hotkey == target.toggle

        busy.clear()
        assert save(artifact_hotkey="F8").status_code == 200
        assert Settings(_env_file=env).ARTIFACT_HOTKEY == "F8"
        active["F8"].stop()
        assert save(artifact_hotkey="F8").status_code == 200
        assert active["F8"].is_registered
        assert save(artifact_hotkey="F9").status_code == 200
        previous = active.copy()
        assert save(artifact_hotkey="F10", overlay_hotkey="F9").status_code == 200
        assert active == previous
        assert app.state.hotkey_listener is active["F10"]
        assert target.listener is active["F9"]
        assert active["F10"]._on_hotkey == scan
        assert active["F9"]._on_hotkey == target.toggle
        persisted = Settings(_env_file=env)
        assert (persisted.ARTIFACT_HOTKEY, persisted.OVERLAY_HOTKEY) == ("F10", "F9")
    assert not active


def test_desktop_overlap_and_docking():
    region = dict(left=-1920, top=100, width=1920, height=1080)
    with pytest.raises(cv.OverlayOverlap):
        cv._check_minimap_clear(region, (-1900, 100, -1400, 700))
    cv._check_minimap_clear(region, (0, 0, 640, 520))
    cv._check_minimap_clear(region, None)
    assert not overlay.overlaps((1, 2, 4, 6), (4, 2, 9, 10))
    assert overlay.dock_rect((0, 0, 1920, 1040), (-800, 90, -200, 600)) == (0, 90, 600, 600)
    assert overlay.dock_rect((0, 0, 1920, 1040), None) == (1264, 504, 1904, 1024)


async def test_physical_dock_across_first_capture_and_restart(tmp_path, monkeypatch, registrations):
    context = threading.local()
    api = Mock()
    api.SetProcessDpiAwarenessContext.return_value = 0

    def set_context(value):
        context.physical = value == dpi.PER_MONITOR_V2
        return -1

    api.SetThreadDpiAwarenessContext.side_effect = set_context
    monkeypatch.setattr(dpi, "_user32", lambda: api)
    monkeypatch.setattr(dpi.sys, "platform", "win32")
    dpi.initialize()
    api.SetProcessDpiAwarenessContext.assert_called_once_with(dpi.PER_MONITOR_V2)
    assert context.physical

    original = (-1800, 120, -300, 1020)
    physical = original
    dock = (-900, 180, -240, 720)
    region = dict(left=-1920, top=0, width=1920, height=1080)
    settings = Settings(_env_file=None, MOCK_MODE=False, OVERLAY_ENABLED=True)
    win = object.__new__(overlay.CompanionWindow)
    win.api, win.title = api, "Genshin Companion [1234567890abcdef]"
    api.FindWindowW.return_value = 42
    api.GetWindow.return_value = api.GetWindowLongW.return_value = 0
    api.IsZoomed.return_value = api.IsIconic.return_value = False
    api.IsWindowVisible.return_value = True
    win.work_area = lambda _: (-1920, 0, 0, 1040)

    def read_rect(handle, ptr):
        scale = 1 if context.physical else 1.5
        box = ptr._obj
        box.left, box.top, box.right, box.bottom = (round(x / scale) for x in physical)
        return True

    def move(handle, order, x, y, width, height, flags):
        nonlocal physical
        scale = 1 if context.physical else 1.5
        physical = tuple(round(v * scale) for v in (x, y, x + width, y + height))
        return True

    api.GetWindowRect.side_effect = read_rect
    api.SetWindowPos.side_effect = move
    monkeypatch.setattr(overlay, "CompanionWindow", lambda _: win)
    monkeypatch.setattr(overlay, "get_user_data_dir", lambda: tmp_path)
    path = tmp_path / "overlay-rect.json"
    path.write_text(json.dumps([-1200, 80, -200, 680]))
    capture = Mock(monitors=[region, region])
    capture.grab.return_value = np.zeros((8, 8, 4), np.uint8)
    contexts = []

    def open_mss():
        contexts.append(getattr(context, "physical", False))
        return nullcontext(capture)

    def worker(fn, *args):
        context.physical = False
        return fn(1, *args)

    monkeypatch.setattr(cv.mss, "mss", open_mss)
    monkeypatch.setattr(cv, "_find_genshin_client_rect", lambda: None)
    context.physical = False
    controller = overlay.OverlayController("session", settings)
    assert controller.saved is None
    controller.sync(settings)
    assert controller.original == original
    physical = dock
    await asyncio.to_thread(worker, cv.capture_minimap_monitor_frame, controller.visible_rect)
    await asyncio.to_thread(worker, ocr_scorer.capture_monitor_frame)
    assert contexts == [True, True]
    physical = (-1900, 0, -1300, 520)
    with pytest.raises(cv.OverlayOverlap):
        await asyncio.to_thread(worker, cv.capture_minimap_monitor_frame, controller.visible_rect)
    assert capture.grab.call_count == 2
    physical = dock
    controller.sync(settings.model_copy(update={"OVERLAY_ENABLED": False}))
    assert physical == original
    saved = path.read_bytes()
    context.physical = False
    restarted = overlay.OverlayController("restart", settings)
    assert restarted.saved == dock
    restarted.sync(settings)
    assert physical == dock
    restarted.close()
    assert physical == original and path.read_bytes() == saved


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
    assert json.loads(target.path.read_text()) == {
        "version": 1, "physical_rect": [0, 0, 640, 520]
    }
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


@pytest.mark.parametrize("closed", [False, True])
def test_second_launcher_activates_only_owner_session(tmp_path, monkeypatch, registrations, closed):
    import tray_launcher as owner

    spec = importlib.util.spec_from_file_location("shortcut", owner.__file__)
    shortcut = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shortcut)
    monkeypatch.delenv("GENSHIN_COMPANION_NO_BROWSER", raising=False)
    monkeypatch.setattr(owner, "_DESKTOP_ID", "")
    monkeypatch.setattr(shortcut, "_is_server_healthy", lambda: True)
    monkeypatch.setattr(shortcut, "_configure_headless_logging", lambda: None)
    monkeypatch.setattr(shortcut, "is_frozen", lambda: True)
    monkeypatch.setattr(shortcut, "open_app_window", Mock(side_effect=AssertionError))
    monkeypatch.setattr(shortcut, "focus_existing_app_window", Mock(side_effect=AssertionError))
    monkeypatch.setattr(owner, "_find_chromium_browser", lambda: "msedge.exe")
    monkeypatch.setattr(owner, "_window_open_lock", lambda port: nullcontext(True))
    monkeypatch.setattr(owner.webbrowser, "open", Mock(side_effect=AssertionError))
    monkeypatch.setattr(overlay, "get_user_data_dir", lambda: tmp_path)
    settings = Settings(
        _env_file=None, MOCK_MODE=False, OVERLAY_ENABLED=True, DATABASE_PATH=str(tmp_path / "d.db")
    )
    app = create_app(settings)
    owner._register_desktop_owner(app.state)
    token = app.state.desktop_id
    title = f"Genshin Companion [{token}]"
    windows = {
        1: "Genshin Companion",
        2: "Genshin Companion [ffffffffffffffff]",
        3: title + " - Microsoft Edge",
        4: title,
    }
    visible = set(windows)
    api = Mock()
    api.IsIconic.return_value = api.IsZoomed.return_value = False
    api.GetWindow.return_value = api.GetWindowLongW.return_value = 0
    api.IsWindowVisible.side_effect = visible.__contains__
    api.GetWindowTextLengthW.side_effect = lambda h: len(windows[h])

    def fill(buf, value):
        buf.value = value
        return len(value)

    api.GetClassNameW.side_effect = lambda h, buf, size: fill(buf, "Chrome_WidgetWin_1")
    api.GetWindowTextW.side_effect = lambda h, buf, size: fill(buf, windows[h])
    api.EnumWindows.side_effect = lambda cb, _: all(cb(h, 0) for h in windows)
    api.ShowWindow.side_effect = lambda h, mode: visible.add(h) if mode else visible.discard(h)
    monkeypatch.setattr(owner, "_create_user32_client", lambda: (api, lambda cb: cb))
    win = Mock(api=api)
    win.find.side_effect = lambda: next((h for h, t in windows.items() if t == title), None)
    win.visible.side_effect = visible.__contains__
    win.rect.return_value = win.work_area.return_value = (0, 0, 1920, 1080)
    monkeypatch.setattr(overlay, "CompanionWindow", lambda _: win)
    launches = []

    def launch(args, **kwargs):
        launches.append(args[1])
        windows[5] = title
        visible.add(5)

    monkeypatch.setattr(owner.subprocess, "Popen", launch)
    with TestClient(app, base_url=owner.APP_URL) as client:
        path = "/api/desktop/activate"
        target = app.state.overlay
        assert client.post(path).status_code == 403
        assert client.post(
            path, headers={"X-Genshin-Companion-Action": "api", "Origin": "https://example.org"}
        ).status_code == 403
        assert target.handle == 4
        client.portal.call(target.toggle)
        assert 4 not in visible
        if closed:
            del windows[4]

        def post(url, *, headers, **kwargs):
            assert url == owner.APP_URL + path
            return client.post(url, headers=headers)

        monkeypatch.setattr(shortcut.httpx, "post", post)
        assert not shortcut._DESKTOP_ID and shortcut.main() == 0
        assert shortcut.main() == 0
        managed = 5 if closed else 4
        assert launches == ([f"--app={owner.APP_URL}/#desktop={token}"] if closed else [])
        assert visible == {1, 2, 3, managed}
        assert target.handle == managed and target.listener.is_registered
        client.portal.call(target.listener._on_hotkey)
        assert visible == {1, 2, 3}
        client.portal.call(target.listener._on_hotkey)
        assert visible == {1, 2, 3, managed}
        assert {call.args[0] for call in api.SetForegroundWindow.call_args_list} == {managed}
        assert all(call.args[0] in {4, 5} for call in api.ShowWindow.call_args_list)
