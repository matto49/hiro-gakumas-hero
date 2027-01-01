"""gakumas_exam.customize.resolve 离线与主数据回归测试：覆盖特训 7 固有卡及全量成长效果类型。"""

from __future__ import annotations

import json

import hiro.sim  # noqa: F401  确保 vendor/gakumas-player 在 sys.path

import pytest
from gakumas_exam.customize import resolve
from gakumas_exam.errors import Unsupported


class _FakeCatalog:
    def __init__(self, cards, customizes, grows, effects):
        self._cards = cards
        self._customizes = customizes
        self._grows = grows
        self._effects = effects

    def card(self, card_id, upgrade):
        return self._cards[(card_id, upgrade)]

    def by_id(self, table, key):
        assert table == "ProduceCardCustomize"
        return self._customizes.get(key, [])

    def one(self, table, key):
        if table == "ProduceCardGrowEffect":
            return self._grows[key]
        if table == "ProduceExamEffect":
            return self._effects[key]
        raise KeyError((table, key))


def _base_card(card_id="p_card-test-1", *, effects=None, customize_ids=None, **extra):
    row = {
        "id": card_id,
        "upgradeCount": 1,
        "stamina": 5,
        "forceStamina": 0,
        "costType": "ExamCostType_Unknown",
        "costValue": 0,
        "isInitial": False,
        "playProduceExamTriggerId": "",
        "playMovePositionType": "ProduceCardMovePositionType_Grave",
        "produceCardStatusEnchantId": "",
        "maxCustomizeCount": 3,
        "produceCardCustomizeIds": list(customize_ids or ()),
        "playEffects": [{"produceExamTriggerId": "", "produceExamEffectId": eid} for eid in (effects or ())],
    }
    row.update(extra)
    return row


def test_step7_grow_types_and_overwrite_annotations():
    """特训 7 固有卡使用的 EffectAdd / ExamEffectTimer / PlayMovePositionTypeChange / CardStatusEnchantChange 均可解析。"""
    cat = _FakeCatalog(
        cards={
            (
                "p_card-ido-1",
                1,
            ): _base_card(
                "p_card-ido-1",
                effects=["eff_lesson_base"],
                customize_ids=["c_move", "c_enchant", "c_timer", "c_eff_add"],
                maxCustomizeCount=4,
            ),
        },
        customizes={
            "c_move": [
                {
                    "id": "c_move",
                    "customizeCount": 1,
                    "producePoint": 100,
                    "overwriteProduceCardGrowEffectType": "ProduceCardGrowEffectType_Unknown",
                    "produceCardGrowEffectIds": ["g_move"],
                }
            ],
            "c_enchant": [
                {
                    "id": "c_enchant",
                    "customizeCount": 1,
                    "producePoint": 100,
                    "overwriteProduceCardGrowEffectType": "ProduceCardGrowEffectType_CardStatusEnchantChange",
                    "produceCardGrowEffectIds": ["g_enchant"],
                }
            ],
            "c_timer": [
                {
                    "id": "c_timer",
                    "customizeCount": 1,
                    "producePoint": 100,
                    "overwriteProduceCardGrowEffectType": "ProduceCardGrowEffectType_LessonAdd",
                    "produceCardGrowEffectIds": ["g_timer"],
                }
            ],
            "c_eff_add": [
                {
                    "id": "c_eff_add",
                    "customizeCount": 1,
                    "producePoint": 100,
                    "overwriteProduceCardGrowEffectType": "ProduceCardGrowEffectType_EffectAdd",
                    "produceCardGrowEffectIds": ["g_add_buff"],
                }
            ],
        },
        grows={
            "g_move": {
                "id": "g_move",
                "effectType": "ProduceCardGrowEffectType_PlayMovePositionTypeChange",
                "value": 0,
                "playMovePositionType": "ProduceCardMovePositionType_Hold",
            },
            "g_enchant": {
                "id": "g_enchant",
                "effectType": "ProduceCardGrowEffectType_CardStatusEnchantChange",
                "value": 0,
                "produceCardStatusEnchantId": "enchant-new",
            },
            "g_timer": {
                "id": "g_timer",
                "effectType": "ProduceCardGrowEffectType_EffectAdd",
                "value": 0,
                "playProduceExamEffectId": "eff_timer_lesson",
            },
            "g_add_buff": {
                "id": "g_add_buff",
                "effectType": "ProduceCardGrowEffectType_EffectAdd",
                "value": 0,
                "playProduceExamEffectId": "eff_buff",
            },
        },
        effects={
            "eff_lesson_base": {"effectType": "ProduceExamEffectType_ExamLesson", "effectValue1": 10, "effectCount": 1},
            "eff_timer_lesson": {
                "effectType": "ProduceExamEffectType_ExamEffectTimer",
                "chainProduceExamEffectId": "eff_lesson_base",
            },
            "eff_buff": {"effectType": "ProduceExamEffectType_ExamLessonBuff", "effectValue1": 3},
        },
    )

    card, _, meta = resolve(
        cat,
        "p_card-ido-1",
        1,
        [
            {"id": "c_move", "count": 1},
            {"id": "c_enchant", "count": 1},
            {"id": "c_timer", "count": 1},
            {"id": "c_eff_add", "count": 1},
        ],
    )
    assert card["playMovePositionType"] == "ProduceCardMovePositionType_Hold"
    assert card["produceCardStatusEnchantId"] == "enchant-new"
    assert [e["produceExamEffectId"] for e in card["playEffects"]] == [
        "eff_lesson_base",
        "eff_timer_lesson",
        "eff_buff",
    ]
    assert meta["produce_points"] == 400 and meta["slots"] == 4


