"""新主循环里不带弹窗标题条的场景（设计稿 §2.2、§3.4 的「非弹窗中断」）：剧情逐句播放点 SKIP、横屏 LIVE 曲目页点开始、
重新登录后的一次性设置框。判据和点法照搬旧主循环 hiro.loop.controller（_skip_commu、_live_tick、_first_run_settings），
不依赖 KAA。都只点 OCR 认出来的字 / 固定的安全位置，点之前重新截图核对。

    handled = commu_skip(rt, frame) or live_start(rt, frame) or first_run_settings(rt, frame)
"""

from __future__ import annotations

import contextlib
import logging
import re
import time

from hiro.story_kind import UNKNOWN, Story, classify, same_tab
from hiro.vision.ocr import screen_texts

logger = logging.getLogger(__name__)

LIVE_START_TEXT = "TAPTOSTART"
LIVE_INFO_TEXTS = ("作詞", "作曲", "編曲")
# 一次性设置框（标题, 要选的项, 确认按钮）：q13 重新登录后「サポートイベント設定」；q14 剧情点 SKIP 后「スキップ確認」
FIRST_RUN_SETTINGS = (("サポートイベント設定", "強化済みで獲得する", "決定"), ("スキップ確認", None, "決定"))


TAP_NEXT = "TAPで次へ"
TAP_NEXT_MIN_Y = 1000  # 只认画面底部那行提示
TAP_NEXT_GAP_S = 1.5  # 点过这么久之内不再点（翻页要时间，第二下会落到下一页上）


def tap_next(rt, frame) -> bool:
    """画面底部有「TAPで次へ」、别的字里没有按钮 / 购买 / 危险字样（hiro.loop.advance.BLOCK_WORDS，「次へ」本身除外）：点这行字推进
    （协调 11-18 初 MASTER 最終后的「1位」证书页：白色证书框、没有弹窗标题条、后面压着暗掉的剧情底栏，判 unknown；
    连点被 BLOCK_WORDS 里的「次へ」拦住，180 秒停机）。点之前重新截图核对这行字还在。"""
    from hiro.loop.advance import BLOCK_WORDS

    btn = next(
        (t for t in frame.texts if TAP_NEXT in t.text.replace(" ", "") and t.rect.center.y > TAP_NEXT_MIN_Y), None
    )
    if btn is None:
        return False
    others = [t.text.replace(" ", "") for t in frame.texts if t is not btn]
    if (w := next((w for w in BLOCK_WORDS if w != "次へ" and any(w in o for o in others)), None)) is not None:
        logger.info("「TAPで次へ」页上有「%s」：不点", w)
        return False
    now = rt.clock() if callable(getattr(rt, "clock", None)) else None
    last = getattr(rt, "_tap_next_at", None)
    if now is not None and last is not None and now - last < TAP_NEXT_GAP_S:
        return True  # 刚点过，等翻页（算处理了，不交给后面的连点）
    if not any(
        TAP_NEXT in b.text.replace(" ", "") and b.rect.center.y > TAP_NEXT_MIN_Y
        for b in screen_texts(rt.screen.shot().img)
    ):
        return False
    rt.device.tap(*btn.rect.center)
    rt._tap_next_at = now
    logger.info("底部「TAPで次へ」：点 %s", tuple(btn.rect.center))
    return True


NEXT_GOAL = re.compile(r"(ボーカル|ダンス|ビジュアル|Vo|Da|Vi)\D{0,2}\d{2,4}以上")
NEXT_GOAL_TALK_TAP = (360, 1030)  # 下方台词框（偶像名牌 + 台词）
NEXT_GOAL_BLOCK = ("キャンセル", "購入", "ジュエル", "破棄", "決定")
NEXT_GOAL_BUTTONS = ("はい", "いいえ")  # 单独成框才算按钮（台词里常有「……はい。」）


def next_goal_talk(rt, frame) -> bool:
    """初的「NEXT 目标」对话演出：中间是「NEXT / ボーカル450以上 / 全力前進」+「特定のPドリンクを選択して獲得」提示条，
    下面是偶像台词框，没有按钮（N135 / N140，12-01 随机偶像探索：咲季、手毬、佑芽 5 次判 unknown，「選択」「獲得」挡住连点，
    都靠 LLM 兜底点空白）。认出 NEXT + 属性目标就点台词框推进；有按钮 / 购买字样不点。"""
    texts = [t.text.replace(" ", "") for t in frame.texts]
    if "NEXT" not in texts or not any(NEXT_GOAL.search(t) for t in texts):
        return False
    if any(w in t for t in texts for w in NEXT_GOAL_BLOCK) or any(t in NEXT_GOAL_BUTTONS for t in texts):
        return False
    now = rt.clock() if callable(getattr(rt, "clock", None)) else None
    last = getattr(rt, "_next_goal_at", None)
    if now is not None and last is not None and now - last < TAP_NEXT_GAP_S:
        return True  # 刚点过，等翻页
    rt.device.tap(*NEXT_GOAL_TALK_TAP)
    rt._next_goal_at = now
    logger.info("NEXT 目标对话演出：点台词框推进")
    return True


