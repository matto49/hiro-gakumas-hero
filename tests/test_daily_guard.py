"""日常兜底（hiro.daily_guard）：弹窗分类（看守和超时在 hiro.daily.common，测试在 test_daily）。"""

import hiro  # noqa: F401
from hiro.daily_guard import classify_popup


def box(t, x, y):
    return (t, 1.0, (x - 40, y - 15, x + 40, y + 15))


MISSION_PASS = [box("ミッションパスPt獲得", 360, 400), box("ミッションパスが切り替わるタイミングで", 360, 520),
                box("自動で獲得されます", 360, 560), box("閉じる", 360, 1160)]  # fmt: skip
JEWEL = [box("ジュエルを消費して回復しますか？", 360, 600), box("キャンセル", 212, 1160), box("回復する", 500, 1160)]


def test_classify_info_popup_close():
    assert classify_popup(MISSION_PASS) == ("close", (360, 1160))


def test_classify_jewel_confirm_only_cancel():
    assert classify_popup(JEWEL) == ("cancel", (212, 1160))
    assert classify_popup([box("ジュエル", 360, 600), box("OK", 500, 1160)]) is None  # 没有キャンセル：不碰


def test_classify_leaves_action_dialogs_alone():
    assert classify_popup([box("報酬獲得", 360, 400), box("閉じる", 212, 1160), box("受け取る", 500, 1160)]) is None
    assert classify_popup([box("ショップ", 360, 400), box("閉じる", 360, 1160)]) is None  # 不是说明框标题
    assert classify_popup([box("閉じる", 360, 600)]) is None  # 不在底部按钮行


def test_classify_club_request_received_close():
    """2026-11-03 club_reward：领完奖励弹「リクエスト受け取り」，只有「閉じる」，以前标题不认 → 挂 300s 超时。"""
    popup = [
        box("リクエスト受け取り", 360, 420),
        box("アノマリーノート（ビジュアル）×2", 360, 640),
        box("閉じる", 360, 1160),
    ]
    assert classify_popup(popup) == ("close", (360, 1160))
    # 带「受け取る」按钮的领取框仍不碰（ACTION_TEXTS）
    assert (
        classify_popup([box("プレゼント受け取り", 360, 420), box("閉じる", 212, 1160), box("受け取る", 500, 1160)])
        is None
    )


# 12-31 日常实机：说明框从下半屏弹出，背后通行证页的横幅写着「ジュエル」
PASS_BANNER = [
    box("最大で", 120, 190),
    box("ジュエル", 93, 215),
    box("5,000", 236, 207),
    box("ミッションパスPt", 114, 276),
]
PASS_PT = [box("ミッションパスPt獲得", 215, 900), box("ミッションパスが切り替わるタイミングで開催中だった", 353, 982),
           box("ンパスPtが自動で獲得されます", 223, 1053), box("X", 271, 1159), box("閉じる", 379, 1158),
           box("三", 645, 1196), box("fini", 91, 1206)]  # fmt: skip


def test_pass_pt_notice_closes_despite_jewel_banner_behind():
    assert classify_popup(PASS_BANNER + PASS_PT) == ("close", (379, 1158))


def test_pass_pt_notice_never_matches_paid_dialogs():
    """付费解锁 / 花钻框：标题像、框里有付费字样、或有别的按钮，都不点关闭以外的东西；有キャンセル的照旧取消。"""
    body, close = PASS_PT[1], box("閉じる", 212, 1160)
    title = PASS_PT[0]
    for extra in (
        [box("プレミアムパスを解放", 360, 1000), close],
        [box("ジュエル", 360, 1000), close],
        [body, close, box("プレミアム", 500, 1160)],
        [body, close, box("購入する", 500, 1160)],
        [body, close, box("確認", 500, 1160)],
        [body, close, box("OK", 500, 1160)],
        [body],
    ):
        assert classify_popup([*PASS_BANNER, title, *extra]) is None
    assert classify_popup([*PASS_BANNER, box("プレミアムパス解放", 215, 900), body, close]) is None  # 标题不是它
    jewel = [
        *PASS_BANNER,
        title,
        box("ジュエルを消費します", 360, 1000),
        box("キャンセル", 212, 1160),
        box("OK", 500, 1160),
    ]
    assert classify_popup(jewel) == ("cancel", (212, 1160))


def test_pass_pt_notice_title_tolerates_ocr_slips():
    body = PASS_BANNER + PASS_PT[1:]
    for title in (
        [box("ミッションパスP獲得", 215, 900)],
        [box("ミッションバスPt獲得×", 215, 900)],
        [box("ミッションパスPt", 150, 899), box("獲得", 320, 902)],
    ):
        assert classify_popup([*title, *body]) == ("close", (379, 1158))
