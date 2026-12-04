"""MuMu / 雷电 / 真机等安卓设备：直接调 adb 命令（不经 KAA），设备统一接口的实现。

    HIRO_ADB             adb 地址 ip:port（缺省 127.0.0.1:5555；MuMu 12 一般是 127.0.0.1:16384），也可以是设备序列号
    HIRO_ADB_PATH        adb 可执行文件（缺省 PATH 里的 adb）
    HIRO_ANDROID_OVERLAY adb-virtual 创建虚拟屏时的参数（缺省 720x1280/320）

- 截图：`adb exec-out screencap`（不压 PNG，原始 RGBA，比 `-p` 快），头 12 字节（宽、高、格式；安卓 12 起多 4 字节
  色彩空间），转成 BGR 再拉伸到逻辑分辨率。
- 点击：`input tap`。滑动：hold = 0 用 `input swipe … 毫秒`；hold > 0 用一条 shell 串起
  `input motionevent DOWN / MOVE / UP`（安卓 10 起），中间 `sleep hold`，到终点停住再松手，列表不带惯性。
  每条 input 命令要起一次进程（约 0.1 秒），所以 MOVE 只发几个点。
- 虚拟屏（`adb-virtual`）：通过 `dumpsys display` 与 `dumpsys SurfaceFlinger --display-id` 配对逻辑显示 ID 与
  SurfaceFlinger 显示 ID，截图与输入均附带 `-d`。
- 失败：设备掉线 / 找不到抛 DeviceGone（地址是 ip:port 时先 adb connect 重连一次再试）；格式不对、命令出错抛 DeviceUnavailable。
- alive()：`dumpsys window` 的 mCurrentFocus 是不是学マス的包名。
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import struct
import subprocess
import time
from dataclasses import dataclass

import numpy as np

from .base import PORTRAIT, DeviceError, DeviceGone, DeviceUnavailable, LogicalScreen, settled_frame

logger = logging.getLogger(__name__)

PACKAGE = "com.bandainamcoent.idolmaster_gakuen"
DEFAULT_SERIAL = "127.0.0.1:5555"
DEFAULT_OVERLAY = f"{PORTRAIT[0]}x{PORTRAIT[1]}/320"
GONE_WORDS = ("offline", "not found", "no devices", "unauthorized", "closed", "cannot connect", "failed to connect")


def focus_package(text: str) -> str | None:
    """「mCurrentFocus=Window{… u0 包名/Activity}」→ 包名（和 hiro.loop.game_app 同一写法）。"""
    m = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([\w.]+)/", text or "")
    return m.group(1) if m else None


def parse_screencap(data: bytes) -> np.ndarray:
    """`screencap` 的原始输出 → BGR。头是 宽、高、格式（小端 uint32），安卓 12 起再多一个色彩空间。"""
    if len(data) < 12:
        raise DeviceUnavailable(f"screencap 输出太短（{len(data)} 字节）")
    w, h, fmt = struct.unpack("<III", data[:12])
    n = w * h * 4
    header = len(data) - n
    if w <= 0 or h <= 0 or header not in (12, 16) or fmt not in (1, 2):  # 1 RGBA_8888，2 RGBX_8888
        raise DeviceUnavailable(f"screencap 格式不认识：{w}x{h} 格式 {fmt}，头 {header} 字节")
    rgba = np.frombuffer(data, np.uint8, count=n, offset=header).reshape(h, w, 4)
    return np.ascontiguousarray(rgba[:, :, 2::-1])  # RGBA → BGR


@dataclass(frozen=True)
class OverlayDisplay:
    logical: str  # Android input / ActivityManager 使用的逻辑显示 ID
    surface: str  # SurfaceFlinger screencap -d 使用的显示 ID


def parse_online_devices(text: str) -> list[str]:
    """解析 `adb devices` 输出中状态为 device 的序列号列表（兼容 USB 与无线调试）。"""
    out = []
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[1] == "device":
            out.append(parts[0])
    return out


def overlay_display(manager: str, compositor: str) -> OverlayDisplay:
    """按显示名把 dumpsys display 的逻辑显示 ID 与 SurfaceFlinger 的显示 ID 配对。"""
    names = set(re.findall(r'DisplayDeviceInfo\{"([^"]+)":\s*uniqueId="overlay:\d+"', manager))
    found: dict[str, str] = {}
    current_logical: str | None = None
    for line in manager.splitlines():
        if m := re.match(r"^\s+Display (\d+):", line):
            current_logical = None if m.group(1) == "0" else m.group(1)
        elif current_logical is not None and (m := re.match(r"^\s+mPrimaryDisplayDevice=(.+)$", line)):
            name, suffix = re.subn(r"\(overlay:\d+\)$", "", m.group(1).strip())
            if suffix or name in names:
                found[current_logical] = name
            current_logical = None
        elif line and not line[0].isspace():
            current_logical = None
    for name, logical in re.findall(
        r'DisplayInfo\{"([^"]+)",\s*displayId\s+([1-9]\d*),[^\n]*uniqueId\s+"overlay:\d+"',
        manager,
    ):
        found.setdefault(logical, name)
    if len(found) == 1:
        logical, name = next(iter(found.items()))
        surfaces = re.findall(rf'^Display (\d+)\b[^\n]*displayName="{re.escape(name)}"', compositor, re.M)
        if len(surfaces) == 1:
            return OverlayDisplay(logical, surfaces[0])
    raise DeviceUnavailable("找不到唯一的 Android 虚拟屏（无法配对输入与截图显示 ID），请先运行 hiro-android-display")


def display_focus(text: str, logical: str) -> str | None:
    """提取指定逻辑显示上的前台包名（兼容同一行拼接下一块 Display 头部的输出格式）。"""
    m = re.search(rf"\bDisplay: mDisplayId={logical}\b(.*?)(?=\bDisplay: mDisplayId=|\Z)", text, re.S)
    return focus_package(m[1]) if m else None


class AdbDevice:
    """设备统一接口：安卓设备 / 模拟器（adb）。"""

    name = "adb"

    def __init__(
        self,
        serial: str | None = None,
        *,
        adb: str | None = None,
        package: str = PACKAGE,
        virtual: bool = False,
        run=None,
    ):
        self.serial = serial or os.environ.get("HIRO_ADB") or ("" if virtual else DEFAULT_SERIAL)
        self.virtual = virtual
        self.display: OverlayDisplay | None = None
        self.adb = adb or os.environ.get("HIRO_ADB_PATH") or shutil.which("adb") or "adb"
        self.package = package
        self._run = run or self._subprocess  # 测试注入：run(argv, timeout) -> (returncode, stdout, stderr)
        self.screen = LogicalScreen()

    @property
    def orientation(self) -> str:
        return self.screen.orientation

    @staticmethod
    def _subprocess(argv, timeout):
        try:
            p = subprocess.run(argv, capture_output=True, timeout=timeout, check=False)
        except FileNotFoundError as e:
            raise DeviceUnavailable(f"找不到 adb：{argv[0]}（装 platform-tools，或设 HIRO_ADB_PATH）") from e
        except subprocess.TimeoutExpired as e:
            raise DeviceGone(f"adb 超时（{timeout}s）：{' '.join(argv[3:])}") from e
        return p.returncode, p.stdout, p.stderr

    def _networked(self) -> bool:
        return ":" in self.serial

    def _reconnect(self) -> None:
        if self._networked():
            self._run([self.adb, "connect", self.serial], 10)

    def _cmd(self, *args: str, timeout: float = 15.0) -> bytes:
        """跑一条 adb 命令；掉线时（地址是 ip:port）先 adb connect 一次再试。"""
        if not self.serial:
            raise DeviceUnavailable("尚未选择 Android 设备")
        argv = [self.adb, "-s", self.serial, *args]
        for attempt in (0, 1):
            code, out, err = self._run(argv, timeout)
            if code == 0:
                return out
            text = (err or b"").decode("utf-8", "replace").strip().lower()
            gone = any(w in text for w in GONE_WORDS)
            if gone and attempt == 0 and self._networked():
                self._reconnect()
                continue
            if gone:
                raise DeviceGone(f"adb 设备 {self.serial} 不在了：{text[:200]}")
            raise DeviceUnavailable(f"adb {' '.join(args)[:80]} 失败（{code}）：{text[:200]}")
        raise DeviceGone(f"adb 设备 {self.serial} 重连后还是不行")

    # -- 连接
    def _check_connection(self) -> None:
        if not self.serial:
            code, out, _ = self._run([self.adb, "devices"], 10)
            online = parse_online_devices(out.decode("utf-8", "replace")) if code == 0 else []
            if len(online) != 1:
                raise DeviceUnavailable("请连接并授权一台安卓设备；连接多台时请用 HIRO_ADB 指定序列号")
            self.serial = online[0]
        if self._networked():
            code, out, err = self._run([self.adb, "connect", self.serial], 10)
            text = ((out or b"") + (err or b"")).decode("utf-8", "replace").lower()
            if code != 0 or ("connected" not in text and "already" not in text):
                raise DeviceUnavailable(f"adb connect {self.serial} 失败：{text.strip()[:200]}")
        code, out, err = self._run([self.adb, "-s", self.serial, "get-state"], 10)
        state = (out or b"").decode("utf-8", "replace").strip()
        if code != 0 or state != "device":
            raise DeviceUnavailable(
                f"adb 设备 {self.serial} 状态 {state or (err or b'').decode('utf-8', 'replace').strip()}"
            )

    def _discover_display(self) -> OverlayDisplay:
        return overlay_display(self.shell("dumpsys display"), self.shell("dumpsys SurfaceFlinger --display-id"))

    def _require_display(self) -> OverlayDisplay:
        if self.display is None:
            raise DeviceUnavailable("尚未连接 Android 虚拟屏")
        return self.display

    def connect(self) -> None:
        self._check_connection()
        if self.virtual:
            self.display = self._discover_display()
            if not self.alive():
                raise DeviceUnavailable("游戏未在 Android 虚拟屏前台；请解锁并先运行 hiro-android-display")
        self.screenshot()

    def prepare_virtual_display(self) -> None:
        """创建（或复用）辅助显示并在该显示上启动游戏。"""
        self._check_connection()
        current = self.shell("settings get global overlay_display_devices").strip()
        if not current or current == "null":
            spec = (os.environ.get("HIRO_ANDROID_OVERLAY") or DEFAULT_OVERLAY).strip()
            if not re.fullmatch(r"\d+x\d+/\d+", spec):
                raise DeviceUnavailable(f"HIRO_ANDROID_OVERLAY 格式应为 宽x高/DPI（如 {DEFAULT_OVERLAY}）：{spec!r}")
            self.shell(f"settings put global overlay_display_devices {spec}")
            deadline = time.monotonic() + 10
            while True:
                try:
                    self.display = self._discover_display()
                    break
                except DeviceUnavailable:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.4)
        else:
            self.display = self._discover_display()
        # 部分系统默认将叠加显示固定为竖屏，尝试解除锁定以允许 LIVE 横屏；不支持该命令的设备跳过即可
        logical = self._require_display().logical
        try:
            self.shell(f"wm fixed-to-user-rotation -d {logical} disabled")
            if self.shell(f"wm fixed-to-user-rotation -d {logical}").strip() != "disabled":
                logger.warning("虚拟屏 %s 未确认解除固定旋转，将继续启动游戏", logical)
        except DeviceError as exc:
            logger.warning("无法调整虚拟屏 %s 旋转设置（%s），将继续启动游戏", logical, exc)
        if not self.alive():
            lines = [
                ln.strip()
                for ln in self.shell(f"cmd package resolve-activity --brief {self.package}").splitlines()
                if ln.strip()
            ]
            activity = lines[-1] if lines else ""
            if not activity.startswith(f"{self.package}/"):
                raise DeviceUnavailable(f"找不到游戏的启动 Activity：{activity!r}")
            self.shell(f"am start -W --display {self.display.logical} -n {activity}", timeout=30)
            deadline = time.monotonic() + 15
            while not self.alive():
                if time.monotonic() >= deadline:
                    raise DeviceUnavailable("游戏未在虚拟屏启动，请解锁设备后重试")
                time.sleep(0.4)
        self.screenshot()

    def restart_after_settlement(self) -> None:
        """结果已保存后重开虚拟屏上的游戏，清掉 LIVE 后粘住的横屏请求。"""
        self._require_display()
        self.shell(f"am force-stop {self.package}")
        self.prepare_virtual_display()

    def close(self) -> None:
        pass  # 不 adb disconnect：别的程序可能也在用这台设备

    def shell(self, cmd: str, *, timeout: float = 15.0) -> str:
        """可选方法（不在统一接口里）：跑一条 adb shell 命令，返回输出文本。
        只给一个调用方用：hiro.loop.game_app 的 foreground(shell) / relaunch(shell)（查前台应用、闪退后拉起游戏）。"""
        return self._cmd("shell", cmd, timeout=timeout).decode("utf-8", "replace")

    def alive(self) -> bool:
        try:
            if self.virtual:
                logical = self._require_display().logical
                return display_focus(self.shell("dumpsys window displays"), logical) == self.package
            return focus_package(self.shell("dumpsys window | grep mCurrentFocus")) == self.package
        except (DeviceGone, DeviceUnavailable):
            return False

    @property
    def _input(self) -> str:
        return f"input -d {self._require_display().logical}" if self.virtual else "input"

    # -- 打字（可选方法，只给编成改名用）。adb 的 input text 只认 ASCII；空格写成 %s。没在模拟器上实机试过
    def type_text(self, text: str) -> None:
        if any(not (ch.isascii() and (ch.isalnum() or ch in " ._-")) for ch in text):
            raise ValueError(f"只能打英文、数字、空格和 . _ -：{text!r}")
        self._cmd("shell", f"{self._input} text " + text.replace(" ", "%s"))

    def backspace(self, n: int = 1) -> None:
        if n > 0:
            self._cmd("shell", f"{self._input} keyevent " + " ".join(["67"] * n))  # KEYCODE_DEL

    def finish_text_input(self) -> None:
        """提交当前显示上的安卓输入框，露出被输入法挡住的游戏按钮。"""
        target = self._require_display().logical if self.virtual else "0"
        state = self.shell("dumpsys input_method")
        if not re.search(r"\bmInputShown=true\b", state):
            return
        has_display_field = "mSelfReportedDisplayId=" in state
        matched = re.search(rf"mCurClient=ClientState\{{[^\r\n]*\bmSelfReportedDisplayId={target}\b", state)
        if matched or (not self.virtual and not has_display_field):
            self._cmd("shell", f"{self._input} keyevent 66")  # KEYCODE_ENTER：完成原生编辑，不确认游戏改名

    # -- 截图 / 输入
    def screenshot(self) -> np.ndarray:
        """截图 → 逻辑分辨率；进 LIVE 横竖屏切换时重截（base.settled_frame）。"""
        target = ("-d", self._require_display().surface) if self.virtual else ()
        return settled_frame(lambda: parse_screencap(self._cmd("exec-out", "screencap", *target)), self.screen)

    def _native(self, x: float, y: float) -> tuple[int, int]:
        if self.screen.native is None:
            self.screenshot()
        return self.screen.to_native(x, y)

    def tap(self, x: int, y: int) -> None:
        nx, ny = self._native(x, y)
        self._cmd("shell", f"{self._input} tap {nx} {ny}")

    def swipe(self, x1: int, y1: int, x2: int, y2: int, *, duration: float = 0.3, hold: float = 0.0) -> None:
        a1, b1 = self._native(x1, y1)
        a2, b2 = self.screen.to_native(x2, y2)
        duration = duration if duration and duration > 0 else 0.3
        if hold <= 0:
            self._cmd("shell", f"{self._input} swipe {a1} {b1} {a2} {b2} {max(1, round(duration * 1000))}")
            return
        steps = max(2, min(8, round(duration / 0.1)))
        parts = [f"{self._input} motionevent DOWN {a1} {b1}"]
        for i in range(1, steps + 1):
            t = i / steps
            parts.append(f"{self._input} motionevent MOVE {round(a1 + (a2 - a1) * t)} {round(b1 + (b2 - b1) * t)}")
        parts += [
            f"sleep {hold:.2f}",
            f"{self._input} motionevent MOVE {a2} {b2}",
            f"{self._input} motionevent UP {a2} {b2}",
        ]
        self._cmd("shell", "; ".join(parts), timeout=15.0 + duration + hold)
