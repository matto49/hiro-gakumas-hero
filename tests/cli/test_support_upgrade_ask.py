"""N278 PR 3：开局检查里问玩家「发现了更好的支援卡，是否将支援卡升级？」（开关 HIRO_SUPPORT_UPGRADE_ASK，缺省关）。

推荐率方案里有自有卡现在等级 < 不用重复卡能升到的等级（level_reach），开局又没带 --support-upgrade：不出开局确认卡，
报 support_upgrade_ask，error.data 带要升级的卡、合计 Pt 和能直接重发的开局参数。玩家选了以后带 --support-upgrade 重发：
- no：按现在的等级重排方案（编成号沿用原方案的）、存盘，确认卡「开局前」写明没升级；
- yes：方案不动，强制开局前准备，确认卡写明升哪几张、约多少 Pt，任务把 --upgrade 传给 prepare_start（这一版只记日志）。"""

import json
import logging
from pathlib import Path

import pytest

KOTONE, KOTONE_SKIN = "i_card-fktn-3-000", "i_card-skin-fktn-3-000"
DATA = Path(__file__).parent / "data"
ASK = "发现了更好的支援卡，是否将支援卡升级？"
NO_NOTE = "没有升级支援卡：按现在的等级重排了方案"
PT = {"s_card-3-0001": 207700, "s_card-2-0002": 15520}


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    from hiro.brain import support_upgrade
    from hiro.cli import cmd_run

    monkeypatch.setattr(cmd_run, "exam_algo_problem", lambda: None)
    monkeypatch.setattr(cmd_run, "_check_memory_freshness", lambda plan_path, home: None)
    monkeypatch.delenv("HIRO_FORMATION_RESERVED", raising=False)
    monkeypatch.delenv("HIRO_AUTO_FORMATION", raising=False)
    monkeypatch.delenv("HIRO_SUPPORT_SET", raising=False)
    monkeypatch.delenv("HIRO_MEMORY_SET", raising=False)
    monkeypatch.delenv("HIRO_SUPPORT_UPGRADE_ASK", raising=False)
    monkeypatch.setattr(support_upgrade, "_card", lambda cid: None)  # 稀有度按卡号认
    monkeypatch.setattr(support_upgrade, "cost", lambda cid, now, target: PT.get(cid))


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("HIRO_SUPPORT_UPGRADE_ASK", "1")


def _own(levels=((1, 60), (20, 40), (60, 60))):
    ids = ("s_card-3-0001", "s_card-2-0002", "s_card-3-0003")
    names = ("甲", "乙", "丙")
    return [
        {"support_card_id": cid, "name": n, "attr": "Da", "level": now, "level_now": now, "level_reach": reach}
        for cid, n, (now, reach) in zip(ids, names, levels)
    ]


def _plan(home, *, own=None, method="rate", levels=None, sets=(18, 19), written=True, idol=KOTONE):
    from hiro.brain import formation_plan as fp

    sup = {"set": sets[0], "own": _own() if own is None else own}
    if method:
        sup["method"] = method
    if levels:
        sup["levels"] = levels
    plan = {
        "version": fp.PLAN_VERSION,
        "created": "2026-12-10 09:00:00",
        "idol": {"idol_card_id": idol, "name": "世界一可愛い私"},
        "mode": "produce-003",
        "support": sup,
        "memory": {"set": sets[1], "cards": ["p_card-01-act-2_001"]},
    }
    if written:
        plan["written"] = {"hajime": {"what": ["memory", "support"], "at": "2026-12-10 09:30:00",
                                      "support_set": sets[0], "memory_set": sets[1]}}  # fmt: skip
    home.mkdir(parents=True, exist_ok=True)
    return fp.save_plan(home, plan, "hajime")


def _saved(home, idol=KOTONE):
    return json.loads((home / "plans" / "hajime" / f"{idol}.json").read_text(encoding="utf-8"))


def _pending_view(env):
    """去掉每次都不一样的 id / 过期时间，比较两次出卡是否一样。"""
    p = dict(env["data"]["pending"])
    p.pop("id", None)
    p.pop("expires_at", None)
    return {**env["data"], "pending": p, "message": None}


