"""等人期间（未读剧情 / LIVE / 选照片 / 再挑戦）用户点了「手动接管」或「暂停」：不计时、不关游戏、不点画面，点「继续」后重新计时。

实机（2026-12-30 H.I.F）：12:35:08 遇到未读剧情等人，12:35:48 点了接管，12:39:21 还是按剧情没推进关了游戏。
等人的时间按暂停计（pause_flag.hold），看守以为已经在暂停，用户的旗标一直没送到暂停关口。
走真的 Runtime / 暂停关口 / scenes.unread_confirm，设备、文字、时钟是假的。"""

import contextlib
import functools
from types import SimpleNamespace as NS

from hiro.loop import pause_flag
from hiro.runtime import UNKNOWN, Runtime, finish, guard, live_mode, photo_pick, scenes, unread_story
from hiro.runtime import retry_handoff as rh
from hiro.runtime.frame import Frame
from hiro.vision.ocr import Box

import numpy as np
import pytest

LIMIT = 60
AWAY = 1000.0  # 用户离开多久才点「继续」
BAR = [("ログ", 1220), ("AUTO", 1220), ("SKIP", 1220), ("早送り", 1220)]
PAGES = {
    "dialog": [("スキップ確認", 300), ("未読のコミュです", 500), ("キャンセル", 1000), ("決定", 1001)],
    "commu": [("おはようございます", 1000), *BAR],
    "home": [("プロデュース", 900), ("ホーム", 1200)],
    "song": [("Campus mode!!", 200), ("TAP TO START", 650)],
    "playing": [("SKIP", 60)],
    "photo": [("メモリーにするフォト", 100), ("次へ", 1157)],
    "result": [("再挑戦", 1100)],
    "prompt": [("横画面で開始", 300), ("TAP TO START", 900)],
}
NAMES = list(PAGES)


class World:
    """假游戏 + 假时钟 + 假的用户。at：等人开始后第几秒点接管 / 暂停；away：停稳后做什么；之后点「继续」。"""

    name = "fake"

    def __init__(self, monkeypatch, tmp_path, page):
        self.t, self.page, self.taps, self.closed, self.stops = 0.0, page, [], [], []
        self.at: list[float] = []
        self.away = lambda: None
        self.manual = True
        self.flag, self.wait_file = tmp_path / "pause.flag", tmp_path / "wait.txt"
        monkeypatch.setattr(pause_flag, "ENABLED", True)
        monkeypatch.setattr(pause_flag, "FLAG", self.flag)
        monkeypatch.setattr(pause_flag, "_state", {"since": None, "total": 0.0})
        monkeypatch.setattr(guard, "check_tap", lambda *a: None)
        monkeypatch.setattr(Frame, "has_dialog", False)
        monkeypatch.setattr(Frame, "texts", property(lambda f: boxes(f.img)))
        monkeypatch.setattr(scenes, "screen_texts", boxes)
        monkeypatch.setattr(unread_story, "read_screen", lambda img, classify=None: _screen(img))
        monkeypatch.setattr(unread_story, "_save_frame", lambda *a, **k: None)
        monkeypatch.setattr(unread_story, "_over", [float("-inf"), None])
        monkeypatch.setattr(unread_story, "_allow_until", [0.0])
        self.env = {"HIRO_UNREAD_STORY": "stop", "HIRO_UNREAD_TIMEOUT_S": str(LIMIT), "HIRO_LIVE_TIMEOUT_S": str(LIMIT),
                    "HIRO_RETRY_HANDOFF_TIMEOUT_S": str(LIMIT), "HIRO_PHOTO_TIMEOUT_S": str(LIMIT),
                    "HIRO_WAIT_FILE": str(self.wait_file), "HIRO_NOTIFY": "0", "HIRO_LIVE": "watch"}  # fmt: skip
        self.rt = rt = Runtime(self, lambda img: UNKNOWN, clock=lambda: self.t, sleep=self.sleep, interrupts=())
        rt.flow.watcher.flag = self.flag
        real = rt.flow._go.wait

        def wait(timeout=None):
            if rt.flow._go.is_set():
                return real(timeout)
            self.stops.append((self.t, self.flag.with_suffix(".flag.ready").exists()))
            self.t += AWAY
            self.away()
            if self.manual:
                self.flag.with_suffix(".flag.manual").touch()
            self.flag.unlink()
            return False

        monkeypatch.setattr(rt.flow._go, "wait", wait)
        self.kw = {"clock": lambda: self.t, "notifier": lambda *a: None, "env": self.env}
        self.close = {"close": lambda what, why: self.closed.append((self.t, self.flag.exists()))}

    def screenshot(self):
        i = NAMES.index(self.page)
        img = np.kron(np.random.default_rng(i).integers(0, 255, (16, 9, 3), np.uint8), np.ones((80, 80, 1), np.uint8))
        img[0, 0] = i
        return img.transpose(1, 0, 2).copy() if self.page in ("song", "playing") else img

    def tap(self, x, y):
        self.taps.append((self.t, x, y))
        if self.page == "dialog":
            self.page = "commu"

    def sleep(self, s):
        self.t += s
        if self.at and self.t >= self.at[0]:
            self.at.pop(0)
            self.flag.touch()

    def story(self, monkeypatch):
        monkeypatch.setattr(unread_story, "handle", functools.partial(unread_story.handle, **{**self.kw, **self.close}))
        with self.rt.step_scope():
            return scenes.unread_confirm(self.rt)


