"""选拔接本战：「開始確認」页点「H.I.F本戦へ」后弹「AP不足」（实机 2027-01-01 job 20270101-163839-de53：没人处理，180 秒停机；
用户自己喝了 APドリンク 回到「開始確認」页，也不再点）。假游戏按实机帧的文字和坐标走，喝药用真的 ap_refill.refill。"""

from types import SimpleNamespace as NS

from hiro.loop import ap_refill
from hiro.loop.errors import ResumeBlocked
from hiro.runtime import UNKNOWN, Frame, Runtime, nav, opening
from hiro.runtime.loop import TakeoverInterrupted
from hiro.vision.ocr import Box, Text
from hiro.vision.ui_templates import Match

import numpy as np
import pytest

START, ASSIST_OK = (360, 1078), (472, 1160)
REFILL, CANCEL, USE, CLOSE = (523, 1160), (240, 1160), (572, 941), (381, 1160)
WORDS = {
    "page": [("開始確認", 120, 40), ("持ち物を使用しました", 359, 640), ("H.I.F本戦へ", 358, 1078)],
    "short": [("AP不足", 111, 974), ("APが18不足しています", 184, 1055), ("キャンセル", *CANCEL), ("回復する", *REFILL)],
    "list": [("AP不足", 111, 476), ("キャンセル", 239, 663), ("回復する", 522, 663), ("AP回復", 111, 782), ("APドリンク", 289, 923),
             ("使う", *USE), ("閉じる", *CLOSE)],
    "jewel_list": [("AP不足", 111, 476), ("キャンセル", 239, 663), ("回復する", 522, 663), ("AP回復", 111, 782), ("ジュエル", 289, 923), ("使う", *USE), ("閉じる", *CLOSE)],
    "confirm": [("使う", 571, 249), ("閉じる", 381, 468), ("APドリンクを消費して、APを回復しますか?", 355, 677), ("使用数", 138, 902),
                ("0", 328, 905), ("1", 547, 905), ("キャンセル", *CANCEL), ("回復する", *REFILL)],
    "connecting": [("AP回復", 111, 742), ("閉じる", 380, 1119), ("CONNECTING", 640, 1263)],
    "assist": [("アシストモードでプロデュース開始します", 292, 926), ("キャンセル", 239, 1158), ("決定", 522, 1158)],
    "loading": [],
    "produce": [],
}  # fmt: skip
SEEN = {
    "page": {opening.FINALS_START_BUTTON: START, "Produce.TextStepIndicator4Or2": (65, 49)},
    "short": {"Produce.TextAPInsufficient": (114, 974)},
    "assist": {"Common.ButtonConfirm": ASSIST_OK},
}


class Game:
    name = "fake"

    def __init__(self, *, ap=2, drinks=True, assist=False, per_drink=20):
        self.state, self.ap, self.drinks, self.assist, self.per_drink = "page", ap, drinks, assist, per_drink
        self.now, self.taps, self.drunk, self.started = 0.0, [], 0, 0
        self.later = []  # [(时刻, 状态)]：到点自己换画面（动画、读取、用户在游戏里点的）
        self.lose = []  # [(状态, 坐标)]：这一下丢掉（DMM 后台点击偶尔丢），各丢一次

    def sleep(self, s):
        self.now += s
        while self.later and self.later[0][0] <= self.now:
            self.state = self.later.pop(0)[1]

    def screenshot(self):
        return np.zeros((1280, 720, 3), np.uint8)

    def begin(self):
        self.started += 1
        self.state = "loading"
        self.later = [(self.now + 2, "produce")]

    def tap(self, x, y):
        self.taps.append((self.state, x, y))
        s, at = self.state, (x, y)
        if (s, at) in self.lose:
            self.lose.remove((s, at))
            return
        if s == "page" and at == START:
            if self.ap < 20:
                self.state = "loading"  # 弹框淡入的那一下什么都认不出
                self.later = [(self.now + 2, "short")]
            elif self.assist:
                self.state = "assist"
            else:
                self.begin()
        elif s == "assist" and at == ASSIST_OK:
            self.begin()
        elif s == "short":
            self.state = {REFILL: "list" if self.drinks else "jewel_list", CANCEL: "page"}.get(at, s)
        elif s in ("list", "jewel_list"):
            self.state = {USE: "confirm", CLOSE: "short"}.get(at, s)
        elif s == "confirm" and at == REFILL:
            self.ap += self.per_drink
            self.drunk += 1
            self.state = "connecting"
            self.later = [(self.now + 1.2, "page")]  # 实机：喝完列表和 AP不足 框一起自己关掉
        elif s == "confirm" and at == CANCEL:
            self.state = "list"