def live_start_tap(img, texts) -> tuple[int, int] | None:
    """横屏曲目页：认到「TAP TO START」点它；只认到曲目信息（作詞 / 作曲 / 編曲）点下方中间；其余 None。texts 是 ocr.Text 列表。"""
    for t in texts:
        if LIVE_START_TEXT in t.text.replace(" ", "").upper():
            return t.rect.center
    if any(k in t.text for t in texts for k in LIVE_INFO_TEXTS):
        h, w = img.shape[:2]
        return w // 2, int(h * 0.85)
    return None


FULLSCREEN_TOUCH_DY = 29  # Mac 全屏横屏 LIVE 里点击比画面坐标低这么多像素（1280×720 帧，N161 实测波纹圆心）


def _fullscreen_dy(rt) -> int:
    """LandscapeGuard 把 PlayCover 窗口切成全屏时（LIVE 横屏），点击要往上补多少像素：N161（12-03 Mac）全屏后没了标题栏、
    触摸坐标没跟着变，点 (1201,67) 落在 (1201,96)，跳过图标一直点不中。窗口模式 / 没有 LandscapeGuard（Windows）不补。
    HIRO_FULLSCREEN_TOUCH_DY 可覆盖（换显示器时标题栏折算的像素不同）。"""
    import os

    if not getattr(getattr(rt, "landscape", None), "fullscreen", False):
        return 0
    try:
        return int(os.environ.get("HIRO_FULLSCREEN_TOUCH_DY") or FULLSCREEN_TOUCH_DY)
    except ValueError:
        return FULLSCREEN_TOUCH_DY


def live_start(rt, frame) -> bool:
    """横屏（LIVE）帧：曲目页就点开始；其余横屏帧不点（演出中）。返回是否点了。"""
    img = frame.img
    if img is None or img.shape[1] <= img.shape[0]:
        return False
    from hiro.runtime import live_mode

    def items(f) -> list:
        return [(t.text, tuple(t.rect.center)) for t in f.texts]

    def shoot():
        f = rt.screen.shot()
        return f.img.shape[1], f.img.shape[0], items(f)

    # 曲目页点开始 / HIRO_LIVE=watch 开始前停下等人 / pick·auto 点 SKIP（hiro.runtime.live_mode，用户 11-21）
    dy = _fullscreen_dy(rt)
    done = live_mode.driver().step(
        img.shape[1], img.shape[0], items(frame), lambda x, y: rt.device.tap(x, max(0, y - dy)), shoot, img=img
    )
    return done is not None and done not in ("watched", "noted")


SCENE_PLAY_S = 6.0  # 过场演出（标题动画约 2 秒）先等它自己放完；这么久还停着才点 SKIP
SCENE_GAP_S = 6.0  # 这么久没见到过场演出：下一次算新的一段


def scene_playing(rt, boxes) -> bool:
    """正在放零台词的过场演出（story_kind.NO_LINE_TITLES）、还没到 SCENE_PLAY_S：先不点 SKIP。"""
    story = classify(boxes, getattr(rt, "family", None))
    if not story.scene:
        return False
    now = _clock(rt)
    start, last, tab = getattr(rt, "_scene_at", None) or (now, now, story.tab)
    if now - last > SCENE_GAP_S or now < last or not same_tab(tab, story.tab):
        start = now
    if start == now:
        logger.info("%s：不点，等它放完", story)
    rt._scene_at = (start, now, story.tab)
    return now - start < SCENE_PLAY_S


SKIP_GAP_S = 3.0  # 点过 SKIP /「決定」这么久内不再点 SKIP（12-22 实机：点完底栏还留了约 2 秒）


def skip_too_soon(rt) -> bool:
    """刚点过 SKIP 或「決定」：画面多半还没换完，再点会落在下一段剧情上，弹出的框却照旧标题分类（可能跳掉重要剧情）。"""
    last = getattr(rt, "_skip_at", None)
    return last is not None and 0 <= _clock(rt) - last < SKIP_GAP_S