def _screen(img):
    s = unread_story.Screen(items(img))
    s.portrait = img.shape[0] >= img.shape[1]
    s.page = {"home": "home"}.get(NAMES[int(img[0, 0, 0])])
    return s


def items(img):
    return [*PAGES[NAMES[int(img[0, 0, 0])]]]


def boxes(img):
    x = 1200 if NAMES[int(img[0, 0, 0])] == "playing" else 350
    return [NS(text=t, rect=Box(x - 50, y - 10, x + 50, y + 10), conf=1.0) for t, y in items(img)]


@pytest.fixture
def make(monkeypatch, tmp_path):
    return functools.partial(World, monkeypatch, tmp_path)


def test_takeover_right_after_cancel_looks_again_then_waits_in_full(make, monkeypatch):
    """点完「キャンセル」、还没开始等人的几秒里就接管了：继续后交回主循环重新看画面；还是未读剧情就再停下、等满整个时限。"""
    from hiro.runtime.loop import TakeoverInterrupted

    w = make("dialog")
    w.at = [1]
    with pytest.raises(TakeoverInterrupted):
        w.story(monkeypatch)
    assert len(w.stops) == 1 and w.stops[0][1] and w.t >= AWAY and w.closed == [] and not pause_flag.paused()
    w.page, again = "dialog", w.t  # 主循环重判：点 SKIP，又弹未读确认框
    with pytest.raises(unread_story.UnreadStoryTimeout):
        w.story(monkeypatch)
    assert w.closed[0][0] >= again + LIMIT


@pytest.mark.parametrize(
    ("at", "manual"), [(1, False), *((at, m) for at in (5, 30, LIMIT, LIMIT + 3) for m in (True, False))]
)
def test_story_wait_stops_for_the_user_and_restarts_the_timer(make, monkeypatch, at, manual):
    w = make("dialog")
    w.at, w.manual = [at], manual
    with pytest.raises(unread_story.UnreadStoryTimeout):
        w.story(monkeypatch)
    assert len(w.stops) == 1 and w.stops[0][1]  # 停稳了，界面显示得出（pause_ready）
    resumed = w.stops[0][0] + AWAY
    assert len(w.closed) == 1 and w.closed[0][0] >= resumed + LIMIT  # 继续后重新等满整个时限
    assert w.closed[0][0] <= resumed + LIMIT + 15  # 还是没人看：照旧关
    assert len(w.taps) == 1  # 只点过「キャンセル」
    assert not pause_flag.paused()


def test_flag_seen_before_the_wait_begins_still_restarts_the_timer(make, monkeypatch):
    """发通知那会儿就点了接管、后台看守已经看到了旗标：停完照样重新计时。"""
    w = make("dialog")
    w.kw["notifier"] = lambda *a: (w.flag.touch(), w.rt.flow.watcher.tick())
    with pytest.raises(unread_story.UnreadStoryTimeout):
        w.story(monkeypatch)
    assert len(w.stops) == 1 and w.stops[0][1] and w.closed[0][0] >= w.stops[0][0] + AWAY + LIMIT


