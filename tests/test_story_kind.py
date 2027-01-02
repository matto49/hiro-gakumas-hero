"""未读剧情按类等待 / 跳过（hiro.story_kind + unread_story + scenes）。页签文字和位置取自 12 月实机等人帧的 OCR 读数。"""

from __future__ import annotations

import functools
from types import SimpleNamespace as NS

from hiro import story_kind as sk
from hiro.runtime import play, scenes
from hiro.runtime import unread_story as us
from hiro.vision.ocr import Box, Text

import pytest

SUPPORTS = ("すっかり秋色ですわね", "これが私達の3年間")


@pytest.fixture(autouse=True)
def _names(monkeypatch):
    monkeypatch.setattr(sk, "support_names", lambda: SUPPORTS)


def T(text, x, y):
    return Text(text, Box(x - 20, y - 10, x + 20, y + 10))


def commu(title, x=100):
    return [T("プロデュースコミュ", 99, 50), T(title, x, 79)]


LESSON = [T("圆", 58, 68), T("授業", 118, 69)]
LESSON_HALF = [T("oo", 186, 42), T("授業", 111, 61), T("31/36", 377, 82), T("400", 402, 125)]
SALES_HALF = [T("営業", 110, 62), T("18/31", 377, 82), T("133", 401, 125)]
DEAR = [T("親愛度", 52, 50), T("第31話", 62, 79)]
SUPPORT = [T("すっかり秋色ですわね!", 171, 50), T("きっと、ずっと", 163, 79)]


@pytest.mark.parametrize(
    ("boxes", "family", "kind"),
    [
        (DEAR, "hif", "S"),
        ([T("藤田ことね", 130, 50), T("ガラクタロード1話", 182, 79)], "hif", "S"),
        (SUPPORT, "hif", "S"),
        ([T("これが私達の、3年問", 166, 50), T("番星』はただ一人", 214, 78)], "nia", "S"),  # 错读一个字
        (commu("試験の結果は..."), "hajime", "A"),
        (commu("もう一度一緒に"), "nia", "A"),
        (commu("まだ、終われない"), "hif", "A"),
        ([T("C", 50, 63), T("おでかけ", 138, 69)], "hif", "B"),
        ([T("育成課題達成", 76, 50), T("千里の道も一歩から", 122, 80)], "hajime", "B"),
        (commu("【C End】頂戴したいお言葉"), "hajime", "B"),
        (commu("気になる様子"), "hajime", "B"),
        (commu("第1回『選拔試験』へ"), "hif", "C"),
        (LESSON, "hajime", "B"),
        (LESSON, "hif", "C"),
        ([T("签授業", 110, 68)], "hif", "C"),  # 图标和字读成一框
        (commu("第2回『選抜試験』"), "hif", "C"),  # 末尾的「へ」每次都漏
        (commu("第2回『選抜試験』へ"), "hif", "C"),
        ([*commu("試飲販売"), T("国区", 246, 66)], "nia", "C"),
        (commu("スパリゾートPR"), "nia", "C"),
        # 拿不准的一律 X
        ([], "hif", "X"),
        (LESSON, None, "X"),  # 不知道是哪个模式
        (LESSON, "nia", "X"),
        ([T("授業", 111, 61)], "hif", "X"),  # 后半段、体力没读到：没有剧情标题
        ([T("知らないカード", 171, 50), T("授業", 163, 79)], "hif", "X"),
        ([T("知らないカード", 171, 40), T("授業", 118, 69)], "hif", "X"),
        (commu("サイン"), "nia", "X"),
        ([T("サイン会", 60, 79)], "nia", "X"),
        ([T("H.I.F選抜試験", 111, 59), T("8/40", 376, 82), T("第1回", 110, 116)], "hif", "X"),
    ],
)
def test_classify(boxes, family, kind):
    assert sk.classify(boxes, family).kind == kind


