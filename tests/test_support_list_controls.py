"""N40（G2 11-26 Mac rc.7）：扫支援卡翻页时那一帧读空（Vision 刚坏、换 RapidOCR），controls 是 None，
直接 r["controls"]["next"] 崩了。现在缺按钮先重截重读，还读不到就好好停下、已认出的照样返回。"""

import importlib.util
import json
import sys
import time
from pathlib import Path

import numpy as np
import pytest


def _load():
    p = Path(__file__).resolve().parents[1] / "tools" / "support_inventory.py"
    spec = importlib.util.spec_from_file_location("support_inventory_t", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Dev:
    def __init__(self):
        self.taps = []
        self.swipes = 0

    def screenshot(self):
        return None

    def tap(self, x, y):
        self.taps.append((x, y))

    def swipe(self, *a, **k):
        self.swipes += 1


def _run(monkeypatch, reads):
    m = _load()
    dev = Dev()
    it = iter(reads)
    monkeypatch.setitem(sys.modules, "hiro.tool_device", type(sys)("td"))
    sys.modules["hiro.tool_device"].LIST_HOLD_S = 0
    sys.modules["hiro.tool_device"].open_tool_device = lambda: dev
    import hiro.vision.support_screens as ss

    monkeypatch.setattr(ss, "read_support_list", lambda img: next(it))
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    return m.list_scan(), dev


CTRL = {"next": (600, 1100), "cancel": (200, 1200)}


def page(cards, controls=CTRL, pages=2):
    return {"pages": pages, "cards": [{"support_card_id": c, "name": c, "level": 1, "breaks": 0, "partial": False} for c in cards],
            "controls": controls}  # fmt: skip


def test_missing_controls_are_reread(monkeypatch):
    reads = [page(["a"]), page(["a"]), page([]), page([], None), page([]),  # 第 1 页：两屏没新卡；翻页前那帧读空，重读后有按钮
             page(["b"]), page(["b"]), page(["b"])]  # fmt: skip
    _screens, dev = _run(monkeypatch, reads)
    assert (600, 1100) in dev.taps and dev.taps[-1] == (200, 1200)


def test_controls_never_read_stops_cleanly(monkeypatch, capsys):
    reads = [page(["a"]), page(["a"]), page([], None)] + [page([], None)] * 10
    screens, dev = _run(monkeypatch, reads)
    assert dev.taps == [] and screens
    assert "读不到翻页按钮" in capsys.readouterr().out


def test_none_frame_is_reread_too(monkeypatch):
    """#170 review：那一帧整屏认不出（None）也重读，不直接当成「不在列表」结束这一页。"""
    reads = [page(["a"]), page(["a"]), None, page([]), page([]),  # 第 1 页中途一帧 None，重读后继续
             page(["b"]), page(["b"]), page(["b"])]  # fmt: skip
    _screens, dev = _run(monkeypatch, reads)
    assert (600, 1100) in dev.taps and dev.taps[-1] == (200, 1200)


def _list_fixture(monkeypatch, views, *, pages=1, max_screens=40):
    from hiro.vision import support_screens as ss

    m = _load()
    monkeypatch.setattr(m, "LIST_MAX_SCREENS", max_screens)
    monkeypatch.setattr(m.time, "sleep", lambda _: None)
    dev = Dev()
    # 全帧像素值识别视口，也让 roi_diff 跑真实差值；同一卡可用不同帧模拟 SSR 闪光。
    frames = [np.full((1280, 720), i * 12, dtype=np.uint8) for i in range(len(views))]
    monkeypatch.setattr(dev, "screenshot", lambda: frames[min(dev.swipes, len(frames) - 1)])

    def meta(img):
        if views[int(img[0, 0]) // 12] is None:
            return None
        return {"page": 1, "pages": pages, "controls": CTRL}

    def cards(img):
        ids = views[int(img[0, 0]) // 12]
        return [{**tile, "col": i, "row_y": 710} for i, tile in enumerate(page(ids)["cards"])]

    def read(img):
        info = meta(img)
        return {**info, "cards": cards(img)} if info else None

    monkeypatch.setattr(ss, "support_list_meta", meta)
    monkeypatch.setattr(ss, "support_list_cards", cards)
    monkeypatch.setattr(ss, "read_support_list", read)
    monkeypatch.setattr("hiro.tool_device.open_tool_device", lambda: dev)
    return m, dev


def test_list_scan_ab_stops_after_two_still_screens(monkeypatch, tmp_path, record_property):
    inventories = []
    for enabled in (0, 1):
        monkeypatch.setenv("HIRO_SCAN_PIPELINE", str(enabled))
        m, dev = _list_fixture(monkeypatch, [["a"], ["a", "b"]])
        out = tmp_path / f"support-{enabled}.json"
        monkeypatch.setattr(sys, "argv", ["support_inventory.py", "--list", "--out", str(out)])
        start = time.perf_counter()
        m.main()
        record_property(f"pipeline_{enabled}_seconds", time.perf_counter() - start)
        inventories.append(json.loads(out.read_text(encoding="utf-8"))["cards"])
        assert dev.swipes == 3 and dev.taps == [CTRL["cancel"]]
    assert inventories[0] == inventories[1]
    assert set(inventories[0]) == {"a", "b"}


def test_list_batched_rejects_non_list_first_frame(monkeypatch):
    m, dev = _list_fixture(monkeypatch, [None])
    assert m._list_batched(dev) == []
    assert dev.swipes == 0 and dev.taps == []


def test_list_batched_respects_screen_limit(monkeypatch):
    m, dev = _list_fixture(monkeypatch, [["a"], ["b"], ["c"], ["d"]], max_screens=3)
    assert set(m.aggregate_list(m._list_batched(dev))["cards"]) == {"a", "b", "c"}
    assert dev.swipes == 2 and dev.taps == [CTRL["cancel"]]


@pytest.mark.parametrize("leaves_list", [False, True])
def test_list_batched_handles_ssr_flash_without_tapping_detail_next(monkeypatch, leaves_list):
    last = None if leaves_list else ["a", "b"]
    m, dev = _list_fixture(monkeypatch, [["a"], ["a", "b"], ["a", "b"], ["a", "b"], last, ["c"]], pages=2)
    assert set(m.aggregate_list(m._list_batched(dev))["cards"]) == {"a", "b"}
    assert dev.swipes == 4
    assert dev.taps == ([] if leaves_list else [CTRL["cancel"]])
