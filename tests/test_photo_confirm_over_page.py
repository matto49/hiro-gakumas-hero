"""N118（11-30 Windows rc.17 清理局）：照片保存确认框弹出来后，上面还露着选照片页的「メモリーにするフォトを選んでください」。
结算收尾先判「选照片页」→ 找不到「次へ」就点 (360,1157)，正好落在キャンセル / 決定 中间的空隙，180 秒停机。确认框要先判。"""

from hiro.runtime import finish, nav, play
from hiro.vision.ocr import Box, Text

import numpy as np
import pytest
from test_opening import frame, rig  # 同目录（pytest 把测试目录放进 sys.path）


def _t(text, x1, y1, x2, y2):
    return Text(text, Box(x1, y1, x2, y2), 1.0)


# 实机那一帧的布局：上层是确认框，下层选照片页的标题还看得见
OVER = [
    _t("このフォトをアルバムに保存", 85, 352, 345, 378),
    _t("メモリーにするフォトを選んでください", 150, 438, 570, 462),
    _t("確認", 58, 482, 122, 514),
    _t("選択したフォトをメモリーとして保存しますか？", 98, 990, 622, 1018),
    _t("※保存していないフォトは削除されます", 148, 1040, 576, 1068),
    _t("キャンセル", 172, 1144, 308, 1176),
    _t("決定", 496, 1144, 552, 1176),
]


@pytest.fixture(autouse=True)
def _auto(monkeypatch):
    monkeypatch.delenv("HIRO_PHOTO_PICK", raising=False)
    monkeypatch.delenv("HIRO_LIVE", raising=False)
    monkeypatch.setattr("hiro.vision.quick.quick_page", lambda img: None)


def test_finish_taps_decide_when_confirm_covers_photo_page(monkeypatch):
    rt, _ = rig(monkeypatch, [frame({}, OVER)], on_tap=lambda taps: [frame({"Daily.ButtonHomeCurrent": (359, 1155)})])
    assert finish.finish_produce_end(rt, go_home=True) is True
    assert rt.raw_device.taps[0] == (524, 1160)  # 「決定」，不是 (360,1157)


def test_landscape_photo_memory_and_result_finish_before_returning_to_portrait(monkeypatch):
    photo = frame({}, [_t("メモリーにするフォトを選んでください", 520, 240, 760, 260), _t("次へ", 620, 640, 660, 664)])
    confirm = frame({}, [_t("メモリーとして保存しますか", 400, 350, 880, 380), _t("決定", 840, 640, 880, 664)])
    changing = frame({}, [_t("メモリーにするフォトを選んでください", 520, 240, 760, 260)])
    generate = frame({}, [_t("SELECTION MEMORY", 590, 95, 690, 115), _t("生成", 620, 540, 660, 560)])
    generated = frame({}, [_t("生成完了", 590, 160, 690, 180), _t("TAP", 620, 612, 660, 636)])
    result = frame({}, [_t("次へ", 620, 640, 660, 664)])
    for f in (photo, confirm, changing, generate, generated, result):
        f.img = np.full((720, 1280, 3), 255, np.uint8)
    home = frame({"Daily.ButtonHomeCurrent": (359, 1155)})
    transitions = [[confirm], [changing, generate], [generated], [result], [home]]
    rt, _ = rig(monkeypatch, [photo], on_tap=lambda taps: transitions[len(taps) - 1])
    rt.raw_device.virtual = True
    assert finish.finish_produce_end(rt) is True
    assert rt.raw_device.taps == [(640, 652), (860, 652), (640, 550), (640, 624), (640, 652)]


@pytest.mark.parametrize(
    "texts",
    [
        [_t("メモリーにするフォトを選んでください", 520, 240, 760, 260)],
        [_t("SELECTION MEMORY", 590, 95, 690, 115), _t("生成", 620, 540, 660, 560)],
    ],
)
def test_landscape_settlement_is_dispatched_to_finish_instead_of_live(monkeypatch, texts):
    from hiro.vision.classify import PageHit

    photo = frame({}, texts)
    photo.img = np.full((720, 1280, 3), 255, np.uint8)
    rt, _ = rig(monkeypatch, [photo])
    called = []
    monkeypatch.setattr(finish, "finish_produce_end", lambda runtime: called.append(runtime))
    assert play.advance(rt, photo, PageHit("LIVE", "landscape"))
    assert called == [rt] and rt.finished