def test_story_wait_can_be_paused_again_and_again(make, monkeypatch):
    w = make("dialog")
    w.at = [30, AWAY + 80, 2 * AWAY + 140]
    with pytest.raises(unread_story.UnreadStoryTimeout):
        w.story(monkeypatch)
    assert len(w.stops) == 3 and w.closed[0][0] >= w.stops[-1][0] + AWAY + LIMIT


@pytest.mark.parametrize("manual", [True, False])
def test_story_finished_while_paused_goes_on_only_after_resume(make, monkeypatch, manual):
    w = make("dialog")
    w.at, w.manual, w.away = [30], manual, lambda: setattr(w, "page", "home")
    assert w.story(monkeypatch) is True
    assert len(w.stops) == 1 and w.t > w.stops[0][0] + AWAY and w.closed == [] and len(w.taps) == 1
    assert not w.wait_file.exists() and not pause_flag.paused()


def test_wait_file_deleted_while_paused_waits_for_resume(make, monkeypatch):
    w = make("dialog")
    w.at, w.away = [30], w.wait_file.unlink
    assert w.story(monkeypatch) is True
    assert len(w.stops) == 1 and w.closed == []
    assert unread_story.allow_skip(w.t + 1)  # 「跳过这段」的时间从继续之后算


def test_story_without_pause_still_closes_on_time(make, monkeypatch):
    w = make("dialog")
    with pytest.raises(unread_story.UnreadStoryTimeout):
        w.story(monkeypatch)
    assert w.stops == [] and LIMIT <= w.closed[0][0] <= LIMIT + 15


def test_outer_step_does_not_go_on_with_the_old_picture(make, monkeypatch):
    """等人时被接管过：外层步骤手上的坐标是接管前的，回去后不能照着点。"""
    from hiro.runtime.loop import TakeoverInterrupted

    w = make("dialog")
    w.at, w.away = [30], lambda: setattr(w, "page", "home")
    with w.rt.step_scope():
        w.story(monkeypatch)
        n = len(w.taps)
        with pytest.raises(TakeoverInterrupted):
            w.rt.device.tap(1, 1)
    assert len(w.taps) == n


@pytest.mark.parametrize("setting", ["skip", "S,A,B,X", "stop"])
@pytest.mark.parametrize("mode", ["play", "watch", "pick", "auto"])
def test_live_right_after_a_story_ignores_the_story_setting(make, monkeypatch, mode, setting):
    """剧情 / 演出一结束就横屏开播（12-17 选拔突破后）：HIRO_LIVE 照做，和未读剧情设置无关，等人期间开播的也一样。"""
    w = make("dialog")
    w.env.update(HIRO_UNREAD_STORY=setting, HIRO_LIVE=mode)
    monkeypatch.setenv("HIRO_UNREAD_STORY", setting)
    monkeypatch.setenv("HIRO_WAIT_FILE", str(w.wait_file))
    w.rt.family = "hif"
    songs = []
    driver = live_mode.LiveDriver(**{k: w.kw[k] for k in ("env", "clock")}, notifier=lambda *a: songs.append(a),
                                  close=w.close["close"])  # fmt: skip
    watch = live_mode.watch_wait
    monkeypatch.setattr(
        live_mode, "watch_wait", functools.partial(watch, clock=lambda: w.t, sleep=lambda s: w.sleep(s))
    )
    monkeypatch.setattr(live_mode, "_driver", [driver])
    real_tap, real_sleep, lives = w.tap, w.sleep, []

    def tap(x, y):
        landscape = w.page in ("song", "playing")
        real_tap(x, y)
        if landscape:
            lives.append((w.page, x, y))
            w.page = "playing" if w.page == "song" else "home"

    def sleep(s):
        real_sleep(s)
        if w.page == "commu" and w.t > 20:
            w.page = "song"
        elif w.page == "song" and mode == "watch" and w.t > 40:
            w.page = "playing"  # 用户自己点了开始
        elif w.page == "playing" and w.t > 200:
            w.page = "home"

    w.tap, w.sleep, w.rt.sleep = tap, sleep, sleep
    monkeypatch.setattr(w.rt.device, "tap", tap)
    monkeypatch.setattr(unread_story, "handle", functools.partial(unread_story.handle, **{**w.kw, **w.close}))
    with w.rt.step_scope():
        scenes.first_run_settings(w.rt, NS(texts=boxes(w.screenshot())))
    if setting == "skip":  # 剧情跳过了，LIVE 由主循环处理
        w.page = "song"
        while w.page != "home":
            with w.rt.step_scope():
                scenes.live_start(w.rt, w.rt.screen.shot())
            sleep(3)
    assert w.closed == [] and w.page == "home"
    want = {"play": ["song"], "watch": [], "pick": ["song", "playing"], "auto": ["song", "playing"]}[mode]
    assert [p for p, *_ in lives] == want and len(songs) == (mode == "watch")
    assert not unread_story.allow_skip(w.t)  # LIVE 的等人文件没了，不能当成同意跳过剧情