@pytest.fixture
def world(monkeypatch):
    def make(**kw):
        g = Game(**kw)
        rt = Runtime(g, lambda img: UNKNOWN, clock=lambda: g.now, sleep=g.sleep)

        def shot():
            f = Frame(np.zeros((1280, 720, 3), np.uint8), g.now)
            words = [Text(t, Box(x - 40, y - 15, x + 40, y + 15)) for t, x, y in WORDS[g.state]]
            f.__dict__.update(texts=words, has_dialog=False, dialog=None, seen=SEEN.get(g.state, {}), state=g.state)
            rt.screen.frame = f
            return f

        rt.screen.shot = shot
        monkeypatch.setattr(opening, "_ocr", lambda img: [(t.text, 1.0, tuple(t.rect)) for t in shot().texts])
        return g, rt

    monkeypatch.setattr(nav, "find", lambda f, n, **kw: Match(Box(*(p := f.seen[n]), p[0] + 1, p[1] + 1), 0.9)
                        if n in getattr(f, "seen", {}) else None)  # fmt: skip
    monkeypatch.setattr("hiro.runtime.guard.word_at", lambda f, x, y: None)
    monkeypatch.setattr(opening, "_in_produce", lambda rt, f: f.state == "produce")
    monkeypatch.setattr(opening, "check_main_memory", lambda rt, expect: None)
    return make


@pytest.mark.parametrize("assist", [False, True])
def test_short_of_ap_drinks_then_starts(world, assist):
    g, rt = world(assist=assist)
    assert opening.prepare(rt, "main", idol="x") is True
    assert (g.drunk, g.started, g.state) == (1, 1, "produce")
    assert ("page", *CLOSE) not in g.taps and (
        "page",
        380,
        1119,
    ) not in g.taps  # 列表自己关了：不在开始页上补点「閉じる」


def test_enough_ap_starts_once_without_drinking(world):
    g, rt = world(ap=50, assist=True)
    assert opening.prepare(rt, "main", idol="x") is True
    assert (g.drunk, g.started, len(g.taps)) == (0, 1, 2)


def test_jewel_only_cancels_and_stops_with_reason(world):
    g, rt = world(drinks=False)
    with pytest.raises(ResumeBlocked, match="AP 不足，APドリンク 没补上"):
        opening.prepare(rt, "main", idol="x")
    assert g.started == g.drunk == 0 and not any(s == "jewel_list" and (x, y) == USE for s, x, y in g.taps)
    assert g.now < 60  # 不空等 180 秒


def test_still_short_after_one_refill_stops(world):
    g, rt = world(per_drink=5)
    with pytest.raises(ResumeBlocked, match="仍然 AP 不足"):
        opening.prepare(rt, "main", idol="x")
    assert g.drunk == 1 and g.started == 0


def test_old_short_dialog_left_after_drinking_is_cancelled_not_judged(world):
    """喝完列表关了、点开始那次弹的「AP不足」旧框还留着：取消掉再点开始，不当成「喝过仍不足」停下，也不再喝。"""
    g, rt = world()
    tap = g.tap

    def sticky(x, y):
        was = g.state
        tap(x, y)
        if was == "confirm" and g.state == "connecting":
            g.later = [(g.now + 1.2, "short")]

    rt.raw_device.tap = sticky
    assert opening.prepare(rt, "main", idol="x") is True
    assert (g.drunk, g.started) == (1, 1)


