"""外部暂停旗标：旗标文件存在就暂停对局，消失就继续（最初用于「录屏一停就暂停对局」，录屏守护进程维护旗标）。

旗标文件存在 = 外部条件不满足（例如录屏没在正常录），内容一行「<epoch> <原因>」；不存在 = 正常。

- Watcher：对局进程里的后台线程，每 POLL 秒看一次旗标：出现 → kotonebot FlowController.request_pause()，消失 → request_resume()。
  暂停在主线程的下一个检查点生效：kotonebot 的 device.screenshot()、Loop 每轮、sleep 都会 check（我们自己的 while 循环每轮都截图）。
  暂停 / 恢复各写一条 WARNING，并在 trace 里记 note（rec_pause / rec_resume），复盘能列出来。
- active_clock()：扣掉暂停时长的单调时钟。空转看门狗、收尾超时、日切换恢复、AP 等待用它计时，暂停期间不会误停。
- hold()：主线程自己在等人（未读剧情等），这段时间同样按暂停计，但和旗标分开记：等人期间用户点了暂停 / 接管，旗标照样送到暂停关口。
- WaitGate：等人的循环用，用户暂停过就告诉它重新计时。
- wait_until_recording()：开局前旗标在就等它消失。
开关：设了旗标路径（HIRO_PAUSE_FLAG）才启用。
"""

from __future__ import annotations

import contextlib
import logging
import os
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_FLAG_ENV = os.environ.get("HIRO_PAUSE_FLAG")
FLAG = Path(_FLAG_ENV) if _FLAG_ENV else Path("pause.flag")
ENABLED = bool(_FLAG_ENV)
POLL = 1.0

_lock = threading.Lock()
# since：当前这次暂停开始的 monotonic 时刻；total：之前累计暂停秒数。暂停有两个来源，任一个在就算暂停：
# flag（旗标：用户点了暂停 / 接管、录屏断了）、held（主线程自己在等人）。flags：旗标撤掉过几次
_state = {"since": None, "total": 0.0, "flag": False, "held": False, "flags": 0}


def paused() -> bool:
    return _state["since"] is not None


def paused_total(now: float | None = None) -> float:
    now = time.monotonic() if now is None else now
    with _lock:
        return _state["total"] + (now - _state["since"] if _state["since"] is not None else 0.0)


def active_clock() -> float:
    """扣掉录屏暂停时长的单调时钟（暂停期间不走）。"""
    now = time.monotonic()
    return now - paused_total(now)


@contextmanager
def hold():
    """主线程自己在等人（例如未读剧情，hiro.runtime.unread_story）：这段时间按暂停计，active_clock 不走。
    和旗标的暂停可以重叠：不重复记，哪个先结束都不替另一个结束。"""
    with _lock:
        outer = _state.get("held")
        _state["held"] = True
        _set_since(True)
    try:
        yield
    finally:
        with _lock:
            _state["held"] = outer
            _set_since(bool(outer or _state.get("flag")))


def _set_since(pause: bool) -> None:
    """拿着 _lock 调。"""
    now = time.monotonic()
    if pause and _state["since"] is None:
        _state["since"] = now
    elif not pause and _state["since"] is not None:
        _state["total"] += now - _state["since"]
        _state["since"] = None


def _mark(pause: bool) -> None:
    with _lock:
        _set_since(pause)


def _set_flag(on: bool, act: Callable[[], object]) -> bool:
    """旗标出现 / 消失记一次并执行 act（关上 / 打开暂停关口）；状态没变返回 False。后台线程和主线程都会调：
    act 在锁里做，免得一边刚记下「旗标在」、关口还没关上，另一边就当已经处理过、接着往下走。"""
    with _lock:
        if bool(_state.get("flag")) == on:
            return False
        _state["flag"] = on
        if not on:
            _state["flags"] = _state.get("flags", 0) + 1
        _set_since(bool(on or _state.get("held")))
        act()
        return True


def flag_pauses() -> int:
    """旗标到现在撤掉过几次：前后比一下就知道这中间用户暂停 / 接管过、又继续了没有。按撤掉的算：
    开始数之前旗标就已经在的那次，停完也要算数。"""
    return _state.get("flags", 0)


