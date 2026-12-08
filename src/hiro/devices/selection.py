"""桌面选择的育成设备；未选择时保留原有环境变量入口。"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

from hiro.cli.home import hiro_home

ANDROID = ("scrcpy", "adb", "mumu", "leidian")
LABELS = {
    "scrcpy": "Android · scrcpy 虚拟屏（推荐）",
    "adb": "Android · ADB 主屏（不推荐）",
    "mumu": "MuMu 模拟器",
    "leidian": "雷电模拟器",
    "dmm": "Windows · DMM",
    "maatools": "Mac · PlayCover MaaTools",
}


def validate(value: dict) -> dict:
    if not isinstance(value, dict):
        raise ValueError("设备配置必须是对象")
    backend, serial = value.get("backend"), value.get("serial", "")
    if not isinstance(backend, str) or backend not in LABELS or not isinstance(serial, str):
        raise ValueError("请选择支持的设备类型")
    if serial and (not re.fullmatch(r"[A-Za-z0-9_.:\[\]%-]+", serial) or serial.startswith("-")):
        raise ValueError("ADB 序列号或地址格式不正确")
    if backend in ("scrcpy", "adb") and not serial:
        raise ValueError("请明确选择一台 Android 设备")
    if backend not in ANDROID:
        serial = ""
    return {"backend": backend, "serial": serial}


def load(home: Path | None = None) -> dict | None:
    p = (home or hiro_home()) / "device.json"
    if not p.is_file():
        return None
    return validate(json.loads(p.read_text(encoding="utf-8")))


def library_device_key(target: dict) -> str:
    return f"serial:{target['serial']}" if target["serial"] else f"backend:{target['backend']}"


def library_options(home: Path) -> dict:
    from hiro.cli.store import Store

    path = home / "hiro.db"
    if not path.is_file():
        return {"libraries": [], "library_bindings": {}, "device_aliases": {}, "auto_accounts": {}}
    store = Store(path)
    with closing(store.db):
        return {
            "libraries": store.library_accounts(),
            "library_bindings": store.library_bindings(),
            "device_aliases": store.metadata_by_prefix("device_alias:"),
            "auto_accounts": store.metadata_by_prefix("account:"),
        }


def identity() -> dict:
    """当前设备与资料库的显示名；不搜索 ADB，也不连接游戏。"""
    from hiro.cli.store import Store

    home = hiro_home()
    target = load(home)
    if target is None:
        return {}
    key = library_device_key(target)
    device = target["serial"] or LABELS[target["backend"]]
    db = home / "hiro.db"
    if not db.is_file():
        return {"device": device}
    store = Store(db)
    with closing(store.db):
        account = store.current_account()
        return {
            "device": store.metadata(f"device_alias:{key}") or device,
            "account": (store.metadata(f"account_alias:{account}") or account) if account else "",
        }


def _validate_device_key(key: str) -> None:
    scope, _, value = key.partition(":")
    if scope == "serial":
        validate({"backend": "scrcpy", "serial": value})
    elif scope != "backend" or value not in ("mumu", "leidian", "dmm", "maatools"):
        raise ValueError("请选择有效的设备")


def rename(home: Path, body: dict) -> dict:
    from hiro.cli.store import Store

    kind, key, alias = body.get("kind"), body.get("id"), body.get("name")
    if kind not in ("device", "account") or not isinstance(key, str) or not isinstance(alias, str):
        raise ValueError("别名目标或名称无效")
    if kind == "device":
        _validate_device_key(key)
    store = Store(home / "hiro.db")
    with closing(store.db):
        alias = alias.strip()
        store.set_alias(kind, key, alias)
    return {"alias": alias}


def _require_idle(manager, action: str) -> None:
    from hiro.cli.jobs import LIVE

    if manager.current is not None and manager.current.state in (*LIVE, "stopping"):
        raise ValueError(f"有任务正在使用设备，请先结束或停止任务再{action}")


def _bind_library(home: Path, key: str, account: str) -> None:
    from hiro.cli.store import Store

    db = home / "hiro.db"
    if not account and not db.is_file():
        return
    store = Store(db)
    with closing(store.db):
        store.bind_library(key, account)


def bind(manager, body: dict) -> dict:
    key, account = body.get("id"), body.get("library")
    if not isinstance(key, str) or not isinstance(account, str):
        raise ValueError("资料库选择无效")
    _validate_device_key(key)
    if (target := load(manager.home)) is not None and library_device_key(target) == key:
        _require_idle(manager, "更改当前设备的资料库绑定")
    _bind_library(manager.home, key, account)
    return {"library": account}


def apply_selected(home: Path | None = None, env=None) -> None:
    env = os.environ if env is None else env
    target = load(home)
    if target is not None:
        _apply(target, env)


def _apply(target: dict, env) -> None:
    changed_target = (env.get("HIRO_DEVICE"), env.get("HIRO_ADB", "")) != (target["backend"], target["serial"])
    changed_display = target["backend"] == "scrcpy" and (env.get("HIRO_SCRCPY_DISPLAY") or "virtual") != "virtual"
    if changed_target or changed_display:
        env.pop("HIRO_SCRCPY_SESSION", None)
        env.pop("HIRO_SCRCPY_SESSION_OWNER", None)
    env["HIRO_DEVICE"] = target["backend"]
    env["HIRO_ADB"] = target["serial"]
    if target["backend"] == "scrcpy":
        env["HIRO_SCRCPY_DISPLAY"] = "virtual"
        env["HIRO_SCRCPY_START_APP"] = "1"


def save(home: Path, target: dict) -> None:
    home.mkdir(parents=True, exist_ok=True)
    p = home / "device.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(target, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)
    _apply(target, os.environ)


def parse_adb_devices(text: str) -> list[dict]:
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2 or parts[1] not in ("device", "offline", "unauthorized", "no"):
            continue
        fields = dict(p.split(":", 1) for p in parts[2:] if ":" in p)
        rows.append({"serial": parts[0], "state": parts[1], "name": fields.get("model", parts[0]).replace("_", " ")})
    return rows


def discover() -> dict:
    adb = os.environ.get("HIRO_ADB_PATH") or shutil.which("adb")
    rows, error = [], ""
    if adb:
        try:
            result = subprocess.run(
                [adb, "devices", "-l"],
                capture_output=True,
                timeout=10,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode:
                error = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
            else:
                rows = parse_adb_devices(result.stdout.decode("utf-8", "replace"))
        except (OSError, subprocess.TimeoutExpired) as exc:
            error = f"ADB 设备搜索失败：{exc}"
    else:
        error = "未找到 adb；请安装 platform-tools 并加入 PATH，或指定 HIRO_ADB_PATH。"
    backends = [
        {
            "id": key,
            "name": label,
            "available": key in ANDROID
            or (key == "dmm" and sys.platform == "win32")
            or (key == "maatools" and sys.platform == "darwin"),
        }
        for key, label in LABELS.items()
    ]
    saved = load()
    target = saved or {"backend": os.environ.get("HIRO_DEVICE") or "auto", "serial": os.environ.get("HIRO_ADB") or ""}
    return {
        "current": target,
        "configured": saved is not None,
        "backends": backends,
        "devices": rows,
        "search_error": error,
    }


def select(manager, body: dict) -> dict:
    from .scrcpy_session import find_active_session, is_scrcpy_device

    target = validate(body)
    switching = load(manager.home) != target
    library = body.get("library")
    if not switching and library is None:
        return {"current": target}
    _require_idle(manager, "切换设备" if switching else "更改资料库绑定")
    if switching:
        if is_scrcpy_device():
            active = find_active_session()
            if active is not None:
                clients = active[1].get("clients")
                if clients is None:
                    raise ValueError("当前 scrcpy 会话版本较旧，请先显式关闭该会话再切换设备")
                if clients:
                    raise ValueError("当前设备仍有画面或操作连接，请先停止串流或结束设备操作再切换")
        found = discover()
        backend = next(b for b in found["backends"] if b["id"] == target["backend"])
        if not backend["available"]:
            raise ValueError("当前操作系统不支持这个设备后端")
        if target["backend"] in ANDROID and target["serial"]:
            row = next((row for row in found["devices"] if row["serial"] == target["serial"]), None)
            if row is not None and row["state"] != "device":
                raise ValueError("设备离线或尚未授权 USB 调试，请连接并授权后重搜")
            if row is None and ":" not in target["serial"]:
                raise ValueError("搜索结果中没有这台设备，请重新搜索")
    if library is not None:
        if not isinstance(library, str):
            raise ValueError("资料库选择无效")
        _bind_library(manager.home, library_device_key(target), library)
    if switching:
        save(manager.home, target)
    return {"current": target}


RESTART_MESSAGE = "检测到已有游戏，建议在虚拟屏重建游戏。"


def prepare(*, confirm_restart: bool = False) -> dict:
    from .base import DeviceUnavailable
    from .scrcpy import ScrcpyDevice
    from .scrcpy_session import _rpc_once, acquire_session, close_session, find_active_session, is_scrcpy_device

    if not is_scrcpy_device():
        return {"prepared": False}
    device = ScrcpyDevice()
    device._select_device()
    found = find_active_session(serial=device.serial)
    tasks = device._game_tasks()
    on_target = found is not None and tasks and all(display == found[1].get("display_id") for _, display in tasks)
    if tasks and not on_target:
        if not confirm_restart:
            return {
                "prepared": False,
                "confirmation_required": True,
                "message": RESTART_MESSAGE,
                "serial": device.serial,
            }
        if found is not None:
            if found[1].get("clients"):
                raise DeviceUnavailable("当前设备仍有画面或操作连接，请先结束连接再重建游戏")
            close_session(found[0], close_app=True)
        else:
            device._adb("shell", "am", "force-stop", device.package)
        # force-stop 返回时，系统可能还未从任务列表移除旧 Activity。
        deadline = time.monotonic() + 3.0
        while device._game_tasks():
            if time.monotonic() >= deadline:
                raise DeviceUnavailable("游戏界面尚未退出，未在虚拟屏重建")
            time.sleep(0.1)
    _path, info, created = acquire_session(pin=True, persistent=True)
    if not created:
        response = _rpc_once(info, {"op": "prepare_app"}, timeout=20)
        if not response.get("ok"):
            raise DeviceUnavailable(response.get("error") or "虚拟屏游戏启动失败")
    return {"prepared": True, "created": created, "serial": info["serial"]}
