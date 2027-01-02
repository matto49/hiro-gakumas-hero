"""开局编成方案分侧覆盖与 hajime / nia 命令行编成号核对（不依赖主数据，CI 无主数据环境也能运行）。"""

import json
from types import SimpleNamespace as NS

from hiro import formation_env

import pytest


def _plan() -> dict:
    return {
        "version": 2,
        "created": "2026-11-30 10:00:00",
        "idol": {"idol_card_id": "i_card-shro-3-007", "name": "広"},
        "main_attr": "Da",
        "support": {"set": 20, "own": [{"support_card_id": "s_card-3-0001"}]},
        "memory": {"set": 20, "cards": ["p_card-02-men-2_004", "p_card-02-act-1_037"]},
    }


def _reset_env(monkeypatch, *, support_set=None, memory_set=None, memory_cards=()):
    for k, v in (
        ("SUPPORT_SET", support_set),
        ("MEMORY_SET", memory_set),
        ("MEMORY_CARDS", memory_cards),
        ("ACTIVE_PLAN", None),
        ("PLAN_MAIN_ATTR", None),
        ("PLAN_MODE", None),
        ("_FROM_PLAN", {}),  # 新进程：还没从方案带过号
    ):
        monkeypatch.setattr(formation_env, k, v)


def test_apply_formation_plan_single_side_and_both_override(monkeypatch, tmp_path):
    plan = _plan()
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    monkeypatch.delenv("HIRO_FORMATION_PLAN", raising=False)

    # 1) 只指定支援卡编成号：只剥离 support，回忆侧照常从方案填充 MEMORY_SET 与 MEMORY_CARDS
    _reset_env(monkeypatch, support_set=4)
    part = formation_env.apply_formation_plan("i_card-skin-shro-3-007", str(path))
    assert part is not None and "support" not in part and "memory" in part
    assert formation_env.SUPPORT_SET == 4 and formation_env.MEMORY_SET == 20
    assert tuple(plan["memory"]["cards"]) == formation_env.MEMORY_CARDS

    # 2) 只指定回忆编成号：只剥离 memory，不填充 MEMORY_CARDS，保留支援卡侧
    _reset_env(monkeypatch, memory_set=5)
    part2 = formation_env.apply_formation_plan("i_card-skin-shro-3-007", str(path))
    assert part2 is not None and "memory" not in part2 and "support" in part2
    assert formation_env.SUPPORT_SET == 20 and formation_env.MEMORY_SET == 5 and formation_env.MEMORY_CARDS == ()

    # 3) 两侧均指定与方案不同的编成号：整份方案不用
    _reset_env(monkeypatch, support_set=4, memory_set=5)
    assert formation_env.apply_formation_plan("i_card-skin-shro-3-007", str(path)) is None
    assert formation_env.ACTIVE_PLAN is None and formation_env.MEMORY_CARDS == ()


def test_hajime_and_nia_cli_sets_checked_against_plan(monkeypatch, tmp_path):
    """hajime / nia 通过 --support-set / --memory-set 传编成号（不设环境变量）时，apply_formation_plan 分侧核对并隔离 trace 目录。"""
    from hiro.brain import guides
    from hiro.runtime import hajime, nia_sample

    plan = _plan()
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("hiro.contracts.trace.TRACES", tmp_path / "traces")
    monkeypatch.setenv("HIRO_FORMATION_PLAN", str(path))
    monkeypatch.setattr(guides, "refresh_if_stale", lambda: None)
    monkeypatch.setattr("hiro.devices.open_device", lambda: (_ for _ in ()).throw(RuntimeError("stop-after-plan")))

    # 1) hajime 只给 --support-set 4（!= 20）：剥离 support，回忆侧照常从方案填充 20 和 MEMORY_CARDS
    _reset_env(monkeypatch)
    with pytest.raises(RuntimeError, match="stop-after-plan"):
        hajime.run(
            NS(
                idol="i_card-skin-shro-3-007",
                command="new",
                support_set=4,
                memory_set=None,
                difficulty="regular",
                main_attr=None,
                final_rank=None,
                no_llm=True,
                llm=None,
                trace=None,
                out=str(tmp_path / "out1"),
            )
        )
    assert formation_env.ACTIVE_PLAN is not None and "support" not in formation_env.ACTIVE_PLAN
    assert formation_env.MEMORY_SET == 20 and tuple(plan["memory"]["cards"]) == formation_env.MEMORY_CARDS

    # 2) nia 两侧都给（4 / 5 != 20 / 20）：ACTIVE_PLAN 为 None，MEMORY_CARDS 不被方案污染
    _reset_env(monkeypatch)
    with pytest.raises(RuntimeError, match="stop-after-plan"):
        nia_sample.run(
            NS(
                idol="i_card-skin-shro-3-007",
                command="new",
                support_set=4,
                memory_set=5,
                difficulty="pro",
                main_attr="Da",
                no_llm=True,
                llm=None,
                trace=None,
                out=str(tmp_path / "out2"),
            )
        )
    assert formation_env.ACTIVE_PLAN is None and formation_env.MEMORY_CARDS == ()