@pytest.mark.parametrize("lost", [("short", REFILL), ("list", USE), ("confirm", REFILL)])
def test_one_lost_tap_is_retried(world, lost):
    g, rt = world()
    g.lose = [lost]
    assert opening.prepare(rt, "main", idol="x") is True
    assert (g.drunk, g.started) == (1, 1) and g.now < 60


def test_lost_cancel_on_the_old_dialog_is_retried(world):
    g, rt = world()
    tap = g.tap

    def sticky(x, y):
        was = g.state
        tap(x, y)
        if was == "confirm" and g.state == "connecting":
            g.later, g.lose = [(g.now + 1.2, "short")], [("short", CANCEL)]

    rt.raw_device.tap = sticky
    assert opening.prepare(rt, "main", idol="x") is True
    assert (g.drunk, g.started) == (1, 1)


def test_confirm_box_that_never_closes_is_not_counted_as_drunk(world):
    g, rt = world()
    g.lose = [("confirm", REFILL)] * 9
    with pytest.raises(ResumeBlocked, match="没补上：点了「回復する」确认框还在"):
        opening.prepare(rt, "main", idol="x")
    assert g.drunk == g.started == 0 and g.state == "page" and g.now < 90


def test_user_started_during_takeover_hands_over_to_main_loop(world, monkeypatch):
    """接管期间用户自己喝了药、点了开始，点继续时还在读取：本战已经开了，不停机，也不再点。"""
    g, rt = world()

    def refill(*a, **k):
        g.state, g.later = "loading", [(g.now + 15, "produce")]
        raise TakeoverInterrupted

    monkeypatch.setattr(ap_refill, "refill", refill)
    monkeypatch.setattr(opening, "_loading_beat", lambda f: f.state == "loading")
    assert opening.prepare(rt, "main", idol="x") is True
    assert g.started == 0 and len(g.taps) == 1


def test_takeover_ending_on_another_page_still_stops(world, monkeypatch):
    """接管后停在商店之类的页：没看到读取画面，不当成本战已经开始。"""
    g, rt = world()

    def refill(*a, **k):
        g.state = "loading"
        raise TakeoverInterrupted

    monkeypatch.setattr(ap_refill, "refill", refill)
    monkeypatch.setattr(opening, "_loading_beat", lambda f: False)
    with pytest.raises(ResumeBlocked, match="无法继续开局"):
        opening.prepare(rt, "main", idol="x")
    assert g.now < 30


def test_retry_never_confirms_a_jewel_box_opened_by_the_user(world):
    """点了「AP不足」的「回復する」后用户自己点开了ジュエル的确认框：重试不能点它的「回復する」。"""
    g, rt = world()
    WORDS["jewel_box"] = [
        ("ジュエルを消費して、APを回復しますか?", 355, 677),
        ("キャンセル", *CANCEL),
        ("回復する", *REFILL),
    ]
    tap = g.tap

    def user_opens(x, y):
        was = g.state
        tap(x, y)
        if (was, x, y) == ("short", *REFILL):
            g.state = "jewel_box"
        elif (was, x, y) == ("jewel_box", *CANCEL):
            g.state = "page"

    rt.raw_device.tap = user_opens
    try:
        with pytest.raises(ResumeBlocked, match="没补上"):
            opening.prepare(rt, "main", idol="x")
    finally:
        del WORDS["jewel_box"]
    assert ("jewel_box", *REFILL) not in g.taps and g.started == 0


def test_closing_dialogs_has_a_total_limit_while_connecting(world):
    g, rt = world()
    g.state = "connecting"
    with pytest.raises(ResumeBlocked, match="还没关掉"):
        opening._close_ap_dialogs(rt)
    assert g.taps == [] and g.now < 60


