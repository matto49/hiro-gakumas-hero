from threading import Event
from types import SimpleNamespace

from hiro.produce import formation_menu as fm
from hiro.produce import formation_survey, scan_pipeline
from hiro.produce import memory_picker as mp
from hiro.produce.memory_scan_pipeline import MemoryReads

import numpy as np


def test_capture_continues_while_a_full_batch_is_recognizing():
    computing, release = Event(), Event()

    def classify(number):
        computing.set()
        assert release.wait(1)
        return number

    with scan_pipeline.ScanBatch(size=2, age=60) as batch:
        first = batch.submit(classify, 1)
        second = batch.submit(classify, 2)
        try:
            assert computing.wait(1)
            third = batch.submit(classify, 3)
            assert not first.done() and not third.done()
        finally:
            release.set()
        batch.flush()
        assert [f.result(timeout=1) for f in (first, second, third)] == [1, 2, 3]


def test_oldest_capture_releases_an_underfilled_batch():
    with scan_pipeline.ScanBatch(size=16, age=0.02) as batch:
        assert batch.submit(int, "7").result(timeout=1) == 7


def test_formation_recalls_only_an_unread_set(monkeypatch):
    monkeypatch.setenv("HIRO_SCAN_PIPELINE", "1")
    moves = []
    n = 0

    def move(_, number):
        nonlocal n
        n = number
        moves.append(number)

    monkeypatch.setattr(fm.Menu, "__init__", lambda self, dev: setattr(self, "last_texts", []))
    monkeypatch.setattr(fm.Menu, "open", lambda self: None)
    monkeypatch.setattr(fm.Menu, "ensure_mode", lambda self, _: None)
    monkeypatch.setattr(fm.Menu, "ensure_tab", lambda self, _: None)
    monkeypatch.setattr(fm.Menu, "ensure_set", move)
    monkeypatch.setattr(scan_pipeline, "settled", lambda *_: n)
    slot = {"support_card_id": "s_card", "level": 1}
    monkeypatch.setattr("hiro.produce.formation_writer._settled_step2",
                        lambda *_args, **_kwargs: {"number": n, "slots": [slot]})  # fmt: skip
    result = formation_survey.survey(SimpleNamespace(shoot=None, sleep=None), "hif", kinds=("support",),
                                     sets=(1, 2, 3), read_formation=lambda img: None if img == 2 else
                                     {"view": "formation", "number": img, "slots": [slot]})  # fmt: skip
    assert moves == [1, 2, 3, 2]
    assert result["complete"] and [r["filled"] for r in result["sets"]] == [1, 1, 1]


def test_memory_recall_uses_slot_and_thumbnail_together(monkeypatch):
    thumb = np.zeros((24, 48), dtype=np.float32)
    row = [{"col": 0, "thumb": thumb}, {"col": 1, "thumb": thumb}, {"col": 2, "thumb": thumb + 80}]
    selected = []
    accepted = {"card": {"card_id": "read"}, "stats": {"Vo": 12}, "abilities": [{"text": "Vo+12"}]}
    dev = SimpleNamespace(select_checked=lambda c: (selected.append(c["col"]) is None, None),
                          read_selected=lambda: accepted)  # fmt: skip
    reader = MemoryReads(dev)
    reader.pending = {i: ({"thumb": thumb}, {"slot": i}, None) for i in range(3)}
    rows = [{"slot": 0}, {"slot": 1, "suspect": "card_unread"}, {"slot": 2, "suspect": "card_unread"}]
    monkeypatch.setattr(mp, "iter_rows", lambda _: iter([(0, row)]))
    reader.recall(rows)
    assert selected == [1]
    assert rows[1]["card"] == accepted["card"] and rows[2]["suspect"] == "card_unread"
