"""工具层和任务用的路径。hiro 的很多工具按当前目录找 resources/、conf/；控制台的任务在 HIRO_HOME/work 里跑、
命令行可能在任何目录被调用，所以这里把它们换成明确的绝对路径（环境变量里已经设了的不动）。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

import hiro

REPO = Path(hiro.__file__).resolve().parents[2]


@dataclass(frozen=True)
class Profile:
    directory: Path
    account: str | None = None
    device: str | None = None

    def owns(self, job: dict) -> bool:
        if self.device is None:
            return True
        if self.account is not None:
            return job.get("account") == self.account
        return not job.get("account") and job.get("device_key") == self.device


def _profile_directory(home: Path, kind: str, key: str) -> Path:
    return home / "profiles" / kind / re.sub(r"[^A-Za-z0-9._-]", "_", key)


def account_directory(home: Path, account: str) -> Path:
    return _profile_directory(home, "accounts", account)


def profile(home: Path) -> Profile:
    """按当前资料库决定目录；同账号共用目录，尚未识别时使用本设备目录。"""
    from hiro.cli.store import Store
    from hiro.devices.selection import library_device_key, load

    selected = load(home)
    if selected is None:
        return Profile(home)
    device = library_device_key(selected)
    account = None
    db = home / "hiro.db"
    if db.is_file():
        store = Store(db)
        try:
            account = store.current_account()
        finally:
            store.db.close()
    directory = account_directory(home, account) if account else _profile_directory(home, "devices", device)
    return Profile(directory, account, device)


def plan_path(home: Path) -> Path:
    return profile(home).directory / "formation-plan.json"


def _asset_env() -> dict[str, str]:
    return {
        "HIRO_KAA_GAME_DATA": str(REPO / "resources" / "game_data"),
        "HIRO_USER_ASSETS": str(REPO / "resources" / "user_assets"),
    }


def runtime_env(home: Path) -> dict[str, str]:
    """任务进程用的素材路径与当前资料库方案。"""
    return {**_asset_env(), "HIRO_FORMATION_PLAN": str(plan_path(home))}


def apply_defaults(env: dict, home: Path) -> dict:
    for k, v in runtime_env(home).items():
        if not env.get(k):
            env[k] = v
    return env


def apply_to_process(home: Path) -> None:
    """命令行进程自己也要读主数据（出编成方案）时用。"""
    for k, v in _asset_env().items():
        if not os.environ.get(k):
            os.environ[k] = v


def refresh_plan_default(home: Path, previous: Path) -> None:
    """扫描识别出账号后，跟随新的资料库；显式指定的方案和 off 保持原样。"""
    if os.environ.get("HIRO_FORMATION_PLAN") == str(previous):
        os.environ["HIRO_FORMATION_PLAN"] = str(plan_path(home))