# ---------------------------------------------------------------- 玩家显式选的号恰好和方案同号（2027-01-01 读代码发现）
IDOL = "i_card-skin-shro-3-007"


@pytest.fixture
def plan_file(monkeypatch, tmp_path):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(_plan()), encoding="utf-8")
    monkeypatch.setenv("HIRO_FORMATION_PLAN", str(path))
    _reset_env(monkeypatch)
    return path


@pytest.mark.parametrize("via", ["env", "args"])
@pytest.mark.parametrize("sides", [("support",), ("memory",), ("support", "memory")])
def test_explicit_same_number_drops_that_side_of_the_plan(monkeypatch, plan_file, via, sides):
    """显式选的号和方案同号：那一侧也不按方案核对、不带方案的回忆卡；没选的那一侧照旧按方案。"""
    given = {f"{s}_set": 20 for s in sides}
    if via == "env":
        _reset_env(monkeypatch, **given)
        out = formation_env.apply_formation_plan(IDOL)
    else:
        out = formation_env.apply_formation_plan(IDOL, **given)
    left = {s for s in ("support", "memory") if s in (out or {})}
    assert left == {"support", "memory"} - set(sides)
    assert out is formation_env.ACTIVE_PLAN
    assert (() if "memory" in sides else tuple(_plan()["memory"]["cards"])) == formation_env.MEMORY_CARDS
    assert formation_env.PLAN_MAIN_ATTR == "Da"  # noqa: SIM300  主属性跟偶像卡走，和用哪个编成无关


def test_numbers_taken_from_the_plan_stay_checked_when_applied_twice(plan_file):
    """H.I.F 一局读两次方案（run_hif.main、play.run）：第一次从方案带出来的号，第二次不能当成玩家显式选的。"""
    for _ in range(3):
        out = formation_env.apply_formation_plan(IDOL)
        assert out is not None and "support" in out and "memory" in out
        assert (formation_env.SUPPORT_SET, formation_env.MEMORY_SET) == (20, 20)
        assert tuple(_plan()["memory"]["cards"]) == formation_env.MEMORY_CARDS


def test_explicit_side_stays_explicit_when_applied_twice(monkeypatch, plan_file):
    _reset_env(monkeypatch, support_set=20)
    for _ in range(3):
        out = formation_env.apply_formation_plan(IDOL)
        assert out is not None and "support" not in out and "memory" in out