def test_two_pass_execution_eliminates_customize_order_dependency():
    """先选直接数值成长、再选新增效果项时，两遍执行保证与反序结果一致。"""
    cat = _FakeCatalog(
        cards={
            (
                "p_card-order",
                1,
            ): _base_card(
                "p_card-order",
                effects=["eff_base"],
                customize_ids=["c_add_buff", "c_buff_up"],
                maxCustomizeCount=2,
            ),
        },
        customizes={
            "c_add_buff": [
                {
                    "id": "c_add_buff",
                    "customizeCount": 1,
                    "producePoint": 50,
                    "overwriteProduceCardGrowEffectType": "ProduceCardGrowEffectType_LessonBuffAdd",
                    "produceCardGrowEffectIds": ["g_add_buff"],
                }
            ],
            "c_buff_up": [
                {
                    "id": "c_buff_up",
                    "customizeCount": 1,
                    "producePoint": 60,
                    "overwriteProduceCardGrowEffectType": "ProduceCardGrowEffectType_Unknown",
                    "produceCardGrowEffectIds": ["g_buff_up"],
                }
            ],
        },
        grows={
            "g_add_buff": {
                "id": "g_add_buff",
                "effectType": "ProduceCardGrowEffectType_EffectAdd",
                "value": 0,
                "playProduceExamEffectId": "eff_buff",
            },
            "g_buff_up": {
                "id": "g_buff_up",
                "effectType": "ProduceCardGrowEffectType_LessonBuffAdd",
                "value": 2,
            },
        },
        effects={
            "eff_base": {"effectType": "ProduceExamEffectType_ExamBlock", "effectValue1": 5},
            "eff_buff": {"effectType": "ProduceExamEffectType_ExamLessonBuff", "effectValue1": 3},
        },
    )

    _, eff_a, _ = resolve(cat, "p_card-order", 1, [{"id": "c_buff_up", "count": 1}, {"id": "c_add_buff", "count": 1}])
    _, eff_b, _ = resolve(cat, "p_card-order", 1, [{"id": "c_add_buff", "count": 1}, {"id": "c_buff_up", "count": 1}])
    assert eff_a["eff_buff"]["effectValue1"] == eff_b["eff_buff"]["effectValue1"] == 5


@pytest.mark.parametrize(
    ("grow_kind", "cost_type"),
    [
        ("CostLessonBuffReduce", "ExamCostType_ExamLessonBuff"),
        ("CostParameterBuffReduce", "ExamCostType_ExamParameterBuff"),
        ("CostParameterBuffMultiplePerTurnReduce", "ExamCostType_ExamParameterBuffMultiplePerTurn"),
        ("CostFullPowerPointReduce", "ExamCostType_ExamFullPowerPoint"),
    ],
)
def test_new_cost_reduce_channels_and_mismatch_guard(grow_kind, cost_type):
    """新增 4 个资源减费通道按 costType 准确扣减，通道不匹配时仍抛 Unsupported。"""
    cat = _FakeCatalog(
        cards={
            ("p_card-ok", 1): _base_card("p_card-ok", customize_ids=["c_cost"], costType=cost_type, costValue=4),
            (
                "p_card-bad",
                1,
            ): _base_card("p_card-bad", customize_ids=["c_cost"], costType="ExamCostType_ExamReview", costValue=4),
        },
        customizes={
            "c_cost": [
                {
                    "id": "c_cost",
                    "customizeCount": 1,
                    "producePoint": 40,
                    "overwriteProduceCardGrowEffectType": "ProduceCardGrowEffectType_Unknown",
                    "produceCardGrowEffectIds": ["g_cost"],
                }
            ]
        },
        grows={"g_cost": {"id": "g_cost", "effectType": f"ProduceCardGrowEffectType_{grow_kind}", "value": 2}},
        effects={},
    )

    card, _, _ = resolve(cat, "p_card-ok", 1, [{"id": "c_cost", "count": 1}])
    assert card["costValue"] == 2
    with pytest.raises(Unsupported, match="cost channel mismatch"):
        resolve(cat, "p_card-bad", 1, [{"id": "c_cost", "count": 1}])


