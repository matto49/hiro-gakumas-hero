"""特別指導菜单页卡名核对：OCR 漏读「♪」等装饰符或全半角 / 长音差异时不误退回一览。"""

from __future__ import annotations

from hiro.produce.special_guidance import MENU_NAME_REGION, _name_in, _norm_card_name


def test_name_in_ignores_ocr_dropped_decor_symbols():
    """RapidOCR 把「よそ見はダメ♪+」读成「よそ見はダメ+」时，核对菜单页卡名不应退回一览。"""
    boxes = [
        ("よそ見はダメ+", 0.95, (200, 175, 420, 210)),
        ("元気+4", 0.95, (200, 240, 300, 270)),
    ]
    assert _name_in(boxes, "よそ見はダメ♪", MENU_NAME_REGION)
    assert not _name_in(boxes, "輝くキミへ", MENU_NAME_REGION)
    assert not _name_in(boxes, "よそ見はダメ♪", (450, 175, 720, 210))  # 区域外不命中


def test_name_in_preserves_long_vowel_nfkc_and_whitespace_handling():
    assert _name_in([("えいえいお一+", 0.95, (200, 175, 360, 210))], "えいえいおー", MENU_NAME_REGION)
    assert _name_in([("届いて!+", 0.95, (200, 175, 360, 210))], "届いて！", MENU_NAME_REGION)
    assert _name_in([("届いて+", 0.95, (200, 175, 360, 210))], "届いて！", MENU_NAME_REGION)
    assert _name_in([("星屑　センセーション+", 0.95, (200, 175, 420, 210))], "星屑センセーション", MENU_NAME_REGION)
    assert not _name_in([("一番星を目指して", 0.95, (200, 175, 420, 210))], "二番星を目指して", MENU_NAME_REGION)


def test_norm_card_name_empty_and_symbol_only_safety():
    """空名不匹配；纯符号名退回未剥离文本，不退化成空串导致误命中任意文字。"""
    assert not _name_in([("任意卡名", 0.95, (200, 175, 360, 210))], "", MENU_NAME_REGION)
    assert not _name_in([("任意卡名", 0.95, (200, 175, 360, 210))], "   ", MENU_NAME_REGION)
    assert _norm_card_name("♪") == "♪"
    assert not _name_in([("任意卡名", 0.95, (200, 175, 360, 210))], "♪", MENU_NAME_REGION)
    assert _name_in([("♪", 0.95, (200, 175, 360, 210))], "♪", MENU_NAME_REGION)