@pytest.mark.parametrize(
    "title",
    [
        "『H.I.F本戦』",
        "『H.I.F本戦』優勝！",
        "いざ『H.I.F本戦』！",
        "『H.I.F選抜試験』突破！",
    ],
)
def test_titles_that_look_like_filler_are_never_filler(title):
    assert sk.classify(commu(title), "hif").kind in ("B", "X")


@pytest.mark.parametrize(
    ("kind", "titles"),
    [
        # 一两句的
        ("C", ["今日は休もう", "中間試験前日", "最終試験前日", "１次オーディション前日", "２次オーディション前日",
               "最終オーディション前日", "第1回『選抜試験』前", "第3回『選拔試験』前", "『本戦』ラウンド2前",
               "『選抜試験』の結果は……", "『H.I.F』本戦の結果は……", "最終評価は……", "最終評価は…"]),
        # 老师讲解的
        ("B", ["追い込みレッスン開始！", "定期公演『初』", "NEXT IDOL AUDITION", "H.I.F選抜試験", "H.I.F本戦",
               "１次オーディション選択", "２次オーディション選択", "最終オーディション選択", "決戦の舞台へ！",
               "いざ！最終試験へ", "いざ！ 中間試験へ"]),
        # 初的考试结果有三十多句，每个偶像不同：标题和上面三个「結果は……」很像
        ("A", ["試験の結果は…", "試験の結果は……", "試験の結果は"]),
        # 只读到一部分的不猜
        ("X", ["の結果は……", "『H.I.F』本戦", "本戦の結果は……", "最終評価", "前日", "オーディション前日", "今日は休も",
               "ラウンド2前", "選抜試験の結果は"]),
    ],
)  # fmt: skip
def test_short_talks_are_filler_and_lectures_are_not(kind, titles):
    assert {t: sk.classify(commu(t), "hif").kind for t in titles} == dict.fromkeys(titles, kind)


def test_setting_string():
    assert sk.parse("skip") == frozenset() and sk.parse(" STOP ") == set("SABCX")
    assert sk.parse("s, a,B,x") == set("SABX") == sk.DEFAULT_WAITS
    assert [sk.parse(v) for v in (None, "", "S,,A", "S,Q", "yes")] == [None] * 5
    assert [sk.dump(x) for x in ("", "XCBAS", "XBS")] == ["skip", "stop", "S,B,X"]


def test_waits_from_env():
    assert us.waits({}) == sk.DEFAULT_WAITS  # 从没设置过
    assert us.waits({"HIRO_UNREAD_STORY": "skip"}) == set() and not us.stopping({"HIRO_UNREAD_STORY": "skip"})
    assert us.waits({"HIRO_UNREAD_STORY": "stop"}) == set(sk.KINDS)
    assert us.waits({"HIRO_UNREAD_STORY": "bogus"}) == sk.DEFAULT_WAITS
    assert us.stopping({"HIRO_UNREAD_STORY": "X"})


# ---------------------------------------------------------------- 走 scenes / play 的真实流程（假设备、假 OCR）
BAR = [T("SKIP", 225, 1200), T("ログ", 60, 1200), T("AUTO", 400, 1200), T("早送り", 600, 1200)]
DIALOG = [
    T("スキップ確認", 150, 938),
    T("未読のコミュです", 150, 1020),
    T("キャンセル", 212, 1162),
    T("決定", 523, 1161),
]
REAL_HANDLE = us.handle
CANCEL, OK, SKIP = (212, 1162), (523, 1161), (225, 1200)


