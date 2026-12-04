from hiro.devices import DeviceUnavailable, open_device
from hiro.devices.adb import PACKAGE, AdbDevice, OverlayDisplay, overlay_display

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
def test_matches_localized_names_across_android_dump_formats(suffix):
    info = MANAGER.replace("mPrimaryDisplayDevice=叠加视图 #1", f"mPrimaryDisplayDevice=叠加视图 #1{suffix}")
    assert overlay_display(info, SURFACE) == OverlayDisplay("77", "990")
    with pytest.raises(DeviceUnavailable, match="不会改用手机主屏"):
        overlay_display(info, "")
    with pytest.raises(DeviceUnavailable, match="不会改用手机主屏"):
        overlay_display(info, f"{SURFACE}\n{SURFACE.replace('990', '991')}")


def test_screenshot_and_all_input_are_bound_to_the_selected_overlay(monkeypatch):
    monkeypatch.delenv("HIRO_ADB", raising=False)
    calls = []

    def run(argv, timeout):
        calls.append(argv)
        data = {
            ("-d", "get-serialno"): "usb-unique",
            ("get-state",): "device",
            ("shell", "dumpsys display"): MANAGER,
            ("shell", "dumpsys SurfaceFlinger --display-id"): SURFACE,
            ("shell", "dumpsys window displays"): FOCUS,
        }
        args = tuple(argv[1:] if argv[1] == "-d" else argv[3:])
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
    assert d.serial == "usb-unique"
    assert calls[0] == ["adb", "-d", "get-serialno"]
    assert ["adb", "-s", "usb-unique", "shell", "input -d 77 tap 270 480"] in calls
    assert all(c[-1].startswith("input -d 77 ") for c in calls if c[-1].startswith("input "))
    assert open_device("adb-virtual").virtual