@pytest.fixture
def fake_build(monkeypatch, run_cli):
    """formation_plan.build 换成假的：记下参数；support_levels="now" 出一份只用满级卡的方案（不升级就不用 Lv1 卡）。
    make_plan 本身照跑（读信息库库存、存盘、设为当前方案）。"""
    import hiro.brain.formation_plan as fp

    seen = []

    def build(idol, **kw):
        seen.append(kw)
        now = kw.get("support_levels") == "now"
        own = _own(((60, 60), (40, 40), (60, 60))) if now else _own()
        sup = {"set": kw.get("support_set"), "own": own, "method": "rate"}
        if now:
            sup["levels"] = "now"
        return {
            "version": fp.PLAN_VERSION,
            "created": "2026-12-10 10:00:00",
            "idol": {"idol_card_id": KOTONE, "name": "世界一可愛い私"},
            "mode": kw.get("mode"),
            "support": sup,
            "memory": {"set": kw.get("memory_set"), "cards": ["p_card-01-act-2_001"]},
        }

    monkeypatch.setattr(fp, "build", build)
    code, env = run_cli("info", "import", "--kind", "supports", str(DATA / "support-inventory.json"))
    assert code == 0, env
    return seen


# ---------------------------------------------------------------- 开关关着：和以前一样
def test_switch_off_by_default_starts_as_before(run_cli, hiro_home):
    path = _plan(hiro_home)
    before = path.read_bytes()
    code, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN)
    assert code == 3, env
    args = env["data"]["pending"]["args"]
    assert not args.get("prepare_upgrade") and not args.get("support_upgrade") and not args.get("prepare")
    assert path.read_bytes() == before


def test_switch_off_ignores_choice_byte_identical(run_cli, hiro_home, monkeypatch):
    """开关关着时带了 --support-upgrade（开关在问完以后被关掉）：当没带，出的确认卡和不带时一模一样，方案文件不动。"""
    path = _plan(hiro_home, written=False)
    _c, plain = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN)
    before = path.read_bytes()
    for choice in ("yes", "no"):
        code, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN, "--support-upgrade", choice)
        assert code == 3, env
        assert _pending_view(env) == _pending_view(plain)
        assert path.read_bytes() == before
    monkeypatch.setenv("HIRO_SUPPORT_UPGRADE_ASK", "0")
    _c, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN)
    assert _pending_view(env) == _pending_view(plain)


# ---------------------------------------------------------------- 开关开着：问
def test_asks_with_items_and_reissue_args(run_cli, hiro_home, on):
    from hiro.cli import pending

    path = _plan(hiro_home)
    before = path.read_bytes()
    code, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN, "--difficulty", "pro", "--boost", "on")
    assert code != 3 and env["ok"] is False, env
    err = env["error"]
    assert err["code"] == "support_upgrade_ask" and err["message"] == ASK and err["hint"]
    data = err["data"]
    assert data["items"] == [
        {"support_card_id": "s_card-3-0001", "name": "甲", "rarity": "SSR", "level_now": 1, "level_target": 60,
         "pt": 207700},
        {"support_card_id": "s_card-2-0002", "name": "乙", "rarity": "SR", "level_now": 20, "level_target": 40,
         "pt": 15520},
    ]  # fmt: skip
    assert data["pt_total"] == 223220 and data["pt_have"] is None
    assert data["args"] == ["hajime", "--idol", KOTONE_SKIN, "--difficulty", "pro", "--boost", "on"]
    assert pending.listing() == []  # 不出开局确认卡
    assert path.read_bytes() == before


def test_reissue_args_roundtrip(run_cli, hiro_home, on):
    """data.args 加上 --support-upgrade 能直接重发；args 里不带 run start、不带 --support-upgrade。"""
    _plan(hiro_home)
    _c, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN, "--exam-search", "none", "--no-llm")
    args = env["error"]["data"]["args"]
    assert args[:1] == ["hajime"] and "--support-upgrade" not in args and "--no-llm" in args
    code, env = run_cli("run", "start", *args, "--support-upgrade", "yes")
    assert code == 3, env
    a = env["data"]["pending"]["args"]
    assert a["no_llm"] is True and a["exam_search"] == "none"


def test_pt_total_unknown_when_any_card_unknown(run_cli, hiro_home, on, monkeypatch):
    from hiro.brain import support_upgrade

    monkeypatch.setattr(support_upgrade, "cost", lambda cid, now, target: None)
    _plan(hiro_home)
    _c, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN)
    data = env["error"]["data"]
    assert data["pt_total"] is None and [i["pt"] for i in data["items"]] == [None, None]


def test_new_plan_made_at_start_also_asks(run_cli, hiro_home, on, fake_build):
    """这张卡在这个模式还没有方案：开局检查自动出一份（按能升到的等级排），出完同样要问。"""
    code, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN)
    assert code != 3 and env["error"]["code"] == "support_upgrade_ask", env
    assert fake_build[-1]["support_levels"] == "reach"
    assert [i["support_card_id"] for i in env["error"]["data"]["items"]] == ["s_card-3-0001", "s_card-2-0002"]