class Game:
    """剧情页点 SKIP → 确认框（背景是糊的，页签读不出）；キャンセル 回剧情页，決定 = 跳过。"""

    def __init__(self, monkeypatch, tmp_path, setting, family="hif"):
        self.t, self.tab, self.page, self.taps, self.waited, self.skipped = 0.0, [], "commu", [], [], []
        self.ends = float("inf")  # 什么时候自己放完
        monkeypatch.setenv("HIRO_UNREAD_STORY", setting)
        monkeypatch.setenv("HIRO_WAIT_FILE", str(tmp_path / "w"))
        monkeypatch.setattr(scenes, "screen_texts", lambda img: self.boxes(img))
        monkeypatch.setattr("hiro.vision.quick.commu_bar", lambda img: img[0] == "commu")
        monkeypatch.setattr(us, "handle", functools.partial(REAL_HANDLE, clock=lambda: self.t))
        monkeypatch.setattr(us, "_wait", self.wait)
        monkeypatch.setattr(us, "_intro_ends", lambda *a: False)
        monkeypatch.setattr(us, "_scene_passes", lambda *a: False)
        monkeypatch.setattr(us, "_allow_until", [0.0])
        us.forget()
        self.rt = NS(family=family, session=None, clock=lambda: self.t, sleep=self.sleep, classify=None,
                     device=NS(tap=self.tap), screen=NS(shot=lambda: NS(img=(self.page, tuple(self.tab)))))  # fmt: skip

    def boxes(self, img):
        page, tab = img
        return [*tab, *BAR] if page == "commu" else DIALOG

    def sleep(self, s):
        self.t += s

    def tap(self, x, y):
        self.taps.append((x, y))
        self.t += 0.5
        if self.page == "commu" and (x, y) == SKIP:
            self.page = "dialog"
        elif self.page == "dialog" and (x, y) == CANCEL:
            self.page = "commu"
        elif self.page == "dialog" and (x, y) == OK:
            self.page = "gone"
            self.skipped.append(list(self.tab))

    def wait(self, story, *a, **k):
        self.waited.append(story.kind)
        self.page = "gone"
        return "left"

    def story(self, tab, quick=False):
        """播一段未读剧情，主循环一拍一拍处理到它不在为止。"""
        self.tab, self.page = tab, "commu"
        n = len(self.waited)
        for _ in range(12):
            if self.t >= self.ends:
                self.page = "gone"
            if self.page == "commu":
                if quick:
                    play._quick_tap(self.rt, {"page": "commu", "tap": SKIP}, self.t, None)
                else:
                    scenes.commu_skip(self.rt, NS(texts=self.boxes((self.page, self.tab))))
            elif self.page == "dialog":
                scenes.first_run_settings(self.rt, NS(texts=DIALOG))
            else:
                return "waited" if len(self.waited) > n else "skipped"
            self.t += 3
        raise AssertionError(f"卡住了：{self.taps}")


@pytest.fixture
def game(monkeypatch, tmp_path):
    return lambda setting="S,A,B,X", family="hif": Game(monkeypatch, tmp_path, setting, family)


@pytest.mark.parametrize("quick", [False, True])
def test_default_skips_filler_without_cancelling_and_waits_for_the_rest(game, quick, caplog):
    g = game()
    with caplog.at_level("INFO"):
        assert g.story(LESSON, quick) == "skipped"
    assert g.taps == [SKIP, OK]  # 点 SKIP 之前就读到了页签：不用先点キャンセル
    assert "C 类 凑数剧情（页签：圆 / 授業）" in caplog.text and "自动跳过" in caplog.text
    caplog.clear()
    with caplog.at_level("INFO"):
        assert g.story(DEAR, quick) == "waited" and g.waited == ["S"]
    assert "S 类 重要剧情（页签：親愛度 / 第31話）" in caplog.text and "暂停等待" in caplog.text


def test_same_tab_depends_on_the_mode(game):
    assert game(family="hajime").story(LESSON) == "waited"
    assert game(family=None).story(LESSON) == "waited"


def test_all_wait_and_all_skip_keep_their_old_meaning(game):
    g = game("stop")
    assert [g.story(x) for x in (LESSON, DEAR, [])] == ["waited"] * 3
    g = game("skip")
    assert [g.story(x) for x in (LESSON, DEAR, [])] == ["skipped"] * 3 and CANCEL not in g.taps


