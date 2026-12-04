from threading import Event
from types import SimpleNamespace

from hiro.produce import formation_menu as fm
from hiro.produce import formation_survey, idol_scan, scan_pipeline
from hiro.produce import memory_picker as mp
from hiro.produce.memory_scan_pipeline import MemoryReads

import numpy as np
import pytest


def test_scan_queue_starts_immediately_while_capture_continues():
    started, release = Event(), Event()

    def classify(number):
        started.set()
        assert release.wait(1)
        return number

    with scan_pipeline.ScanQueue(maxsize=4) as queue:
        first = queue.submit(classify, 1)
        try:
            assert started.wait(1)
            second = queue.submit(lambda n: n * 10, 2)
            assert not first.done() and not second.done()
        finally:
            release.set()
        assert [f.result(timeout=1) for f in (first, second)] == [1, 20]


def test_scan_queue_cancels_pending_work_on_exception():
    started, release = Event(), Event()
    ran = []

    def slow(n):
        started.set()
        release.wait(1)
        ran.append(n)
        return n

    with pytest.raises(RuntimeError, match="boom"), scan_pipeline.ScanQueue(maxsize=4) as queue:
        f1 = queue.submit(slow, 1)
        assert started.wait(1)
        f2 = queue.submit(lambda n: ran.append(n), 2)
        f3 = queue.submit(lambda n: ran.append(n), 3)
        release.set()
        raise RuntimeError("boom")

    assert f1.done()
    assert f2.cancelled() and f3.cancelled()
    assert ran == [1]


def test_formation_keeps_empty_sets_and_recalls_only_unread(monkeypatch):
    monkeypatch.setenv("HIRO_SCAN_PIPELINE", "1")
    moves = []
    cur = 0

    def move(_, number):
        nonlocal cur
        cur = number
        moves.append(number)

    monkeypatch.setattr(fm.Menu, "__init__", lambda self, dev: setattr(self, "last_texts", []))
    monkeypatch.setattr(fm.Menu, "open", lambda self: None)
    monkeypatch.setattr(fm.Menu, "ensure_mode", lambda self, _: None)
    monkeypatch.setattr(fm.Menu, "ensure_tab", lambda self, _: None)
    monkeypatch.setattr(fm.Menu, "ensure_set", move)
    slot = {"support_card_id": "s_card", "level": 1}
    monkeypatch.setattr(
        "hiro.produce.formation_writer._settled_step2",
        lambda *_args, **_kwargs: {"number": cur, "slots": [slot]},
    )

    def read_formation(img):
        if img == 2:
            return None
        if img == 3:
            return {"view": "formation", "number": 3, "slots": []}  # 空编成位
        return {"view": "formation", "number": img, "slots": [slot]}

    dev = SimpleNamespace(shoot=lambda: cur, sleep=lambda _: None)
    result = formation_survey.survey(dev, "hif", kinds=("support",), sets=(1, 2, 3), read_formation=read_formation)
    assert moves == [1, 2, 3, 2]
    assert result["complete"] and [r["filled"] for r in result["sets"]] == [1, 1, 0]


def test_memory_reads_identifies_pages_in_any_order_and_recalls_by_slot(monkeypatch):
    page1_boxes = [
        ("1/2", 1.0, (340, 520, 380, 545)),
        ("開始時に獲得", 1.0, (120, 190, 260, 210)),
        ("テストカード", 1.0, (120, 230, 300, 250)),
        ("10", 1.0, (180, 60, 200, 80)),
        ("20", 1.0, (316, 60, 336, 80)),
        ("30", 1.0, (458, 60, 478, 80)),
        ("40", 1.0, (620, 60, 640, 80)),
    ]
    page2_boxes = [
        ("2/2", 1.0, (340, 520, 380, 545)),
        ("Vo+12", 1.0, (60, 200, 200, 220)),
    ]
    monkeypatch.setattr("hiro.vision.deck.card_from_name", lambda name: {"card_id": "c1", "name": name, "upgrade": 0})
    picker = SimpleNamespace(
        _detail_ocr=lambda img: page1_boxes if img == "p1" else page2_boxes,
        ocr=lambda _img: [],
    )
    reader = MemoryReads(picker)
    # 无论先拍到第 2 页还是第 1 页，后台都按 OCR 页码正确解析
    parsed = reader._read("p2", "p1")
    assert parsed["card"]["card_id"] == "c1"
    assert parsed["stats"] == {"Vo": 10, "Da": 20, "Vi": 30, "hp": 40}
    assert parsed["abilities"] == [{"text": "Vo+12", "disabled": False}]

    thumb = np.zeros((24, 48), dtype=np.float32)
    row = [{"col": 0, "thumb": thumb}, {"col": 1, "thumb": thumb}, {"col": 2, "thumb": thumb + 80}]
    selected = []
    accepted = {"card": {"card_id": "read"}, "stats": {"Vo": 12}, "abilities": [{"text": "Vo+12"}]}
    dev = SimpleNamespace(
        select_checked=lambda c: (selected.append(c["col"]) is None, None),
        read_selected=lambda: accepted,
    )
    recall_reader = MemoryReads(dev)
    recall_reader.pending = {i: ({"thumb": thumb}, {"slot": i}, None) for i in range(3)}
    rows = [{"slot": 0}, {"slot": 1, "suspect": "card_unread"}, {"slot": 2, "suspect": "card_unread"}]
    monkeypatch.setattr(mp, "iter_rows", lambda _: iter([(0, row)]))
    recall_reader.recall(rows)
    assert selected == [1]
    assert rows[1]["card"] == accepted["card"] and rows[2]["suspect"] == "card_unread"


def test_idol_scan_async_collects_cards_and_exits(monkeypatch):
    monkeypatch.setenv("HIRO_SCAN_PIPELINE", "1")
    taps = []
    frame = np.zeros((1280, 720, 3), dtype=np.uint8)
    boxes = [
        ("SSR", (60, 40, 100, 70)),
        ("【テスト】", (200, 25, 360, 50)),
        ("篠澤広", (200, 60, 320, 82)),
        ("センス", (600, 75, 690, 98)),
    ]
    res = idol_scan.scan(
        shoot=lambda: frame,
        tap=lambda x, y: taps.append((x, y)),
        swipe=lambda *_: None,
        ocr=lambda _img: boxes,
        sleep=lambda _: None,
        max_screens=1,
        on_list=lambda _img: True,
    )
    assert res["complete"] is True
    assert len(res["idols"]) == 1 and res["idols"][0]["character"] == "篠澤広"
    assert taps[-1] == idol_scan.BACK