# ---------------------------------------------------------------- 跳过
@pytest.mark.parametrize(
    "case",
    ["method_value", "levels_now", "no_items", "support_set_env", "memory_only_given_still_asks"],
)
def test_skip_conditions(run_cli, hiro_home, on, monkeypatch, case):
    if case == "method_value":
        _plan(hiro_home, method=None)
    elif case == "levels_now":
        _plan(hiro_home, levels="now")  # 玩家上次已经选了不升级
    elif case == "no_items":
        _plan(hiro_home, own=_own(((60, 60), (40, 40), (60, 60))))
    elif case == "support_set_env":
        _plan(hiro_home)
        monkeypatch.setenv("HIRO_SUPPORT_SET", "3")
    else:
        _plan(hiro_home)
    extra = ("--memory-set", "5") if case == "memory_only_given_still_asks" else ()
    code, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN, *extra)
    if case == "memory_only_given_still_asks":
        assert env["error"]["code"] == "support_upgrade_ask", env
        assert env["error"]["data"]["args"] == ["hajime", "--idol", KOTONE_SKIN, "--memory-set", "5"]
        return
    assert code == 3, env


def test_support_set_given_skips(run_cli, hiro_home, on):
    _plan(hiro_home)
    code, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN, "--support-set", "3")
    assert code == 3, env


def test_hif_main_skips(run_cli, hiro_home, on):
    _plan(hiro_home)
    code, env = run_cli("run", "start", "hif", "--mode", "main")
    assert code == 3, env


def test_formation_plan_env_elsewhere_skips(run_cli, hiro_home, on, tmp_path, monkeypatch):
    other = tmp_path / "other-plan.json"
    _plan(hiro_home)
    other.write_bytes((hiro_home / "formation-plan.json").read_bytes())
    monkeypatch.setenv("HIRO_FORMATION_PLAN", str(other))
    code, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN)
    assert code == 3, env


def test_choice_with_support_set_is_bad_args(run_cli, hiro_home, on):
    _plan(hiro_home)
    code, env = run_cli(
        "run", "start", "hajime", "--idol", KOTONE_SKIN, "--support-set", "3", "--support-upgrade", "no"
    )
    assert code == 2 and env["error"]["code"] == "bad_args", env
    assert "--support-upgrade" in env["error"]["message"] and "--support-set" in env["error"]["message"]


# ---------------------------------------------------------------- 不升级
def test_no_replans_by_current_level_and_confirm_card_survives(run_cli, hiro_home, on, fake_build, monkeypatch):
    _plan(hiro_home, sets=(18, 19))
    code, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN, "--support-upgrade", "no")
    assert code == 3, env
    kw = fake_build[-1]
    assert kw["support_levels"] == "now" and kw["support_set"] == 18 and kw["memory_set"] == 19
    assert kw["mode"] == "produce-003"  # 难度沿用原方案的（出方案时的 produce id）
    per = _saved(hiro_home)
    assert per["support"]["levels"] == "now" and "written" not in per
    pend = env["data"]["pending"]
    a = pend["args"]
    assert a["prepare"] is True and a["prepare_note"].startswith(NO_NOTE) and not a.get("prepare_upgrade")
    assert a["support_upgrade"] == "no"
    assert pend["plan"]["support"]["levels"] == "now"  # 确认卡按重排后的方案画
    assert NO_NOTE in pend["summary"]
    # 存盘在出卡之前：点确认时方案快照对得上，不报 plan_changed
    started = []
    monkeypatch.setattr(
        "hiro.cli.client.data", lambda op, body=None: started.append((op, body)) or {"job": {"id": "j1"}}
    )
    code, env = run_cli("confirm", pend["id"])
    assert code == 0 and env["ok"] is True, env
    assert started[0][1]["params"]["support_upgrade"] == "no"
    # 之后再开局不再问（方案记着 levels=now）
    code, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN)
    assert code == 3, env


def test_no_keeps_source(run_cli, hiro_home, on, fake_build):
    """原方案是开局时自动出的（source=auto）：重排后照样记 auto。"""
    from hiro.brain import formation_plan as fp

    path = _plan(hiro_home)
    plan = fp.load(path)
    fp.save_plan(hiro_home, dict(plan, source="auto"), "hajime")
    code, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN, "--support-upgrade", "no")
    assert code == 3, env
    per = _saved(hiro_home)
    assert per["source"] == "auto" and per["support"]["levels"] == "now"