def test_landscape_start_confirmation_stops_without_starting_main(monkeypatch):
    start = frame({}, [_t("H.I.F 本戦へ", 590, 590, 690, 620)])
    start.img = np.full((720, 1280, 3), 255, np.uint8)
    rt, _ = rig(monkeypatch, [start])
    assert finish.finish_produce_end(rt) is True
    assert rt.raw_device.taps == []


def test_virtual_landscape_start_confirmation_restores_portrait_without_starting_main(monkeypatch):
    start = frame({}, [_t("H.I.F 本戦へ", 590, 590, 690, 620)])
    start.img = np.full((720, 1280, 3), 255, np.uint8)
    home = frame({"Daily.ButtonHomeCurrent": (359, 1155)})
    rt, _ = rig(monkeypatch, [start])
    rt.raw_device.virtual = True
    calls = []
    rt.raw_device.restart_after_settlement = lambda: calls.append("restart")
    rt.raw_device.orientation = "portrait"

    def recover(runtime):
        calls.append("home")
        runtime.screen.shot = lambda: home

    monkeypatch.setattr(finish, "leave_title", recover)
    assert finish.finish_produce_end(rt, go_home=True) is True
    assert calls == ["restart", "home"] and rt.raw_device.taps == []


def test_portrait_recovery_failure_stops_the_next_run(monkeypatch):
    from hiro.loop.errors import ResumeBlocked

    f = frame({})
    f.img = np.full((720, 1280, 3), 255, np.uint8)
    rt, _ = rig(monkeypatch, [f])
    rt.raw_device.virtual = True
    rt.raw_device.orientation = "landscape"
    rt.raw_device.restart_after_settlement = lambda: None
    monkeypatch.setattr(finish, "leave_title", lambda runtime: None)
    with pytest.raises(ResumeBlocked, match="未恢复竖屏"):
        finish.restore_virtual_portrait(rt, f)


def test_wide_home_is_recognized_from_the_center_portrait_ui(monkeypatch):
    f = frame({})
    f.img = np.zeros((720, 1280, 3), np.uint8)
    f.img[:, 437:842] = 200
    seen = []

    def find(crop, name, **kwargs):
        seen.append(crop.img.shape)
        return object() if crop.img.shape == (720, 405, 3) and crop.img.mean() == 200 else None

    monkeypatch.setattr(nav, "find", find)
    assert nav.at_home(f) and seen == [(720, 405, 3)]


def test_home_task_banner_is_not_a_finished_produce(monkeypatch):
    f = frame({}, [_t("TAP", 540, 450, 570, 474)])
    f.img = np.full((720, 1280, 3), 255, np.uint8)
    monkeypatch.setattr(nav, "at_home", lambda current: True)
    assert not play._produce_finished(f)


@pytest.mark.parametrize("word", ["OK", "閉じる", "決定", "次へ"])
def test_landscape_generic_dialog_is_not_settlement(monkeypatch, word):
    f = frame({}, [_t("通信エラー", 520, 220, 760, 260), _t(word, 600, 520, 680, 560)])
    f.img = np.full((720, 1280, 3), 255, np.uint8)
    f.has_dialog = True
    monkeypatch.setattr(nav, "at_home", lambda current: False)
    assert not finish.is_settlement_frame(f)
    assert not play._produce_finished(f)


def test_real_frame_confirm_wins():
    """实机帧（Windows DMM 11-30）：确认框认得出（SIMD 还会读到下层选照片页的标题，就是 N118 的成因；Vision 读不到那行）。"""
    from pathlib import Path

    from hiro.runtime import photo_pick
    from hiro.vision.ocr import screen_texts

    import cv2

    p = Path(__file__).with_name("fixtures") / "pages" / "photo-confirm-over-page-dmm-20261130.jpg"
    if not p.exists():
        pytest.skip(f"没有 {p.name}")
    texts = [t.text for t in screen_texts(cv2.imread(str(p)))]
    assert photo_pick.is_photo_confirm(texts)