@pytest.mark.parametrize("mode", ["play", "watch"])
def test_live_starting_right_after_cancel_does_not_wait_for_a_story(make, monkeypatch, mode):
    """点キャンセル后几秒内就横屏开播：剧情已经完了，不通知等剧情，交回主循环按 HIRO_LIVE 处理。"""
    w = make("dialog")
    w.env["HIRO_LIVE"] = mode
    w.rt.family = "hif"
    w.kw["notifier"] = lambda *a: pytest.fail("不该通知等剧情")
    real = w.tap

    def tap(x, y):
        real(x, y)
        w.page = "song"

    monkeypatch.setattr(w.rt.device, "tap", tap)
    assert w.story(monkeypatch) is True and w.page == "song" and w.closed == []


def _story_with_live(w, monkeypatch, live_start):
    """等人 20 秒后开播，200 秒后回首页。"""
    w.env["HIRO_LIVE"], w.rt.family = "play", "hif"
    monkeypatch.setattr(live_mode, "_driver", [live_mode.LiveDriver(env=w.env, clock=lambda: w.t)])

    def sleep(s):
        w.t += s
        if w.page == "commu" and w.t > 20:
            w.page = "playing"
        elif w.page == "playing" and w.t > 200:
            w.page = "home"

    w.rt.sleep = sleep
    monkeypatch.setattr(scenes, "live_start", live_start)
    assert w.story(monkeypatch) is True


def test_deleting_the_wait_file_during_a_live_beat_counts(make, monkeypatch):
    w = make("dialog")

    def live_start(rt, frame):
        if w.t > 40:
            w.wait_file.unlink(missing_ok=True)  # 正在处理这一拍 LIVE 时用户删了文件

    _story_with_live(w, monkeypatch, live_start)
    assert w.t < 60 and unread_story.allow_skip(w.t)


def test_live_beat_error_does_not_end_the_wait(make, monkeypatch):
    w, calls = make("dialog"), []

    def live_start(rt, frame):
        calls.append(1)
        raise RuntimeError("截图失败")

    _story_with_live(w, monkeypatch, live_start)
    assert len(calls) > 5 and w.t > 200 and not w.wait_file.exists()


def test_live_after_a_takeover_can_still_be_started(make, monkeypatch):
    """等剧情时接管过、点了继续，之后开播的 LIVE 照样点得动开始（点击不能一直算成按旧画面做的）。"""
    w = make("dialog")
    w.at, w.env["HIRO_LIVE"], w.rt.family = [10], "play", "hif"
    monkeypatch.setattr(live_mode, "_driver", [live_mode.LiveDriver(env=w.env, clock=lambda: w.t)])
    real_sleep, real_tap = w.rt.sleep, w.tap

    def sleep(s):
        real_sleep(s)
        if w.page == "commu" and w.t > AWAY + 30:
            w.page = "song"
        elif w.page == "playing":
            w.page = "home"

    def tap(x, y):
        real_tap(x, y)
        if w.page == "song":
            w.page = "playing"

    w.tap, w.rt.sleep = tap, sleep
    assert w.story(monkeypatch) is True
    assert w.stops and w.page == "home" and w.closed == []