def test_second_half_follows_its_own_first_half_only(game):
    """授業 / 営業的后半段没有标题：刚处理过同一来源的前半段才接着算，否则未识别（真剧情里也会盖出这行字）。"""
    g = game(family="nia")
    assert g.story(SALES_HALF) == "waited" and g.waited == ["X"]
    assert g.story(commu("握手会")) == "skipped" and g.story(SALES_HALF) == "skipped"
    g = game()
    assert g.story(LESSON) == "skipped" and g.story(LESSON_HALF) == "skipped"
    assert g.story(SUPPORT) == "waited" and g.story(LESSON_HALF) == "waited"  # 支援卡剧情的后半
    assert g.story(LESSON) == "skipped"
    g.t += 1000
    assert g.story(LESSON_HALF) == "waited"


def dialog_first(g, tab):
    """确认框直接弹出来（别处点的 SKIP）：没有点之前的画面。"""
    g.tab, g.page = tab, "dialog"
    scenes.first_run_settings(g.rt, NS(texts=DIALOG))


def test_tab_is_read_after_cancel_when_not_seen_before(game):
    g = game()
    dialog_first(g, LESSON)
    assert g.taps == [CANCEL] and g.waited == [] and g.page == "commu"  # 交回主循环再点一次 SKIP
    assert g.story(LESSON) == "skipped"
    g = game()
    dialog_first(g, DEAR)
    assert g.waited == ["S"]


def test_unknown_set_to_skip_still_looks_again_for_an_important_story(game):
    g = game("S,A,B")
    dialog_first(g, DEAR)
    assert g.waited == ["S"]
    g = game("S,A,B")
    dialog_first(g, [])
    g.page = "commu"
    assert g.story([]) == "skipped" and g.taps == [CANCEL, SKIP, OK]  # 重读还是认不出：按设置跳，不来回点


def test_stale_or_interrupted_tab_is_not_used(game, monkeypatch):
    """点 SKIP 时读的页签隔久了、或中间用户暂停 / 接管过：可能已经是另一段剧情，不能照着跳。"""
    from hiro.loop import pause_flag

    for spoil in ("late", "paused"):
        g = game()
        g.tab = LESSON
        scenes.commu_skip(g.rt, NS(texts=[*LESSON, *BAR]))
        if spoil == "late":
            g.t += 60
        else:
            monkeypatch.setitem(pause_flag._state, "flags", pause_flag.flag_pauses() + 1)
        g.tab = DEAR
        scenes.first_run_settings(g.rt, NS(texts=DIALOG))
        assert g.waited == ["S"] and g.skipped == []


def test_deleting_the_wait_file_still_allows_skipping(game, monkeypatch):
    """删了等人文件：再点 SKIP 时按「決定」；只管那一段，时限内紧接着的另一段重要剧情照样等。"""
    g = game("stop")

    def agree(story, *a, **k):
        us._allow_until[0], us._allow_story[0] = g.t + us.ALLOW_SKIP_S, story
        g.waited.append(story.kind)
        return "user"  # 画面还停在剧情页

    monkeypatch.setattr(us, "_wait", agree)
    g.story(DEAR)
    assert g.waited == ["S"] and len(g.skipped) == 1
    monkeypatch.setattr(us, "_wait", g.wait)
    assert g.story([*DEAR[:1], T("第32話", 80, 79)]) == "waited"


def test_second_half_after_a_takeover_is_not_joined(game, monkeypatch):
    """授業跳过后用户接管、自己看到支援卡剧情一半：左上角也盖成「授業 + 体力」，继续后不能当成刚才那段授業跳掉。"""
    from hiro.loop import pause_flag

    g = game()
    assert g.story(LESSON) == "skipped"
    monkeypatch.setitem(pause_flag._state, "flags", pause_flag.flag_pauses() + 1)
    g.t += 60
    assert g.story(LESSON_HALF) == "waited"


def test_title_showing_through_the_hud_is_unknown():
    assert sk.classify([*LESSON_HALF, T("きっと、ずっと", 100, 79)], "hif").kind == "X"


SCENES = (
    "『H.I.F選抜試験』第1回突破！",
    "『H.I.F選抜試験』第2回突破！",
    "『H.I.F選抜試験』第3回突破！",
    "『H.I.F選拔試験』突破!",  # 实机读数：抜 → 拔
    "『H.I.F本戦』ラウンド1終了！",
    "いざ『H.I.F本戦』！",
    "『H.I.F本戦』優勝！",
)