class WaitGate:
    """等人的循环（未读剧情、LIVE、选照片、再挑戦）用：每拍经 look() 读画面。用户点了暂停 / 接管就在关口停到「继续」，
    返回 stopped=True：刚才读到的作废，计时从现在重新开始。看完再过一次关口，所以调用方拿到 stopped=False 时旗标不在，可以放心下结论。
    gate：Runtime.user_gate；不给就用接上的那个 Runtime（hiro.devices.active）。"""

    def __init__(self, what: str, gate: Callable[[], object] | None = None):
        if gate is None:
            from hiro.devices.active import user_gate as gate
        self.what, self.gate, self.seen = what, gate, flag_pauses()

    def look(self, read: Callable[[], object]) -> tuple[bool, Any]:
        """(stopped, 读到的)；读画面失败记日志、读到的给 None。"""
        out = err = None
        try:
            out = read()
        except Exception as e:  # noqa: BLE001  截图 / 识别失败、或停在截图前时被接管过
            err = e
        self.gate()
        n = flag_pauses()
        if n != self.seen:
            self.seen = n
            logger.info("%s：等人时你暂停 / 接管过，重新计时", self.what)
            return True, None
        if err is not None:
            logger.warning("%s：等人时截图失败：%r", self.what, err)
        return False, out


def reason(flag: Path | None = None) -> str | None:
    """旗标内容（「<epoch> <原因>」去掉 epoch）；旗标不存在返回 None。"""
    flag = flag or FLAG
    try:
        text = flag.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except OSError as e:  # 读的瞬间被删 / 正在写：当作存在，原因未知
        return f"（读不到：{e}）"
    parts = text.split(maxsplit=1)
    return parts[1] if len(parts) == 2 and parts[0].replace(".", "").isdigit() else (text or "（没写原因）")


def wait_until_recording(*, flag: Path | None = None, sleep: Callable[[float], None] = time.sleep, log_every: float = 10.0,
                         clock: Callable[[], float] = time.monotonic) -> float:  # fmt: skip
    """开局前：旗标存在就等它消失，再返回等待时长。开关关着直接返回 0。"""
    flag = flag or FLAG
    if not ENABLED:
        return 0.0
    t0 = last = clock()
    first = True
    ready = None
    try:
        while (why := reason(flag)) is not None:
            if first:
                ready = flag.with_suffix(".flag.ready")
                ready.touch()  # 启动前已经停住，同样要确认接管，预览才可接受手动输入
            if first or clock() - last >= log_every:
                logger.warning("已暂停开局：%s（已等 %.0fs）", why, clock() - t0)
                first, last = False, clock()
            sleep(POLL)
    finally:
        if ready is not None:
            ready.unlink(missing_ok=True)
    waited = clock() - t0
    if waited > 0:
        logger.warning("继续开局（暂停 %.0fs）", waited)
    return waited


class Watcher:
    """后台线程：旗标出现 → flow.request_pause()，消失 → flow.request_resume()。flow 要在主线程取（kotonebot vars.flow）。"""

    def __init__(self, flow, *, session=None, flag: Path | None = None, poll: float = POLL):
        self.flow, self.session, self.flag, self.poll = flow, session, flag or FLAG, poll
        self.events: list[dict] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def tick(self) -> None:
        """看一次旗标，按需暂停 / 恢复（线程每 poll 秒调一次；测试直接调）。"""
        why = reason(self.flag)
        # 只看旗标自己的状态：主线程在等人（hold）时也算暂停中，但那不归旗标管，也不能因此漏掉旗标
        if why is not None and _set_flag(True, self.flow.request_pause):
            self._since = time.monotonic()
            self._event("rec_pause", why)
        elif why is None and _set_flag(False, self.flow.request_resume):
            dur = time.monotonic() - getattr(self, "_since", time.monotonic())
            self._event("rec_resume", f"继续运行（暂停 {dur:.0f}s）")

    def _event(self, kind: str, why: str) -> None:
        msg = f"{kind}: {time.strftime('%H:%M:%S')} {why}"
        logger.warning("%s%s", "收到暂停请求：" if kind == "rec_pause" else "", why)
        self.events.append({"kind": kind, "t": time.time(), "why": why})
        if self.session is not None:
            try:  # noqa: SIM105
                self.session.note(msg)  # 跟下一条 Step 写进 trace（复盘按 note 前缀 rec_pause / rec_resume 列出来）
            except Exception:  # noqa: BLE001
                pass

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as e:  # noqa: BLE001  看守出错不能打断对局
                logger.warning("暂停看守出错：%r", e)
            self._stop.wait(self.poll)

    def start(self) -> Watcher:
        if ENABLED and self._thread is None:
            self._thread = threading.Thread(target=self._run, name="hiro-rec-pause", daemon=True)
            self._thread.start()
            logger.info("暂停看守已启动：%s（每 %.0fs 看一次）", self.flag, self.poll)
        return self

    def stop(self) -> None:
        self._stop.set()
        with contextlib.suppress(Exception):
            _set_flag(False, self.flow.request_resume)  # 退出时别把主线程留在暂停里