def test_direct_effect_targets_cover_count_turns_and_full_power():
    """LessonCountAdd / ParameterBuffTurnAdd / ParameterBuffMultiplePerTurnAdd / FullPowerPointAdd 改对对应字段。"""
    cat = _FakeCatalog(
        cards={
            (
                "p_card-direct",
                1,
            ): _base_card(
                "p_card-direct",
                effects=["e_lesson", "e_pb", "e_pbm", "e_fp"],
                customize_ids=["c_cnt", "c_pb", "c_pbm", "c_fp"],
                maxCustomizeCount=4,
            ),
        },
        customizes={
            cid: [
                {
                    "id": cid,
                    "customizeCount": 1,
                    "producePoint": 50,
                    "overwriteProduceCardGrowEffectType": "ProduceCardGrowEffectType_Unknown",
                    "produceCardGrowEffectIds": [gid],
                }
            ]
            for cid, gid in [("c_cnt", "g_cnt"), ("c_pb", "g_pb"), ("c_pbm", "g_pbm"), ("c_fp", "g_fp")]
        },
        grows={
            "g_cnt": {"id": "g_cnt", "effectType": "ProduceCardGrowEffectType_LessonCountAdd", "value": 1},
            "g_pb": {"id": "g_pb", "effectType": "ProduceCardGrowEffectType_ParameterBuffTurnAdd", "value": 2},
            "g_pbm": {
                "id": "g_pbm",
                "effectType": "ProduceCardGrowEffectType_ParameterBuffMultiplePerTurnAdd",
                "value": 1,
            },
            "g_fp": {"id": "g_fp", "effectType": "ProduceCardGrowEffectType_FullPowerPointAdd", "value": 3},
        },
        effects={
            "e_lesson": {"effectType": "ProduceExamEffectType_ExamLesson", "effectValue1": 8, "effectCount": 1},
            "e_pb": {"effectType": "ProduceExamEffectType_ExamParameterBuff", "effectTurn": 2},
            "e_pbm": {"effectType": "ProduceExamEffectType_ExamParameterBuffMultiplePerTurn", "effectTurn": 1},
            "e_fp": {"effectType": "ProduceExamEffectType_ExamFullPowerPoint", "effectValue1": 2},
        },
    )

    _, effs, _ = resolve(
        cat,
        "p_card-direct",
        1,
        [{"id": cid, "count": 1} for cid in ("c_cnt", "c_pb", "c_pbm", "c_fp")],
    )
    assert effs["e_lesson"]["effectCount"] == 2
    assert effs["e_pb"]["effectTurn"] == 4
    assert effs["e_pbm"]["effectTurn"] == 2
    assert effs["e_fp"]["effectValue1"] == 5


@pytest.mark.sim_master
def test_all_master_customizable_cards_resolve():
    """主数据里所有可定制卡（含全部特训 7 固有卡）的每一分支与等级均可无报错解析。"""
    from hiro.state.context import catalog

    cat = catalog()
    total = 0
    ido_total = 0
    for cid, upg, raw_ids in cat.db.execute(
        "SELECT id, upgradeCount, produceCardCustomizeIds FROM ProduceCard WHERE maxCustomizeCount > 0"
    ):
        for cust_id in json.loads(raw_ids or "[]"):
            levels = sorted({r["customizeCount"] for r in cat.by_id("ProduceCardCustomize", cust_id)})
            for lv in levels:
                resolved, _, _ = resolve(cat, cid, upg, [{"id": cust_id, "count": lv}])
                assert resolved["id"] == cid
                total += 1
                if "-ido-" in cid:
                    ido_total += 1
    assert total >= 2000 and ido_total >= 30