def test_live_wait_file_used_up_before_an_error_is_not_consent(make, monkeypatch):
    """HIRO_LIVE=watch 的等人文件被用户删掉（这场不看），接着点击失败：不能当成同意跳过剧情。"""
    from hiro.devices.base import DeviceError

    w, done = make("dialog"), []

    def live_start(rt, frame):
        if not done:
            done.append(1)
            live_mode.driver().waits += 1
            w.wait_file.unlink()
            raise DeviceError("点击失败")

    _story_with_live(w, monkeypatch, live_start)
    assert done and w.t > 200 and not unread_story.allow_skip(w.t)


def test_line_with_a_game_word_and_a_misread_bar_still_waits(make, monkeypatch):
    """台词里有「レッスン」、底栏漏读「早送り」：还是剧情，照常通知。"""
    w, notes = make("dialog"), []
    w.kw["notifier"] = lambda *a: notes.append(a)
    monkeypatch.setitem(PAGES, "commu", [("レッスン、頑張りましょう", 1000), *BAR[:3]])
    with contextlib.suppress(unread_story.UnreadStoryTimeout):
        w.story(monkeypatch)
    assert len(notes) == 1


def test_unrecognised_scene_that_ended_after_cancel_does_not_notify(make, monkeypatch):
    """过场演出没来得及认出就弹了框：点キャンセル后几秒内它自己放完、到了认得出的游戏页，不通知。"""
    w = make("dialog")
    w.kw["notifier"] = lambda *a: pytest.fail("不该通知")
    real = w.tap

    def tap(x, y):
        real(x, y)
        w.page = "home"

    monkeypatch.setattr(w.rt.device, "tap", tap)
    assert w.story(monkeypatch) is True


def _live(w):
    from hiro.devices import active

    active.use(w.rt)
    try:
        with w.rt.step_scope():
            return live_mode.watch_wait(items=lambda: _song(w), sleep=w.sleep, **w.kw, **w.close)
    finally:
        active.use(None)


def _song(w):
    img = w.rt.screen.shot().img
    return img.shape[1], img.shape[0], [(t, (640, y)) for t, y in items(img)]


@pytest.mark.parametrize("at", [1, 30, LIMIT - 1])
def test_live_wait_stops_for_the_user(make, at):
    w = make("song")
    w.at = [at]
    with pytest.raises(live_mode.LiveWatchTimeout):
        _live(w)
    assert len(w.stops) == 1 and w.stops[0][1] and w.closed[0][0] >= w.stops[0][0] + AWAY + LIMIT
    w = make("song")
    w.at, w.away = [at], lambda: setattr(w, "page", "home")
    assert _live(w) == "user" and w.closed == [] and w.taps == []


def test_live_not_watched_survives_the_step_being_redone(make):
    """删等人文件 = 这场不看；接管过时点开始会被作废、重做这一步，不能又从头等人。"""
    w = make("song")
    d = live_mode.LiveDriver(env=w.env, clock=lambda: w.t, sleep=w.sleep, notifier=lambda *a: None, **w.close)
    w.sleep = lambda s, real=w.sleep: (real(s), w.t > 40 and w.wait_file.unlink(missing_ok=True))
    d.wait_kw["sleep"] = w.sleep
    d.wait_kw["clock"] = lambda: w.t
    taps = []
    assert d.step(*_song(w), lambda *a: taps.append(a), lambda: _song(w)) == "start"
    w.t += 1
    assert d.step(1280, 720, [("", (0, 0))], lambda *a: taps.append(a), lambda: _song(w)) != "watched"
    assert d.skip_this and d.watched


def test_photo_wait_stops_for_the_user(make, monkeypatch):
    monkeypatch.setattr(photo_pick, "_auto_until", [0.0])
    monkeypatch.setattr(photo_pick, "_quiet_until", [0.0])
    w = make("photo")
    w.at = [30]
    monkeypatch.setattr(photo_pick, "wait", functools.partial(photo_pick.wait, sleep=w.sleep, **w.kw))
    with w.rt.step_scope():
        assert finish._wait_photo(w.rt, w.rt.screen.shot(), LIMIT * 5, lambda: None) == "timeout"
    assert len(w.stops) == 1 and w.stops[0][1] and w.t >= w.stops[0][0] + AWAY + LIMIT and w.taps == []


