"""Explicitly prepare the virtual Android game display before starting Hiro."""

from .adb import AdbDevice
from .base import DeviceError


def main() -> int:
    device = AdbDevice(virtual=True)
    try:
        device.prepare_virtual_display()
    except DeviceError as exc:
        print(f"Android 虚拟屏未就绪：{exc}")
        return 1
    print("游戏已在 Android 虚拟屏，使用 HIRO_DEVICE=adb-virtual 启动初星助手。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