def test_scene_titles_are_compared_strictly():
    for title in SCENES:
        got = sk.classify(commu(title), "hif")
        assert got.scene and "过场演出" in str(got), title
    for title in ("『H.I.F選抜試験』第4回突破！", "『H.I.F本戦』優", "『H.I.F本戦』！", "『H.I.F選抜試験』第1回突"):
        got = sk.classify(commu(title), "hif")
        assert (got.kind, got.scene) == ("X", False), title
    assert not sk.classify(commu("H.I.F本戦"), "hif").scene


@pytest.mark.parametrize("setting", ["skip", "S,A,B,X", "stop"])
@pytest.mark.parametrize("quick", [False, True])
@pytest.mark.parametrize("family", ["hif", None])
def test_scene_plays_by_itself(game, setting, quick, family):
    """零台词的过场演出：先不点，让它自己放完；和设置无关。"""
    g = game(setting, family=family)
    g.ends = 4.0
    assert g.story(commu(SCENES[0]), quick) == "skipped" and g.taps == []


@pytest.mark.parametrize("setting", ["skip", "S,A,B,X", "stop"])
@pytest.mark.parametrize("family", ["hif", None])
def test_stuck_scene_is_skipped_without_waiting(game, setting, family, caplog):
    g = game(setting, family=family)
    with caplog.at_level("INFO"):
        assert g.story(commu(SCENES[-1])) == "skipped"
    assert g.taps == [SKIP, OK] and g.t >= scenes.SCENE_PLAY_S and "过场演出" in caplog.text


@pytest.mark.parametrize("setting", ["S,A,B,X", "stop"])
def test_scene_not_recognised_before_the_dialog(game, setting):
    """点 SKIP 前没认出来、确认框已经弹了：点キャンセル后重读出是过场演出，不等人，让它放完。"""
    g = game(setting)
    g.tab, g.page = commu(SCENES[-1]), "dialog"
    scenes.first_run_settings(g.rt, NS(texts=DIALOG))
    assert g.waited == [] and g.taps == [CANCEL]


BIRTHDAY = [T("十王星南誕生日", 110, 69)]


@pytest.mark.parametrize("setting", ["skip", "S,A,B", "S,A,B,X"])
def test_story_outside_a_run_always_waits(game, setting, caplog):
    """日常等非培育任务不按类：遇到未读剧情一律等人，和设置无关；培育收尾路上碰到的生日剧情也一样。"""
    for family, tab in ((None, LESSON), (None, BIRTHDAY), (None, []), ("hif", BIRTHDAY)):
        g = game(setting, family=family)
        with caplog.at_level("INFO"):
            assert g.story(tab) == "waited" and OK not in g.taps
        assert f"非培育剧情（页签：{tab[-1].text if tab else '没读到'}" in caplog.text or tab is LESSON
        caplog.clear()


def test_agreeing_to_skip_a_produce_story_does_not_cover_a_birthday(game, monkeypatch):
    g = game("stop")
    monkeypatch.setattr(us, "_allow_until", [g.t + 100])
    monkeypatch.setattr(us, "_allow_story", [sk.Story()])
    assert g.story(BIRTHDAY) == "waited"


def test_other_skip_dialogs_outside_a_run_are_not_stories(game):
    """TOPS 换卡的「スキップ確認」不是剧情：不走等人。"""
    g = game("skip", family=None)
    boxes = [T("スキップ確認", 150, 938), T("スキップしますか", 150, 1020), *DIALOG[2:]]
    g.boxes = lambda img: boxes
    g.page = "dialog"
    scenes.first_run_settings(g.rt, NS(texts=boxes))
    assert g.waited == [] and g.taps == [OK]