@pytest.mark.parametrize(("after", "want"), [("passed", "user"), ("failed", "auto")])
def test_retry_handoff_stops_for_the_user_and_rereads_the_result(make, after, want):
    """接管期间你可能亲手打完了一场：继续后要读突破 / 敗退，不能当成还是交接前那张敗退页去点再挑戦。"""
    from hiro.devices import active

    w = make("result")
    now, info = ["failed"], {}
    w.at, w.away = [30], lambda: now.__setitem__(0, after)

    def look(outcome):
        w.rt.screen.shot()
        return now[0] if outcome else "result"

    active.use(w.rt)
    try:
        with w.rt.step_scope():
            got = rh.wait("qualify-2", look=look, sleep=w.sleep, info=info, **w.kw)
    finally:
        active.use(None)
    assert got == want and info == {"tried": True, "outcome": after}
    assert len(w.stops) == 1 and w.stops[0][1] and w.t >= w.stops[0][0] + AWAY
    if want == "auto":
        assert w.t >= w.stops[0][0] + AWAY + LIMIT


def test_flag_and_hold_are_counted_apart(monkeypatch, tmp_path):
    """旗标先撤、还在等人：仍按暂停计；等人先结束、旗标还在：也仍按暂停计。"""
    monkeypatch.setattr(pause_flag, "_state", {"since": None, "total": 0.0})
    flag, calls = tmp_path / "p.flag", []
    flow = NS(request_pause=lambda: calls.append("pause"), request_resume=lambda: calls.append("resume"))
    w = pause_flag.Watcher(flow, flag=flag)
    with pause_flag.hold():
        flag.touch()
        w.tick()
        assert calls == ["pause"]
        flag.unlink()
        w.tick()
        assert calls == ["pause", "resume"] and pause_flag.paused()
        flag.touch()
        w.tick()
    assert pause_flag.paused()
    flag.unlink()
    w.tick()
    assert calls == ["pause", "resume"] * 2 and not pause_flag.paused()


# ---------------------------------------------------------------- 等人返回之后的整条链（执行层 + 主循环）
@pytest.fixture
def using(monkeypatch):
    from hiro.devices import active

    yield active.use
    active.use(None)


def _core(w, monkeypatch, now):
    """停在选拔结算页的 HifCore；now[0]：玩家行是不是「突破」。"""
    import hiro.produce.hif as hif
    import hiro.vision.hif as vh

    for k, v in {**w.env, "HIRO_RETRY_HANDOFF": "1"}.items():
        monkeypatch.setenv(k, v)
    on_result = lambda img: NAMES[int(img[0, 0, 0])] == "result"  # noqa: E731
    core = hif.HifCore.__new__(hif.HifCore)
    core.rec = NS(log=lambda *a, **k: None)
    core.s = NS(observe=lambda **k: None, note=lambda *a: None)
    core.exam_count = 2
    core._finals_retry = lambda *a: False
    core._retries_so_far = lambda label: 0
    monkeypatch.setattr(hif, "retry_button_greyed", lambda *a: False)
    core._record_round_result = lambda *a: None
    monkeypatch.setattr(vh, "is_hif_result", on_result)
    monkeypatch.setattr(vh, "is_hif_exam", lambda img: NAMES[int(img[0, 0, 0])] == "commu")
    monkeypatch.setattr(vh, "read_hif_result", lambda img: {"passed": now[0], "score": 1})
    monkeypatch.setattr(hif, "screen_texts", boxes)
    monkeypatch.setattr(hif.ops, "wait_change", lambda *a, **k: None)
    monkeypatch.setattr(hif.ops, "wait_stable", lambda *a, **k: NS(img=None))
    nxt = NS(center=(600, 1200), rect=NS(xywh=(0, 0, 1, 1)))
    monkeypatch.setattr(
        hif, "tpl", lambda n: NS(find=lambda img: nxt if n == "Common.ButtonNext" and on_result(img) else None)
    )
    monkeypatch.setattr(rh, "wait", functools.partial(rh.wait, sleep=w.sleep, **w.kw))
    return core


def _step(w, do):
    from hiro.runtime import DONE, PageHit

    w.rt.classify = lambda img: PageHit("HIF_EXAM", "t")
    w.rt.handlers = {"HIF_EXAM": lambda rt, f, hit: (do(), DONE)[1]}
    return w.rt.step()