def commu_skip(rt, frame) -> bool | str:
    """培育剧情逐句播放（底栏有「早送り」+ ログ / AUTO / SKIP）：点认出来的 SKIP（左下、y > 1120）。点之前重新截图核对。
    过场演出还在放、或刚点过（skip_too_soon）：先不点，返回 "playing"。"""
    texts = [t.text for t in frame.texts]
    if not any("早送" in t for t in texts) or not any(
        "ログ" in t or "AUT" in t.upper() or "SKI" in t.upper() for t in texts
    ):
        return False
    img = rt.screen.shot().img
    fresh = screen_texts(img)
    if not any("早送" in b.text for b in fresh):
        return False
    btn = next((b for b in fresh if "SKI" in b.text.upper() and b.rect.center.y > 1120 and b.rect.center.x < 360), None)
    if btn is None:
        return False
    if skip_too_soon(rt) or scene_playing(rt, fresh):
        return "playing"
    note_story(rt, img, fresh)
    rt.device.tap(*btn.rect.center)
    logger.info("培育剧情：点 SKIP")
    return True


STORY_SEEN_S = 10.0  # 点 SKIP 前留的那一帧这么久内有效：再晚弹出来的确认框可能是下一段剧情的


def _clock(rt) -> float:
    return rt.clock() if callable(getattr(rt, "clock", None)) else time.monotonic()


def note_story(rt, img, boxes=None) -> None:
    """点剧情 SKIP 之前留一帧（认过字的给 boxes）：弹未读确认框时背景是糊的，靠这一帧读左上角页签分类。
    读过的剧情不弹框，所以没认过字的先不认。"""
    from hiro.loop.pause_flag import flag_pauses

    if boxes is None and hasattr(img, "copy"):
        img = img.copy()
    rt._story_seen = (img if boxes is None else None, boxes, _clock(rt), flag_pauses())
    rt._skip_at = _clock(rt)


def _story_before(rt) -> Story:
    """点 SKIP 之前那一帧的分类（只用一次）；没留、太久、中间用户暂停 / 接管过（可能手动点到了下一段）都算没读到。"""
    from hiro.loop.pause_flag import flag_pauses

    seen, rt._story_seen = getattr(rt, "_story_seen", None), None
    if seen is None:
        return UNKNOWN
    img, boxes, at, pauses = seen
    if _clock(rt) - at > STORY_SEEN_S or pauses != flag_pauses():
        return UNKNOWN
    return classify(screen_texts(img) if boxes is None else boxes, getattr(rt, "family", None))


SCREEN_W = 720  # 画面统一缩到 720×1280
OK_MIN_X = 450  # 「スキップ確認」的「決定」在右边（中心 x 523）；居中的「決定」是别的框


class _DialogGone(Exception):
    """重截的画面上已经没有「スキップ確認」框了（只在 unread_confirm 里用）。"""


def unread_confirm(rt, outside: bool = False) -> bool:
    """剧情点 SKIP 后弹的「スキップ確認：未読のコミュです」：交给 unread_story.handle 按类处理——
    要跳的类点「決定」；要等的点キャンセル、停下等人（看完自动继续 / 删等人文件 = 跳过 / 剧情框文字 60 秒没变就关游戏，抛 UnreadStoryTimeout 停机）。
    outside：不是培育剧情，一律等。SKIP 按钮本身照常点（scenes.commu_skip）：读过的剧情不弹这个框，直接跳。"""
    from hiro.loop.skip_settings import is_ok_text
    from hiro.runtime import unread_story
    from hiro.vision.textnorm import same

    def missing(word: str, img, boxes) -> None:
        """读到的字、位置写日志，另存无损帧（trace 里的 JPEG 离线可能读得对，查不出当时读成了什么）。
        不放进异常：主循环按异常文字数「同一异常连续几次」，读数一抖就永远数不到停机。"""
        read = [(b.text, tuple(b.rect), round(b.conf, 2)) for b in boxes]
        if not any("スキップ確認" in b.text for b in boxes) and not unread_story.is_unread_dialog(boxes):
            # 框自己关了（判页的帧是关之前截的，12-27 N.I.A 4 次）：不是读不出，不点、不报错，下一拍按新画面判
            logger.info("未读剧情确认框已经不在了，交回主循环")
            raise _DialogGone
        logger.warning("未读剧情确认框上没找到「%s」，读到：%s", word, read)
        unread_story._save_frame(lambda: img)

    def read():
        """重截一帧，返回（图, 文字框, 「キャンセル」按钮或 None）。
        容错一个字：左边的 ✕ 图标会被一起读成「×キャンセル」（12-21 停机的推测原因：停机帧平移 1 像素就这样读）。"""
        img = rt.screen.shot().img
        boxes = screen_texts(img)
        return img, boxes, next((b for b in boxes if same(b.text, "キャンセル")), None)

    def cancel():
        img, boxes, btn = read()
        if btn is None:
            rt.sleep(0.5)  # 框可能还在弹出：重截再读一次，仍读不到才用退路
            img, boxes, btn = read()
        if btn is not None:
            pos = btn.rect.center
        else:
            missing("キャンセル", img, boxes)
            # 退路：这一帧还是这个确认框、「決定」在右边按钮的位置，才点它的左右对称位置；画面已经变了就不点
            ok = next((b for b in boxes if is_ok_text(b.text) and b.rect.center.x >= OK_MIN_X), None)
            if ok is None or not unread_story.is_unread_dialog(boxes):
                raise RuntimeError("未读剧情确认框上没找到「キャンセル」")
            pos = (SCREEN_W - ok.rect.center.x, ok.rect.center.y)
            logger.warning("未读剧情确认框：按「決定」的对称位置点キャンセル %s", pos)
        rt.device.tap(*pos)
        rt.sleep(0.8)

    def confirm():
        img = rt.screen.shot().img
        boxes = screen_texts(img)
        if (btn := next((b for b in boxes if is_ok_text(b.text)), None)) is None:
            missing("決定", img, boxes)
            raise RuntimeError("未读剧情确认框上没找到「決定」")
        rt.device.tap(*btn.rect.center)
        rt._skip_at = _clock(rt)
        rt.sleep(0.8)

    def live() -> None:
        fresh = getattr(rt, "fresh_look", None)  # 现截现点：等人期间接管过也照常点
        with fresh() if fresh else contextlib.nullcontext():
            live_start(rt, rt.screen.shot())

    def look() -> Story | None:
        boxes = screen_texts(rt.screen.shot().img)
        if unread_story.is_unread_dialog(boxes) or not unread_story.is_commu(boxes):
            return None
        return classify(boxes, getattr(rt, "family", None))

    from hiro.vision.pages import EVENT_TAP

    try:
        got = unread_story.handle(cancel=cancel, confirm=confirm, texts=lambda: unread_story.read_screen(rt.screen.shot().img, getattr(rt, "classify", None)),
                                  snap=lambda: rt.screen.shot().img, sleep=rt.sleep,
                                  intro=lambda: unread_story.is_lesson_intro(screen_texts(rt.screen.shot().img)),
                                  advance=lambda: rt.device.tap(*EVENT_TAP),
                                  gate=getattr(rt, "user_gate", None),
                                  before=lambda: _story_before(rt), look=look, outside=outside, live=live)  # fmt: skip
    except _DialogGone:
        return True
    logger.warning("未读剧情确认框：%s", got)
    if rt.session is not None:
        rt.session.recover("dialog", f"未读剧情：{got}")
    return True


