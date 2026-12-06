from hiro.devices.base import DeviceUnavailable
from hiro.devices.scrcpy import PACKAGE, ScrcpyDevice, pack_start_app, package_root_tasks, scrcpy_displays

import pytest


def test_android_display_and_root_task_inventory_is_precise():
    assert scrcpy_displays('DisplayInfo{"scrcpy", displayId 42, ...} DisplayInfo{"other", displayId 3, ...}') == {42}
    text = f"RootTask id=11 displayId=0\n taskId=11: {PACKAGE}/.MainActivity\nRootTask id=20 displayId=0\n taskId=20: {PACKAGE}.other/.Other"
    assert package_root_tasks(text, PACKAGE) == [(11, 0)]
    mixed = f"RootTask id=11 displayId=0\n taskId=11: {PACKAGE}/.MainActivity\n taskId=20: com.other/.Other"
    assert package_root_tasks(mixed, PACKAGE) == [(11, 0)]


def test_running_game_requires_confirmation_and_never_moves_or_kills(monkeypatch):
    dev = ScrcpyDevice(serial="USB-ONE", run=lambda *_: (0, b"", b""))
    monkeypatch.setattr(dev, "_display_ids", lambda: {2, 42})
    monkeypatch.setattr(dev, "_game_tasks", lambda: [(11, 0)])
    monkeypatch.setattr(dev, "_adb", lambda *_args, **_kw: pytest.fail("must not move or kill game"))
    monkeypatch.setattr(dev, "_send_control", lambda data: pytest.fail("must not restart game"))
    with pytest.raises(DeviceUnavailable, match="请先在助手中确认"):
        dev._prepare_game({2})


def test_missing_game_starts_on_ready_scrcpy_display(monkeypatch):
    dev = ScrcpyDevice(serial="USB-ONE", run=lambda *_: (0, b"", b""))
    monkeypatch.setattr(dev, "_display_ids", lambda: {42})
    states = iter([[], [(11, 42)], [(11, 42)]])
    monkeypatch.setattr(dev, "_game_tasks", lambda: next(states))
    monkeypatch.setattr(dev, "_app_running", lambda: False)
    controls = []
    monkeypatch.setattr(dev, "_send_control", controls.append)
    dev._prepare_game(set())
    assert controls == [pack_start_app(PACKAGE)]
    assert "vd_destroy_content=false" in dev._server_args("123")


def test_unknown_task_or_display_does_not_kill_existing_game(monkeypatch):
    dev = ScrcpyDevice(serial="USB-ONE", run=lambda *_: (0, b"", b""))
    monkeypatch.setattr(dev, "_display_ids", lambda: {42})
    monkeypatch.setattr(dev, "_game_tasks", list)
    monkeypatch.setattr(dev, "_app_running", lambda: True)
    monkeypatch.setattr(dev, "close_app", lambda: pytest.fail("must keep existing game"))
    with pytest.raises(DeviceUnavailable, match="请先在助手中确认"):
        dev._prepare_game(set())
    with pytest.raises(DeviceUnavailable, match="不能唯一确认"):
        dev._prepare_game({42})


def test_game_disappearing_after_first_landing_is_not_success(monkeypatch):
    dev = ScrcpyDevice(serial="USB-ONE", run=lambda *_: (0, b"", b""))
    dev.display_id = 42
    states = iter([[(11, 42)], [(11, 42)], []])
    monkeypatch.setattr(dev, "_game_tasks", lambda: next(states))
    with pytest.raises(DeviceUnavailable, match="进入虚拟屏后退出"):
        dev.prepare_app()