def test_passed_during_takeover_then_next_is_tapped(make, monkeypatch, using):
    """再挑戦交接时接管、亲手打过线，点「继续」：照新画面点「次へ」走出结算页。"""
    w, now = make("result"), [False]
    w.at, w.away = [30], lambda: now.__setitem__(0, True)
    core = _core(w, monkeypatch, now)
    w.tap = lambda x, y: (w.taps.append((x, y)), setattr(w, "page", "home"))
    using(w.rt)
    _step(w, lambda: core._finish_exam("qualify-2"))
    assert len(w.stops) == 1 and w.taps == [(600, 1200)]


@pytest.mark.parametrize("blip", [False, True])  # True：交回后紧接着的一帧没认出考试（选中卡的放大图、回合动画）
def test_continue_in_the_middle_of_an_exam_hands_it_back(make, monkeypatch, using, blip):
    """交接时接管、进了考试没打完就点「继续」= 剩下的交给程序：不再当成你在亲手打、干等 45 分钟。"""
    w = make("result")
    w.at, w.away = [30], lambda: setattr(w, "page", "commu")  # 假的考试画面
    core = _core(w, monkeypatch, [False])
    if blip:
        import hiro.vision.hif as vh

        seen, real = [], vh.is_hif_exam
        monkeypatch.setattr(vh, "is_hif_exam", lambda img: real(img) and (seen.append(1) or len(seen) == 1))
    using(w.rt)
    _step(w, lambda: core._finish_exam("qualify-2"))
    assert core.exam_restarted and core.exam_count == 1 and w.taps == []
    assert w.t < w.stops[0][0] + AWAY + LIMIT


def test_old_retry_button_is_not_tapped_after_a_later_pause(make, monkeypatch, using):
    """交回程序、找到「再挑戦」之后又暂停、人离开了结算页：不能照旧坐标点。"""
    w = make("result")
    core = _core(w, monkeypatch, [False])
    w.manual = False
    monkeypatch.setattr(rh, "wait", lambda *a, info, **k: info.update(tried=True, outcome="failed") or "auto")
    real = core._still_failed_after_play

    def still(label):
        w.flag.touch()
        w.away = lambda: setattr(w, "page", "home")
        return real(label)

    core._still_failed_after_play = still
    using(w.rt)
    _step(w, lambda: core._retry_if_failed("qualify-2"))
    assert len(w.stops) == 1 and w.taps == []


def test_exam_live_prompt_not_watched_is_not_asked_again(make, monkeypatch, using):
    """考试层的「横画面で開始」提示：等人时接管、删了等人文件，继续后点开始那一下会作废重做，不能再等一轮、最后关游戏。"""
    from hiro.exec import exam

    w = make("prompt")
    for k, v in w.env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(exam, "screen_texts", boxes)
    monkeypatch.setattr(live_mode, "_driver", [live_mode.LiveDriver(clock=lambda: w.t)])
    monkeypatch.setattr(
        live_mode, "watch_wait", functools.partial(live_mode.watch_wait, sleep=w.sleep, **w.kw, **w.close)
    )
    w.at, w.away = [10], w.wait_file.unlink
    using(w.rt)

    def prompt():
        b = boxes(w.rt.screen.shot().img)
        exam._confirm_dialog(b, [x.text for x in b])

    for _ in range(2):
        _step(w, prompt)
    assert len(w.stops) == 1 and len(w.taps) == 1 and w.closed == []


def test_regen_dialog_wait_restarts_after_pause(make, monkeypatch):
    """再生成 / 钻石确认框等人处理：暂停过就重新等满，不接着用剩下的秒数。"""
    from hiro.brain import farm

    monkeypatch.setattr(farm, "open_regen_dialog", lambda *a: (True, (200, 1100)))
    w = make("home")
    f, t = w.rt.screen.shot(), {}
    for _ in range(3):
        assert finish._regen_dialog(w.rt, f, [], t)
    assert t["regen_wait"] >= 3
    pause_flag._set_flag(True, lambda: None)
    pause_flag._set_flag(False, lambda: None)
    assert finish._regen_dialog(w.rt, f, [], t) and t["regen_wait"] < 3