def _story_dialog(rt, texts: list[str]) -> bool:
    """「スキップ確認」是不是剧情的（TOPS 换卡也有同名的框）：正文读到了，或刚点过剧情的 SKIP。"""
    from hiro.runtime.unread_story import is_unread_dialog

    seen = getattr(rt, "_story_seen", None)
    return is_unread_dialog(texts) or (seen is not None and _clock(rt) - seen[2] <= STORY_SEEN_S)


def first_run_settings(rt, frame, outside: bool = False) -> bool:
    """重新登录后游戏重置本地设置弹的一次性设置框：选推荐项（有的话）→ 点「決定」。
    outside：回首页路上。这时、以及不是培育的任务（rt.family 为空），未读剧情一律停下等人，不按类。"""
    from hiro.loop.skip_settings import is_ok_text

    texts = [t.text for t in frame.texts]
    hit = next((x for x in FIRST_RUN_SETTINGS if any(x[0] in t for t in texts)), None)
    if hit is None:
        return False
    from hiro.runtime import unread_story

    story = UNKNOWN
    if hit[0] == "スキップ確認":
        if outside or getattr(rt, "family", None) is None:
            if _story_dialog(rt, texts):  # 过场演出由那边认，照样不等
                return unread_confirm(rt, outside=True)
        elif unread_story.stopping():
            return unread_confirm(rt)  # 有哪一类要等：按类处理，不直接点決定（review #13）
        else:  # 五类都跳：只看是不是生日剧情，页签照样写进日志
            seen = getattr(rt, "_story_seen", None)
            story = unread_story._read_story(lambda: _story_before(rt))
            if story.outside:
                rt._story_seen = seen  # 那边还要读一次页签
                return unread_confirm(rt, outside=True)
    boxes = screen_texts(rt.screen.shot().img)
    opt = next((b for b in boxes if hit[1] in b.text), None) if hit[1] else None
    if opt is not None:
        rt.device.tap(*opt.rect.center)
        rt.sleep(0.5)
    btn = next((b for b in boxes if b.text.strip() == hit[2] or (hit[2] == "決定" and is_ok_text(b.text))), None)
    if btn is None:
        return False
    rt.device.tap(*btn.rect.center)
    logger.warning("一次性设置「%s」：选「%s」→「%s」", hit[0], hit[1], hit[2])
    if hit[0] == "スキップ確認":
        rt._skip_at = _clock(rt)
        logger.info("未读剧情：%s → 自动跳过", story)
    if rt.session is not None:
        rt.session.recover("dialog", f"一次性设置「{hit[0]}」选「{hit[1]}」")
    return True