# ---------------------------------------------------------------- 升级
def test_yes_forces_prepare_with_upgrade_note(run_cli, hiro_home, on, tmp_path):
    from hiro.cli import jobs

    path = _plan(hiro_home)  # 编成已经写进游戏：原来不用准备
    before = path.read_bytes()
    code, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN, "--support-upgrade", "yes")
    assert code == 3, env
    pend = env["data"]["pending"]
    a = pend["args"]
    assert a["prepare"] is True and a["prepare_what"] == "support,memory"
    assert a["prepare_upgrade"] == "s_card-3-0001:60,s_card-2-0002:40"
    assert a["prepare_note"] == "把 甲 Lv1→60、乙 Lv20→40 升级（约 223,220 Pt）"
    assert "开局前：把 甲 Lv1→60、乙 Lv20→40 升级（约 223,220 Pt）" in pend["summary"]
    assert path.read_bytes() == before  # 方案不动
    argv = jobs.KINDS["hajime"].argv(a, tmp_path)
    i = argv.index("hiro.runtime.prepare_start")
    sep = argv.index("--", i)
    assert argv[argv.index("--upgrade", i) + 1] == "s_card-3-0001:60,s_card-2-0002:40" and argv.index("--upgrade") < sep


def test_yes_with_unwritten_plan_combines_notes(run_cli, hiro_home, on):
    _plan(hiro_home, sets=(None, None), written=False)
    code, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN, "--support-upgrade", "yes")
    assert code == 3, env
    note = env["data"]["pending"]["args"]["prepare_note"]
    assert note.startswith("把 甲 Lv1→60、乙 Lv20→40 升级（约 223,220 Pt）；") and "支援卡编成 18 号" in note


def test_yes_unknown_pt(run_cli, hiro_home, on, monkeypatch):
    from hiro.brain import support_upgrade

    monkeypatch.setattr(support_upgrade, "cost", lambda cid, now, target: None)
    _plan(hiro_home)
    _c, env = run_cli("run", "start", "hajime", "--idol", KOTONE_SKIN, "--support-upgrade", "yes")
    assert env["data"]["pending"]["args"]["prepare_note"] == "把 甲 Lv1→60、乙 Lv20→40 升级（要多少 Pt 查不到）"


def test_no_upgrade_flag_without_choice(tmp_path):
    from hiro.cli import jobs

    argv = jobs.KINDS["hajime"].argv({"idol": KOTONE, "prepare": True}, tmp_path)
    assert "--upgrade" not in argv


def test_prepare_start_accepts_and_logs_upgrade(hiro_home, monkeypatch, caplog):
    from hiro.runtime import prepare_start as ps

    path = _plan(hiro_home)
    monkeypatch.setenv("HIRO_FORMATION_PLAN", str(path))
    for name in ("roster_reason", "locked_reason", "difficulty_locked"):
        monkeypatch.setattr(ps, name, lambda mode, inner: None)
    ran = []
    monkeypatch.setattr(ps, "_exec", lambda argv: ran.append(argv) or 0)
    monkeypatch.setattr(ps, "_write", lambda *a, **k: pytest.fail("编成已写，不该再写"))
    caplog.set_level(logging.INFO)
    opts = ps.argparse.Namespace(mode="hajime", what="support,memory", overwrite="", out=None,
                                 upgrade="s_card-3-0001:60,s_card-2-0002:40")  # fmt: skip
    assert ps._main_with_opts(opts, ["x"]) == 0
    assert ran == [["x"]]
    assert "s_card-3-0001:60,s_card-2-0002:40" in caplog.text


def test_prepare_start_cli_parses_upgrade(monkeypatch):
    from hiro.runtime import prepare_start as ps

    seen = []
    monkeypatch.setattr(ps, "_main_with_opts", lambda opts, inner: seen.append((opts, inner)) or 0)
    assert ps.main(["--mode", "hajime", "--upgrade", "s_card-3-0001:60", "--", "x"]) == 0
    assert seen[0][0].upgrade == "s_card-3-0001:60" and seen[0][1] == ["x"]
    assert ps.main(["--mode", "hajime", "--", "x"]) == 0
    assert seen[1][0].upgrade == ""


# ---------------------------------------------------------------- 出错信封带 data
def test_error_envelope_data_only_when_present():
    from hiro.cli.main import fail

    assert fail("x", "m", "h") == {"ok": False, "error": {"code": "x", "message": "m", "hint": "h"}}
    assert fail("x", "m", "h", data={"a": 1})["error"]["data"] == {"a": 1}


def test_cli_error_data_defaults_none():
    from hiro.cli.registry import CliError

    assert CliError("x", "m").data is None
    assert CliError("x", "m", "h", data={"a": 1}, exit_code=2).data == {"a": 1}


def test_existing_errors_have_no_data_key(run_cli, hiro_home, on):
    _code, env = run_cli("run", "start", "nia", "--difficulty", "legend", "--idol", KOTONE_SKIN)
    assert env["error"]["code"] == "bad_args" and "data" not in env["error"]
