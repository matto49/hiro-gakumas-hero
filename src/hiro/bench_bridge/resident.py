"""服务托管一个可释放的 UINet 进程；培育任务只把公开观测交给它出牌。"""

from __future__ import annotations

import http.client
import logging
import multiprocessing
import os
import threading
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from types import SimpleNamespace

from hiro.bench_bridge import preflight
from hiro.cli import client, play_prefs

logger = logging.getLogger(__name__)
_algo = None


def _warm() -> dict | None:
    global _algo
    from hiro.bench_bridge.advisor import load_algo

    _algo = load_algo(download=False)
    return preflight.runtime_key()


def _decide(obs: dict) -> dict:
    assert _algo is not None
    result = _algo.decide(SimpleNamespace(obs=obs))
    return {"action": result.action, "meta": result.meta}


class ResidentUINet:
    def __init__(self, home: Path):
        self.home = home
        self.lock = threading.Lock()
        self.pool: ProcessPoolExecutor | None = None
        self.loading: Future | None = None
        self.generation = 0

    def _stop(self) -> None:
        if self.pool is not None:
            self.pool.shutdown(wait=False, cancel_futures=True)
        self.pool = self.loading = None

    def close(self) -> None:
        with self.lock:
            self._stop()

    def sync(self) -> None:
        with self.lock:
            if not play_prefs.uinet_settings(self.home)[1] or not preflight.builtin_uinet():
                self._stop()
                return
            if self.loading is not None:
                if not self.loading.done():
                    return
                try:
                    key = self.loading.result()
                except Exception:  # noqa: BLE001  子进程未能加载，开局仍走原有检查
                    key = None
                if key is not None and key == preflight.runtime_key():
                    return
                self._stop()
            self.pool = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
            self.loading = self.pool.submit(_warm)
            self.generation += 1

    def ready(self, *, wait: bool) -> dict:
        # 等待方在资料变化后复用新进程；纯查询不额外启动进程。
        if wait:
            self.sync()
        with self.lock:
            future, generation = self.loading, self.generation
        if future is None or (not wait and not future.done()):
            return {}
        try:
            key = future.result(timeout=60)
        except Exception:  # noqa: BLE001  CLI 可用原来的加载检查取得详细错误
            return {}
        with self.lock:
            if future == self.loading and key is not None and key == preflight.runtime_key():
                return {"generation": generation, "key": key}
        return {}

    def decide(self, generation: int, obs: dict) -> dict:
        with self.lock:
            if self.pool is None or generation != self.generation:
                return {}
            try:
                call = self.pool.submit(_decide, obs)
            except BrokenProcessPool:
                self._stop()
                return {}
        try:
            return call.result(timeout=30)
        except (BrokenProcessPool, FutureTimeout):
            return {}
        except Exception as exc:  # noqa: BLE001  保持对局的现有出牌异常处理
            return {"error": f"{type(exc).__name__}: {exc}"}


def _call(path: str, body: dict, timeout: float) -> dict:
    info = client._info()
    if info is None:
        return {}
    try:
        result = client._post(info, f"exam/uinet/{path}", body, timeout=timeout)
    except (OSError, ValueError, http.client.HTTPException):
        return {}
    return result.get("data", {}) if result.get("ok") else {}


def ready(*, wait: bool = False) -> int | None:
    if not preflight.builtin_uinet():
        return None
    status = _call("ready", {"wait": wait}, timeout=65 if wait else 0.15)
    key = status.get("key")
    return status["generation"] if key is not None and key == preflight.runtime_key() else None


class RemoteUINet:
    name = "uinet"
    needs_gkms = True

    def __init__(self, generation: int):
        self.generation = generation
        self.local = None

    def begin(self, ctx) -> None:
        # 内置 UINet 的 begin 是空操作；对局状态留在各任务的 advisor 里。
        pass

    def decide(self, ctx):
        if self.local is None:
            result = _call("decide", {"generation": self.generation, "obs": ctx.obs}, timeout=32)
            if "error" in result:
                raise RuntimeError(result["error"])
            if result:
                from gkbench.algos.base import Decision

                return Decision(tuple(result["action"]), result["meta"])
            # 用户可以在一局进行时关闭常驻。后续同一局仍用 UINet，只改为任务内加载。
            from hiro.bench_bridge.advisor import load_algo

            logger.info("常驻 UINet 已不可用，改为在当前任务加载")
            self.local = load_algo()
        return self.local.decide(ctx)


def connect() -> RemoteUINet | None:
    if os.environ.get("HIRO_UINET_RESIDENT") == "1" and (generation := ready(wait=True)) is not None:
        return RemoteUINet(generation)
    return None