def test_user_drinks_while_program_waits(world, monkeypatch):
    """程序没来得及补、用户自己喝了：画面回到「開始確認」页就接着点开始。"""
    g, rt = world()

    def refill(*a, **k):  # 用户抢先点掉了弹窗
        g.ap, g.state = 22, "page"
        return {"ok": False, "drinks": 0, "shortfall": None, "error": "没看到「AP不足」弹窗"}

    monkeypatch.setattr(ap_refill, "refill", refill)
    assert opening.prepare(rt, "main", idol="x") is True
    assert g.started == 1


def test_page_comes_back_without_any_dialog_seen(world):
    """点了开始、画面离开过又回到「開始確認」页（弹窗被用户处理掉了）：停稳了再点，不交给没有处理器的主循环。"""
    g, rt = world(ap=50)
    begin, first = g.begin, []

    def flaky():
        if first:
            return begin()
        first.append(1)
        g.state, g.later = "loading", [(g.now + 4, "page")]

    g.begin = flaky
    assert opening.prepare(rt, "main", idol="x") is True
    assert g.started == 1


@pytest.mark.parametrize("left_at", ["short", "list", "confirm", "page"])
def test_takeover_while_short_of_ap_goes_on_after_resume(world, monkeypatch, left_at):
    """补 AP 中途被接管；用户点继续时停在哪一层弹窗、还是已经自己喝完回到开始页，都接着补 / 点开始。"""
    g, rt = world()
    real, hits = ap_refill.refill, []

    def refill(*a, **k):
        if hits:
            return real(*a, **k)
        hits.append(1)
        g.state = left_at
        if left_at == "page":
            g.ap = 22
        raise TakeoverInterrupted

    monkeypatch.setattr(ap_refill, "refill", refill)
    assert opening.prepare(rt, "main", idol="x") is True
    assert g.started == 1 and g.drunk == (0 if left_at == "page" else 1)


def test_start_page_under_connecting_is_not_pressed_again(world):
    """点「決定」后框先关掉、开始页还垫在下面等通信（CONNECTING）：不当成回到了开始页，不重复开局。"""
    g, rt = world(ap=50, assist=True)
    WORDS["page_net"], SEEN["page_net"] = [*WORDS["page"], ("CONNECTING", 640, 1263)], SEEN["page"]

    def begin():
        g.started += 1
        g.state, g.later = "page_net", [(g.now + 8, "loading"), (g.now + 10, "produce")]

    g.begin = begin
    try:
        assert opening.prepare(rt, "main", idol="x") is True
    finally:
        del WORDS["page_net"], SEEN["page_net"]
    assert g.started == 1 and [t for t in g.taps if t[0] == "page_net"] == []


def test_refill_does_not_tap_close_on_a_list_that_closes_itself():
    """实机帧 00197 → 00198：点确认框的「回復する」后列表还在往下滑、半秒后连同 AP不足 框一起关掉。滑动中不点「閉じる」，
    不然落在下面开始页的「H.I.F本戦へ」(360,1078) 上。停稳的列表照旧点。"""
    now, seq, clicks = NS(t=0.0), [], []
    mk = lambda ws: [(t, 1.0, (x - 40, y - 15, x + 40, y + 15)) for t, x, y in ws]  # noqa: E731
    sliding = [("AP回復", 111, 742), ("閉じる", 380, 1119)]

    def run(after):
        now.t, clicks[:] = 0.0, []
        seq[:] = [mk(w) for w in (WORDS["short"], WORDS["list"], WORDS["confirm"], WORDS["confirm"], *after)]
        r = ap_refill.refill(lambda: seq.pop(0) if len(seq) > 1 else seq[0], lambda x, y: clicks.append((x, y)), lambda i: i,
                             sleep=lambda s: setattr(now, "t", now.t + s), clock=lambda: now.t, log=lambda m: None)  # fmt: skip
        assert r["ok"] and r["drinks"] == 1
        return clicks[3:]

    assert run([sliding, WORDS["page"]]) == []
    assert run([sliding, WORDS["list"], WORDS["list"]]) == [CLOSE]
