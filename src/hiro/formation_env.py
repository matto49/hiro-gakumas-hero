"""开局用的编成号和开局编成方案（新主循环 hiro.runtime 开局时读）。

原名 hiro.kaa_env：原来这里还给 KAA 主循环建 profile / 培育方案、设备后端（init_kaa 等），2026-11-24 随 KAA 主循环一起删了，
剩下的编成配置 2026-11-25 改成这个名字（去 KAA 第 2 批）。环境变量名不变。

环境变量：
- HIRO_SUPPORT_SET（new 必填）：支援卡编成号（1–20）。写 auto = 「おまかせ」（会确认列表第一张租借卡），只有明确想这样时才写。
- HIRO_MEMORY_SET（new 必填）：回忆（メモリー）编成号。写 auto = おまかせ（会改写当前编成位，可能带进和本局方向冲突的牌）。
- HIRO_MEMORY_CARDS：回忆编成带进培育的技能卡 ID，逗号分隔（如 p_card-02-men-2_004,p_card-02-act-1_037）。
  决策器把它们算作已有（三选一里不必再找），续跑记账也从它们起算；不设 = 空。
- HIRO_FORMATION_PLAN：开局编成方案文件（默认 conf/formation-plan.json，由 python -m hiro.brain.formation_plan 生成；off = 不读）。
  方案存在、且方案的偶像和这局一致时，上面三个变量没设的部分用方案里的值（支援卡 / 回忆编成号、回忆带的卡），
  主属性默认用方案的；开局第 2 / 3 步按方案核对编成，对不上就停（见 docs/formation-plan.md）。环境变量写了的以环境变量为准，
  写了编成号的那一侧不按方案核对（和方案同号也一样）。
resume 不读编成号（培育已经开始）。
设备（HIRO_DEVICE / HIRO_ADB 等）见 hiro.devices。
"""

from __future__ import annotations

import logging
import os

AUTO = "auto"


def _set_env(name: str) -> int | str | None:
    """编成号：整数、"auto"（おまかせ）或 None（没设）。"""
    v = (os.environ.get(name) or "").strip()
    if not v:
        return None
    if v.lower() == AUTO:
        return AUTO
    try:
        return int(v)
    except ValueError:
        raise ValueError(f"{name} 应为编成号（整数）或 auto，收到 {v!r}") from None


SUPPORT_SET = _set_env("HIRO_SUPPORT_SET")
MEMORY_SET = _set_env("HIRO_MEMORY_SET")
MEMORY_CARDS = tuple(c.strip() for c in (os.environ.get("HIRO_MEMORY_CARDS") or "").split(",") if c.strip())


logger = logging.getLogger(__name__)
ACTIVE_PLAN: dict | None = None  # 采用的开局编成方案（开局第 2 / 3 步按它核对）
PLAN_MAIN_ATTR: str | None = None  # 方案的主属性；两侧编成号都是玩家选的（ACTIVE_PLAN 为 None）时也留着
PLAN_MODE: str | None = None  # PLAN_MAIN_ATTR 是给哪个模式的
# 上一次 apply_formation_plan 从方案带出来的编成号 / 回忆卡（变量名 → 值）。H.I.F 一局读两次方案（run_hif.main、play.run），
# 第二次要分得清 SUPPORT_SET / MEMORY_SET 是玩家显式选的还是上次从方案带出来的：后者照旧按方案核对
_FROM_PLAN: dict[str, object] = {}


def _undo_from_plan() -> None:
    """撤掉上一次从方案带出来的值，只留环境变量给的（之后被别处改过的不动）。"""
    for name, value in _FROM_PLAN.items():
        if globals()[name] == value:
            globals()[name] = () if name == "MEMORY_CARDS" else None
    _FROM_PLAN.clear()


def apply_formation_plan(
    idol: str | None,
    path: str | None = None,
    *,
    support_set: int | str | None = None,
    memory_set: int | str | None = None,
) -> dict | None:
    """读开局编成方案；环境变量 / 参数没设的那一侧编成号与回忆卡用方案的。
    某一侧由玩家显式指定了编成号（参数 / 环境变量）时，用的是玩家自己在游戏里编好的编成，和方案同不同号都剥离那一侧的方案字段
    （不按方案的卡核对，也不带方案的回忆卡），不影响另一侧；两侧都指定时不用方案，返回 None，只留主属性 PLAN_MAIN_ATTR。"""
    global SUPPORT_SET, MEMORY_SET, MEMORY_CARDS, ACTIVE_PLAN, PLAN_MAIN_ATTR, PLAN_MODE
    from hiro.brain.formation_plan import PLAN_PATH, load

    env = os.environ.get("HIRO_FORMATION_PLAN")
    ACTIVE_PLAN, PLAN_MAIN_ATTR, PLAN_MODE = None, None, None
    _undo_from_plan()
    if env == "off":
        return None
    plan = load(path or env or PLAN_PATH)
    if not plan:
        return None
    want = (plan.get("idol") or {}).get("idol_card_id")
    if idol and want and idol.replace("i_card-skin-", "i_card-") != want:
        logger.warning("开局编成方案是给 %s 的，这局是 %s：不用方案", want, idol)
        return None
    out = dict(plan)
    sup, mem = out.get("support") or {}, out.get("memory") or {}
    sup_given = SUPPORT_SET if support_set is None else support_set
    mem_given = MEMORY_SET if memory_set is None else memory_set
    for given, key, label, own in ((sup_given, "support", "支援卡", sup), (mem_given, "memory", "回忆", mem)):
        if given is not None:
            logger.warning(
                "%s编成用的是指定的 %s 号（方案是 %s 号）：不按方案核对、不用方案的%s",
                label,
                given,
                own.get("set"),
                label,
            )
            out.pop(key, None)
    sup_usable = sup_given is None and bool(sup.get("own") or sup.get("set"))
    mem_usable = mem_given is None and bool(mem.get("cards") or mem.get("chosen") or mem.get("set"))
    if (sup_given is not None or mem_given is not None) and not sup_usable and not mem_usable:
        # 主属性是这张偶像卡 × 这个模式的，和用哪个编成无关：留着（租借格、策略用；没有它租借会退回 Da）
        PLAN_MAIN_ATTR, PLAN_MODE = plan.get("main_attr"), plan.get("mode")
        logger.warning("支援卡和回忆编成都没有用方案的：这一局不用开局编成方案，只用它的主属性 %s", PLAN_MAIN_ATTR)
        return None
    if sup_given is None and sup.get("set") and sup.get("own"):
        SUPPORT_SET = _FROM_PLAN["SUPPORT_SET"] = int(sup["set"])
    if mem_given is None and mem.get("set") and mem.get("cards"):
        MEMORY_SET = _FROM_PLAN["MEMORY_SET"] = int(mem["set"])
    if mem_given is None and not MEMORY_CARDS and mem.get("cards"):
        MEMORY_CARDS = _FROM_PLAN["MEMORY_CARDS"] = tuple(mem["cards"])
    ACTIVE_PLAN, PLAN_MAIN_ATTR, PLAN_MODE = out, out.get("main_attr"), out.get("mode")
    logger.info("开局编成方案（%s）：支援卡编成 %s、回忆编成 %s、主属性 %s、回忆带的卡 %s", out.get("created"), SUPPORT_SET, MEMORY_SET,
                PLAN_MAIN_ATTR, "/".join(MEMORY_CARDS))  # fmt: skip
    return out