def test_explicit_same_number_is_not_checked_and_keeps_written_mark(monkeypatch, plan_file):
    """玩家手动改过那个编成：开局核对不拦，也不把方案改记成「没写进游戏」。没显式选号时照旧拦。"""
    from hiro.produce import formation_steps
    from hiro.produce.formation_check import FormationMismatch

    read = {"view": "step2", "slots": [{"slot": i, "support_card_id": f"s_card-9-000{i}"} for i in range(5)]}
    monkeypatch.setattr("hiro.vision.support_screens.read_support_formation", lambda img: read)
    forgot = []
    monkeypatch.setattr(formation_steps, "_forget_written", lambda plan, what: forgot.append(what))

    plan = formation_env.apply_formation_plan(IDOL)
    with pytest.raises(FormationMismatch):
        formation_steps.check_support(None, plan, formation_env.SUPPORT_SET)
    assert forgot == ["support"]

    # 只选支援卡号：支援卡放过，回忆照旧拦；反过来也一样
    monkeypatch.setattr("hiro.vision.ocr.screen_texts", lambda img: [])
    monkeypatch.setattr("hiro.produce.formation_check.check_memory_step3", lambda n, plan: (["回忆卡不对"], []))
    forgot.clear()
    _reset_env(monkeypatch, support_set=20)
    plan = formation_env.apply_formation_plan(IDOL)
    formation_steps.check_support(None, plan, formation_env.SUPPORT_SET)
    with pytest.raises(FormationMismatch):
        formation_steps.check_memory_set(None, plan, formation_env.MEMORY_SET)
    assert forgot == ["memory"]
    forgot.clear()
    _reset_env(monkeypatch, memory_set=20)
    plan = formation_env.apply_formation_plan(IDOL)
    formation_steps.check_memory_set(None, plan, formation_env.MEMORY_SET)
    with pytest.raises(FormationMismatch):
        formation_steps.check_support(None, plan, formation_env.SUPPORT_SET)
    assert forgot == ["support"]

    forgot.clear()
    _reset_env(monkeypatch, support_set=20, memory_set=20)
    plan = formation_env.apply_formation_plan(IDOL)
    formation_steps.check_support(None, plan, formation_env.SUPPORT_SET)
    formation_steps.check_memory_set(None, plan, formation_env.MEMORY_SET)
    assert forgot == []


def test_rental_uses_the_main_attr_when_the_formation_is_the_players_own(monkeypatch):
    """方案的支援卡剥离后没法打分：按主属性租，不落到写死的缺省 Da。"""
    from hiro.produce import formation_steps, rental

    got = []
    monkeypatch.setattr(rental, "pick_rental", lambda attr, **k: got.append((attr, k["scorer"])) or True)
    formation_steps.rental_pick(None, None, "Vo")
    formation_steps.rental_pick({"main_attr": "Vi", "memory": {}}, None)
    assert got == [("Vo", None), ("Vi", None)]


def test_chained_finals_keeps_the_players_own_sets():
    from hiro.cli import jobs

    p = {"idol": IDOL, "then_main": True, "support_set": 20, "memory_set": 20}
    out = jobs.chain_main_params("hif", p, 0, "done")
    assert out is not None and (out["support_set"], out["memory_set"]) == (20, 20)


@pytest.mark.parametrize("want", ["Vi", None])
def test_hajime_keeps_the_plan_main_attr_only_from_a_hajime_plan(monkeypatch, tmp_path, want):
    """初：两侧都是玩家选的号，主属性仍取给初出的方案；给别的模式出的方案不拿来用。"""
    from hiro.brain import guides
    from hiro.runtime import hajime
    from hiro.state.modes import HAJIME, MODES

    mode = next(m for m, i in MODES.items() if (i.family == HAJIME) == (want is not None))
    path = tmp_path / "plan.json"
    path.write_text(json.dumps({**_plan(), "mode": mode, "main_attr": "Vi"}), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("hiro.contracts.trace.TRACES", tmp_path / "traces")
    monkeypatch.setenv("HIRO_FORMATION_PLAN", str(path))
    monkeypatch.setattr(guides, "refresh_if_stale", lambda: None)
    monkeypatch.setattr("hiro.brain.formation_plan.default_main", lambda idol, mode: None)
    monkeypatch.setattr("hiro.devices.open_device", lambda: (_ for _ in ()).throw(RuntimeError("stop-after-plan")))
    _reset_env(monkeypatch)
    args = NS(idol=IDOL, command="new", support_set=20, memory_set=20, difficulty="regular", main_attr=None, final_rank=None,
              no_llm=True, llm=None, trace=None, out=str(tmp_path / "out"))  # fmt: skip
    with pytest.raises(RuntimeError, match="stop-after-plan"):
        hajime.run(args)
    assert args.main_attr == want
