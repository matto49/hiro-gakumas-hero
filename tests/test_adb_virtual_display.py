from hiro.devices import DeviceUnavailable, open_device
from hiro.devices.adb import PACKAGE, AdbDevice, OverlayDisplay, overlay_display, parse_online_devices

import pytest
from test_devices import raw_screencap

SURFACE = 'Display 990 (Virtual display): displayName="叠加视图 #1"'
FOCUS = (
    f"Display: mDisplayId=0 (organized)\n  mCurrentFocus=Window{{a u0 launcher/.Home}}\n"
    f"  mInputMethodWindow=null  Display: mDisplayId=77 (organized)\n  mCurrentFocus=Window{{b u0 {PACKAGE}/.Game}}"
)
MANAGER = (
    '  DisplayDeviceInfo{"叠加视图 #1": uniqueId="overlay:1", 720 x 1280}\n'
    "  Display 0:\n    mPrimaryDisplayDevice=内置屏幕\n"
    "  Display 77:\n    mPrimaryDisplayDevice=叠加视图 #1\n"
)


@pytest.mark.parametrize("suffix", ["", "(overlay:1)"])
def test_overlay_display_matches_localized_and_display_info_formats(suffix):
    info = MANAGER.replace("mPrimaryDisplayDevice=叠加视图 #1", f"mPrimaryDisplayDevice=叠加视图 #1{suffix}")
    assert overlay_display(info, SURFACE) == OverlayDisplay("77", "990")

    alt_manager = '    DisplayInfo{"Overlay #1", displayId 12, uniqueId "overlay:1"}'
    alt_surface = 'Display 4096 (display 12): displayName="Overlay #1"'
    assert overlay_display(alt_manager, alt_surface) == OverlayDisplay("12", "4096")

    with pytest.raises(DeviceUnavailable):
        overlay_display(info, "")
    with pytest.raises(DeviceUnavailable):
        overlay_display(info, f"{SURFACE}\n{SURFACE.replace('990', '991')}")


def test_parse_online_devices_supports_usb_and_wireless():
    out = "List of devices attached\n192.168.1.10:5555\tdevice\nemulator-5554\toffline\nABC123\tunauthorized\n"
    assert parse_online_devices(out) == ["192.168.1.10:5555"]


def test_screenshot_and_input_bind_to_overlay_and_auto_select_single_device(monkeypatch):
    monkeypatch.delenv("HIRO_ADB", raising=False)
    calls = []

    def run(argv, timeout):
        calls.append(argv)
        args = tuple(argv[1:] if argv[1] == "devices" else argv[3:])
        data = {
            ("devices",): "List of devices attached\n192.168.1.10:5555\tdevice\n",
            ("get-state",): "device",
            ("shell", "dumpsys display"): MANAGER,
            ("shell", "dumpsys SurfaceFlinger --display-id"): SURFACE,
            ("shell", "dumpsys window displays"): FOCUS,
        }
        if argv[1] == "connect":
            return 0, b"already connected to 192.168.1.10:5555", b""
        if args == ("exec-out", "screencap", "-d", "990"):
            return 0, raw_screencap(540, 960), b""
        return 0, data.get(args, "").encode(), b""

    d = AdbDevice(adb="adb", virtual=True, run=run)
    with pytest.raises(DeviceUnavailable):
        d.tap(360, 640)
    assert not calls
    d.connect()
    d.tap(360, 640)
    d.swipe(360, 800, 360, 500, hold=0.2)
    d.type_text("Hiro 4")
    d.backspace(1)
    assert d.serial == "192.168.1.10:5555"
    assert calls[0] == ["adb", "devices"]
    assert ["adb", "-s", "192.168.1.10:5555", "shell", "input -d 77 tap 270 480"] in calls
    assert all(c[-1].startswith("input -d 77 ") for c in calls if c[-1].startswith("input "))
    assert open_device("adb-virtual").virtual


@pytest.mark.parametrize("current_setting", ["", "null"])
def test_prepare_virtual_display_creates_overlay_and_starts_game(monkeypatch, current_setting):
    monkeypatch.setenv("HIRO_ANDROID_OVERLAY", "1080x1920/480")
    created = False
    started = False
    calls = []

    def run(argv, timeout):
        nonlocal created, started
        calls.append(argv)
        args = tuple(argv[3:])
        if args == ("get-state",):
            return 0, b"device", b""
        if args == ("shell", "settings get global overlay_display_devices"):
            return 0, current_setting.encode(), b""
        if args == ("shell", "settings put global overlay_display_devices 1080x1920/480"):
            created = True
            return 0, b"", b""
        if args == ("shell", "dumpsys display"):
            return 0, (MANAGER if created else "").encode(), b""
        if args == ("shell", "dumpsys SurfaceFlinger --display-id"):
            return 0, (SURFACE if created else "").encode(), b""
        if args == ("shell", "dumpsys window displays"):
            return 0, (FOCUS if started else "").encode(), b""
        if args == ("shell", f"cmd package resolve-activity --brief {PACKAGE}"):
            return 0, f"priority=0\n{PACKAGE}/.Game\n".encode(), b""
        if args == ("shell", f"am start -W --display 77 -n {PACKAGE}/.Game"):
            started = True
            return 0, b"Status: ok", b""
        if args == ("exec-out", "screencap", "-d", "990"):
            assert started
            return 0, raw_screencap(1080, 1920), b""
        return 0, b"", b""

    d = AdbDevice("dev-1", adb="adb", virtual=True, run=run)
    d.prepare_virtual_display()
    assert d.display == OverlayDisplay("77", "990")
    assert ["adb", "-s", "dev-1", "shell", "settings put global overlay_display_devices 1080x1920/480"] in calls