@pytest.mark.parametrize("setting", ["skip", "S,A,B,X"])
@pytest.mark.parametrize("quick", [False, True])
def test_stale_frame_after_a_skip_is_not_tapped_again(game, setting, quick):
    """刚点过 SKIP / 決定、旧画面还没换完：再点会落在下一段上，却照旧标题分类。先不点。"""
    g = game(setting)
    assert g.story(LESSON, quick) == "skipped"
    n, g.page, g.t = len(g.taps), "commu", g.t - 2  # story() 每拍加了 3 秒
    beat = (lambda: play._quick_tap(g.rt, {"page": "commu", "tap": SKIP}, g.t, None)) if quick else (
        lambda: scenes.commu_skip(g.rt, NS(texts=g.boxes((g.page, g.tab)))))  # fmt: skip
    beat()
    assert len(g.taps) == n
    g.t += scenes.SKIP_GAP_S
    beat()
    assert len(g.taps) == n + 1


@pytest.mark.parametrize("setting", ["skip", "S,A,B", "S,A,B,X", "stop"])
@pytest.mark.parametrize(("family", "tab", "want"), [("hif", "BIRTHDAY", "waited"), (None, "BIRTHDAY", "waited"),
                                                     ("hif", "DEAR", None), ("hif", "SCENE", "skipped")])  # fmt: skip
def test_a_lost_tap_changes_nothing(game, setting, family, tab, want):
    """第一次点 SKIP 丢了，几秒后再点：结果和没丢一样，不来回点。"""
    g = game(setting, family=family)
    boxes = {"BIRTHDAY": BIRTHDAY, "DEAR": DEAR, "SCENE": commu(SCENES[-1])}[tab]
    real, lost = g.tap, []

    def tap(x, y):
        if not lost:
            lost.append((x, y))
        else:
            real(x, y)

    g.rt.device.tap = tap
    assert g.story(boxes) == (want or ("skipped" if setting == "skip" else "waited")) and len(g.taps) <= 2


def test_agreeing_to_an_unread_tab_outside_a_run_ends_quickly(game, monkeypatch):
    """日常里读不出页签的剧情，用户同意跳过：重读一次后就跳，不来回点。"""
    g = game("stop", family=None)
    monkeypatch.setattr(us, "_allow_until", [100.0])
    monkeypatch.setattr(us, "_allow_story", [sk.Story(outside=True)])
    assert g.story([]) == "skipped" and g.taps.count(CANCEL) == 1


def test_story_after_a_reread_is_read_again_when_its_tab_is_missing(game):
    """重读定下跳授業之后，下一个框没读到页签：再读一次，读出是重要剧情就等。"""
    g = game()
    g.tab, g.page = LESSON, "dialog"
    scenes.first_run_settings(g.rt, NS(texts=DIALOG))
    g.tab, g.page = DEAR, "dialog"
    scenes.first_run_settings(g.rt, NS(texts=DIALOG))
    assert g.waited == ["S"] and g.skipped == []


def test_consent_to_one_unlisted_story_does_not_cover_another(game):
    """重读后要跳的是名单外的甲，下一个框前清楚读到的是乙：不是同一段，照样等。"""
    g = game()
    us._again[:] = [sk.Story(tab="カード甲 / はじまり"), g.t + 10, 0]
    from hiro.loop.pause_flag import flag_pauses

    us._again[2] = flag_pauses()
    assert g.story([T("新しいカード名", 171, 50), T("新しい話", 163, 79)]) == "waited"


def test_gives_up_and_waits_when_it_never_gets_skipped(game):
    g = game()
    for _ in range(us.AGAIN_MAX + 1):
        g.tab, g.page = LESSON, "dialog"  # 点 SKIP 前的页签总是没读到
        scenes.first_run_settings(g.rt, NS(texts=DIALOG))
        g.t += 3
    assert g.waited == ["C"]


def test_agreeing_does_not_cover_a_story_whose_tab_was_not_read(game, monkeypatch):
    g = game("stop")
    monkeypatch.setattr(us, "_allow_until", [100.0])
    monkeypatch.setattr(us, "_allow_story", [sk.Story("B", tab="おでかけ")])
    g.tab, g.page = DEAR, "dialog"
    scenes.first_run_settings(g.rt, NS(texts=DIALOG))
    assert g.waited == ["S"] and g.skipped == []


def test_agreeing_survives_a_misread_character(game, monkeypatch):
    g = game("stop")
    monkeypatch.setattr(us, "_allow_until", [100.0])
    monkeypatch.setattr(us, "_allow_story", [sk.classify(SUPPORT, "hif")])
    assert g.story([T("すっかり秋色ですわね", 171, 50), T("きっと、ずっと", 163, 79)]) == "skipped"
    assert sk.same_tab("親愛度 / 第31話", "C / 親愛度 / 第31話") and not sk.same_tab(
        "親愛度 / 第31話", "親愛度 / 第32話"
    )
    assert not sk.same_tab("", "") and not sk.same_tab(
        "プロデュースコミュ / 第1回『選抜試験』へ", "プロデュースコミュ / 今日は休もう"
    )


def test_reread_result_is_not_used_for_another_tab(game):
    g = game()
    g.tab, g.page = LESSON, "dialog"
    scenes.first_run_settings(g.rt, NS(texts=DIALOG))  # 重读出授業：交回主循环再点一次 SKIP
    assert g.page == "commu" and g.waited == []
    assert g.story([T("新しいカード名", 171, 50), T("新しい話", 163, 79)]) == "waited"


def test_each_scene_gets_its_own_time(game):
    g = game()
    g.tab = commu(SCENES[2])
    beat = lambda: scenes.commu_skip(g.rt, NS(texts=g.boxes((g.page, g.tab))))  # noqa: E731
    assert beat() == "playing"
    g.t += 4
    assert beat() == "playing"
    g.tab, g.t = commu(SCENES[3]), g.t + 4
    assert beat() == "playing" and g.taps == []


def test_support_names_come_from_master_data(monkeypatch):
    monkeypatch.undo()
    sk._load_support_names.cache_clear()
    monkeypatch.setattr(
        "hiro.state.catalog.catalog",
        lambda: NS(rows_merged=lambda t: [{"name": "すっかり秋色ですわね！"}, {"name": None}]),
    )
    assert sk.support_names() == ("すっかり秋色ですわね",)
    sk._load_support_names.cache_clear()
    monkeypatch.setattr("hiro.state.catalog.catalog", lambda: NS(rows_merged=lambda t: []))
    assert sk.support_names() == ()
    assert sk.classify(SUPPORT, "hif").kind == "X"  # 主数据没备好：不猜
    sk._load_support_names.cache_clear()


def test_go_ui_has_the_same_kinds_and_default():
    """界面（app/plugins/common/story.go）另写了一份类别和缺省：两边要一样，不然设置页显示的和实际做的不同。"""
    import re
    from pathlib import Path

    go = (Path(__file__).resolve().parents[1] / "app/plugins/common/story.go").read_text(encoding="utf-8")
    assert dict(re.findall(r'\{"([A-Z])", "([^"]+)", "', go)) == sk.NAMES
    consts = dict(re.findall(r'(Story\w+)\s+StoryWaits = "(\w*)"', go))
    assert consts["StoryAll"] == sk.KINDS
    assert set(consts["StoryDefault"]) == sk.DEFAULT_WAITS


@pytest.mark.parametrize("quick", [False, True])
def test_sales_skip_consent_stays_with_one_story(game, monkeypatch, quick):
    g = game("stop", family="nia")
    first = commu("イベントカフェPR")
    monkeypatch.setattr(us, "_allow_until", [g.t + us.ALLOW_SKIP_S])
    monkeypatch.setattr(us, "_allow_story", [sk.classify(first, "nia")])
    assert g.story(first, quick) == "skipped"
    assert g.story(SALES_HALF, quick) == "skipped"
    assert g.story(commu("インタビュアー"), quick) == "waited"
    assert g.t < us.ALLOW_SKIP_S
    assert g.story(SALES_HALF, quick) == "waited"
    assert len(g.skipped) == 2
